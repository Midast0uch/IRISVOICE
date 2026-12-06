//! Backend supervisor: the ONE place the app starts, watches and stops the
//! Python backend (port 8090).
//!
//! WHY (2026-12-06). The old start code spawned the backend once and forgot it:
//!   1. It never asked whether an IRIS backend already answered on 8090. The
//!      backend's own start script KILLS whatever holds 8090
//!      (scripts/start-backend.py `_kill_port`), so two starters (this app and
//!      `npm run iris:start`, or a second copy of this app) killed each other
//!      and whichever came second won — in dev that was a STALE frozen build.
//!   2. It dropped the output receiver, so a failed start left no trace.
//!   3. It never restarted a backend that died or hung.
//!   4. A crash of the app left the backend and its TTS worker orphaned.
//!
//! THE RULES:
//!   - Adopt first. Any IRIS answer on 8090 (200 ready or 503 starting) means a
//!     backend is already there: watch it, never spawn over it.
//!   - Spawn only into an EMPTY port (connection refused). A port held by
//!     something that is not IRIS is reported, never killed by us.
//!   - Debug builds do not spawn by default: in dev the backend runs from source
//!     (`npm run iris:start`, restarted by the keeper). Set
//!     IRIS_TAURI_SPAWN_BACKEND=1 to force the bundled backend in dev.
//!   - An owned backend that dies is restarted with a growing wait. One that
//!     stays unhealthy for HANG_LIMIT (longer than the slowest cold boot ever
//!     measured, 292 s) is killed and restarted — the keeper's rule.
//!   - Every owned backend lives in a Windows Job Object with
//!     KILL_ON_JOB_CLOSE: closing the job (normal exit, restart, or the app
//!     crashing) kills the whole tree, orphaned grandchildren included.
//!   - Liveness is read from the process itself, not from the shell plugin's
//!     Terminated event: a grandchild that inherited the output pipes keeps
//!     them open, and the plugin only sends Terminated after both pipes close.

use std::fs::{self, File, OpenOptions};
use std::io::Write;
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use serde::Serialize;
use tauri::{AppHandle, Emitter, Manager};
use tauri_plugin_shell::process::{CommandChild, CommandEvent};
use tauri_plugin_shell::ShellExt;

const HEALTH_URL: &str = "http://127.0.0.1:8090/health";
/// Unhealthy for this long while owned -> kill and restart.
const HANG_LIMIT: Duration = Duration::from_secs(360);
/// Waits before successive restarts; the last value repeats.
const BACKOFF_S: [u64; 5] = [2, 5, 15, 30, 60];
/// Ready this long -> the restart streak resets.
const STABLE_RESET: Duration = Duration::from_secs(300);
/// One run's log stops growing past this size.
const LOG_CAP_BYTES: u64 = 50 * 1024 * 1024;

#[derive(Clone, Serialize, Debug)]
pub struct BackendStatus {
    /// starting | ready | adopted | restarting | offline | port_busy |
    /// unresponsive | missing | stopped
    pub state: &'static str,
    /// True when this app started the backend and will restart it.
    pub owned: bool,
    pub pid: Option<u32>,
    /// Restarts since the app started.
    pub restarts: u32,
    pub last_exit_code: Option<i32>,
    pub last_error: Option<String>,
    pub log_path: Option<String>,
    /// Unix ms when `state` was entered.
    pub since_ms: u64,
    /// False in dev builds unless IRIS_TAURI_SPAWN_BACKEND=1.
    pub spawn_enabled: bool,
}

fn now_ms() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_millis() as u64)
        .unwrap_or(0)
}

pub struct Supervisor {
    status: Mutex<BackendStatus>,
    owned: Mutex<Option<Owned>>,
    stopping: AtomicBool,
}

struct Owned {
    pid: u32,
    child: Option<CommandChild>,
    /// Set by the log thread when the plugin reports Terminated.
    exited: Arc<AtomicBool>,
    exit_code: Arc<Mutex<Option<i32>>>,
    /// Dropping the job kills the tree (KILL_ON_JOB_CLOSE).
    _job: Option<job::Job>,
    proc_handle: Option<job::ProcHandle>,
}

impl Owned {
    fn alive(&self) -> bool {
        if self.exited.load(Ordering::SeqCst) {
            return false;
        }
        match &self.proc_handle {
            Some(h) => h.alive(),
            None => true,
        }
    }

    fn exit_code(&self) -> Option<i32> {
        if let Some(code) = self.exit_code.lock().ok().and_then(|c| *c) {
            return Some(code);
        }
        self.proc_handle.as_ref().and_then(|h| h.exit_code())
    }

    /// Kill the main process; dropping `self` afterwards closes the job, which
    /// kills every process left in it.
    fn kill(mut self) {
        if let Some(child) = self.child.take() {
            let _ = child.kill();
        }
        if let Some(j) = &self._job {
            j.terminate();
        }
    }
}

enum Probe {
    /// 200 from IRIS.
    Ready,
    /// 503 from IRIS (TTS still loading).
    Starting,
    /// Something answered on 8090 that is not IRIS.
    Foreign,
    /// Connected, but no answer in time.
    Unresponsive,
    /// Nothing listens on 8090.
    Absent,
}

async fn probe(client: &reqwest::Client) -> Probe {
    match client.get(HEALTH_URL).send().await {
        Ok(resp) => {
            let code = resp.status().as_u16();
            let is_iris = resp
                .json::<serde_json::Value>()
                .await
                .ok()
                .and_then(|v| v.get("service").and_then(|s| s.as_str()).map(|s| s == "IRIS Backend"))
                .unwrap_or(false);
            match (is_iris, code) {
                (true, 200) => Probe::Ready,
                (true, _) => Probe::Starting,
                (false, _) => Probe::Foreign,
            }
        }
        Err(e) if e.is_connect() => Probe::Absent,
        Err(_) => Probe::Unresponsive,
    }
}

impl Supervisor {
    fn new(spawn_enabled: bool) -> Self {
        Self {
            status: Mutex::new(BackendStatus {
                state: "starting",
                owned: false,
                pid: None,
                restarts: 0,
                last_exit_code: None,
                last_error: None,
                log_path: None,
                since_ms: now_ms(),
                spawn_enabled,
            }),
            owned: Mutex::new(None),
            stopping: AtomicBool::new(false),
        }
    }

    pub fn snapshot(&self) -> Option<BackendStatus> {
        self.status.lock().ok().map(|s| s.clone())
    }

    /// Change the status; emit `backend-status` to every window when the state
    /// or the pid changed.
    fn update(&self, app: &AppHandle, f: impl FnOnce(&mut BackendStatus)) {
        let changed = match self.status.lock() {
            Ok(mut s) => {
                let before = (s.state, s.pid, s.owned);
                f(&mut s);
                if before.0 != s.state {
                    s.since_ms = now_ms();
                }
                let after = (s.state, s.pid, s.owned);
                if before != after {
                    println!(
                        "[Supervisor] state={} owned={} pid={:?} restarts={}",
                        s.state, s.owned, s.pid, s.restarts
                    );
                    Some(s.clone())
                } else {
                    None
                }
            }
            Err(_) => None,
        };
        if let Some(s) = changed {
            let _ = app.emit("backend-status", s);
        }
    }

    /// Stop the owned backend (app exit). Idempotent. An adopted backend is
    /// left running: this app did not start it.
    pub fn shutdown(&self) {
        self.stopping.store(true, Ordering::SeqCst);
        let taken = self.owned.lock().ok().and_then(|mut o| o.take());
        if let Some(o) = taken {
            println!("[Supervisor] stopping backend tree (pid={})", o.pid);
            o.kill();
        }
        if let Ok(mut s) = self.status.lock() {
            s.state = "stopped";
            s.since_ms = now_ms();
        }
    }
}

fn find_backend_exe(app: &AppHandle) -> Option<PathBuf> {
    // Next to the app (manual install), then Tauri's resource dir (installer),
    // then the dev tree.
    let mut candidates: Vec<PathBuf> = Vec::new();
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            candidates.push(dir.join("iris-backend").join("iris-backend.exe"));
        }
    }
    if let Ok(dir) = app.path().resource_dir() {
        candidates.push(dir.join("iris-backend").join("iris-backend.exe"));
    }
    candidates.push(
        PathBuf::from(env!("CARGO_MANIFEST_DIR"))
            .join("resources")
            .join("iris-backend")
            .join("iris-backend.exe"),
    );
    candidates.into_iter().find(|p| p.exists())
}

/// Open the run log, moving the previous run's log to backend.prev.log.
fn open_run_log(app: &AppHandle) -> Option<(File, PathBuf)> {
    let dir = app.path().app_log_dir().ok()?;
    if let Err(e) = fs::create_dir_all(&dir) {
        println!("[Supervisor] log dir {} not created: {e}", dir.display());
        return None;
    }
    let path = dir.join("backend.log");
    if path.exists() {
        let _ = fs::rename(&path, dir.join("backend.prev.log"));
    }
    match OpenOptions::new().create(true).append(true).open(&path) {
        Ok(f) => Some((f, path)),
        Err(e) => {
            println!("[Supervisor] log {} not opened: {e}", path.display());
            None
        }
    }
}

/// Spawn the bundled backend into its own job. Returns an error string for the
/// status when it cannot.
fn spawn_backend(app: &AppHandle, sup: &Supervisor) -> Result<Owned, String> {
    let exe = find_backend_exe(app).ok_or_else(|| "backend executable not found".to_string())?;
    let cwd = exe.parent().map(|p| p.to_path_buf());
    let log = open_run_log(app);
    let log_path = log.as_ref().map(|(_, p)| p.display().to_string());

    let mut cmd = app.shell().command(exe.to_string_lossy().to_string());
    if let Some(dir) = cwd {
        cmd = cmd.current_dir(dir);
    }
    // Loopback only. The backend's own default is 0.0.0.0 (LAN/Tailscale
    // access), and a listener on all interfaces makes Windows Firewall prompt
    // the user for every new exe path. The app and its windows only need
    // 127.0.0.1; LAN access becomes an explicit opt-in. An owner who set
    // IRIS_BACKEND_HOST keeps their value.
    if std::env::var("IRIS_BACKEND_HOST").is_err() {
        cmd = cmd.env("IRIS_BACKEND_HOST", "127.0.0.1");
    }
    let (mut rx, child) = cmd.spawn().map_err(|e| format!("spawn failed: {e}"))?;
    let pid = child.pid();

    let job = match job::Job::new() {
        Ok(j) => {
            if let Err(e) = j.assign(pid) {
                println!("[Supervisor] job assign failed (pid={pid}): {e} — tree will not die with the app");
            }
            Some(j)
        }
        Err(e) => {
            println!("[Supervisor] job create failed: {e} — tree will not die with the app");
            None
        }
    };
    let proc_handle = job::ProcHandle::open(pid);

    let exited = Arc::new(AtomicBool::new(false));
    let exit_code = Arc::new(Mutex::new(None));
    let (exited_t, code_t) = (exited.clone(), exit_code.clone());

    // Drain the output on a plain thread: file writes are blocking, and the
    // plugin's channel holds one event, so an undrained receiver would only
    // drop lines — never block the backend — but the lines are the evidence.
    std::thread::spawn(move || {
        let mut file = log.map(|(f, _)| f);
        let mut written: u64 = 0;
        let mut capped = false;
        let mut write = |file: &mut Option<File>, bytes: &[u8]| {
            if let Some(f) = file.as_mut() {
                if written >= LOG_CAP_BYTES {
                    if !capped {
                        let _ = f.write_all(b"\n[supervisor] log cap reached; further output dropped\n");
                        capped = true;
                    }
                    return;
                }
                if f.write_all(bytes).is_ok() {
                    written += bytes.len() as u64;
                }
            }
        };
        write(&mut file, format!("[supervisor] backend started pid={pid}\n").as_bytes());
        while let Some(event) = rx.blocking_recv() {
            match event {
                CommandEvent::Stdout(line) | CommandEvent::Stderr(line) => {
                    write(&mut file, &line);
                    if !line.ends_with(b"\n") {
                        write(&mut file, b"\n");
                    }
                }
                CommandEvent::Error(e) => write(&mut file, format!("[supervisor] pipe error: {e}\n").as_bytes()),
                CommandEvent::Terminated(p) => {
                    if let Ok(mut c) = code_t.lock() {
                        *c = p.code;
                    }
                    exited_t.store(true, Ordering::SeqCst);
                    write(&mut file, format!("[supervisor] backend exited code={:?}\n", p.code).as_bytes());
                }
                _ => {}
            }
        }
    });

    sup.update(app, |s| {
        s.log_path = log_path;
        s.last_error = None;
    });
    println!("[Supervisor] backend spawned pid={pid}");
    Ok(Owned {
        pid,
        child: Some(child),
        exited,
        exit_code,
        _job: job,
        proc_handle,
    })
}

/// Start the supervisor. Called once from `setup`.
pub fn start(app: &AppHandle) -> Arc<Supervisor> {
    let spawn_enabled = cfg!(not(debug_assertions))
        || std::env::var("IRIS_TAURI_SPAWN_BACKEND").map(|v| v == "1").unwrap_or(false);
    let sup = Arc::new(Supervisor::new(spawn_enabled));
    let (app, sup_loop) = (app.clone(), sup.clone());
    tauri::async_runtime::spawn(async move { run(app, sup_loop).await });
    sup
}

async fn run(app: AppHandle, sup: Arc<Supervisor>) {
    let client = match reqwest::Client::builder()
        .timeout(Duration::from_secs(4))
        .no_proxy()
        // No pooled connections. Uvicorn closes an idle keep-alive connection
        // after 5 s and the ready poll is 5 s, so every other probe reused a
        // closed socket and failed: the status flapped ready/starting
        // (measured 2026-12-06 while /health answered 200 in 3 ms).
        .pool_max_idle_per_host(0)
        .build()
    {
        Ok(c) => c,
        Err(e) => {
            sup.update(&app, |s| {
                s.state = "offline";
                s.last_error = Some(format!("http client: {e}"));
            });
            return;
        }
    };

    let mut streak: usize = 0; // consecutive restarts
    let mut next_spawn_at = Instant::now();
    let mut unhealthy_since: Option<Instant> = None;
    let mut ready_since: Option<Instant> = None;
    // Consecutive failed probes while owned and ready. One failed probe is
    // noise, not a state change.
    let mut misses: u32 = 0;

    while !sup.stopping.load(Ordering::SeqCst) {
        let result = probe(&client).await;
        if sup.stopping.load(Ordering::SeqCst) {
            break;
        }

        // Is our own process still alive? Take it out if not.
        let died: Option<(u32, Option<i32>)> = {
            let mut guard = match sup.owned.lock() {
                Ok(g) => g,
                Err(_) => break,
            };
            match guard.as_ref() {
                Some(o) if !o.alive() => {
                    let info = (o.pid, o.exit_code());
                    if let Some(o) = guard.take() {
                        o.kill(); // close the job: orphans die too
                    }
                    Some(info)
                }
                _ => None,
            }
        };
        if let Some((pid, code)) = died {
            println!("[Supervisor] backend pid={pid} exited code={code:?}");
            let wait = BACKOFF_S[streak.min(BACKOFF_S.len() - 1)];
            next_spawn_at = Instant::now() + Duration::from_secs(wait);
            streak += 1;
            unhealthy_since = None;
            ready_since = None;
            sup.update(&app, |s| {
                s.state = "restarting";
                s.owned = false;
                s.pid = None;
                s.last_exit_code = code;
                s.last_error = Some(format!("backend exited (code {code:?}); restart in {wait}s"));
            });
        }

        let owned_pid = sup.owned.lock().ok().and_then(|o| o.as_ref().map(|o| o.pid));
        let mut poll = Duration::from_secs(2);

        match owned_pid {
            Some(pid) => match result {
                Probe::Ready => {
                    unhealthy_since = None;
                    misses = 0;
                    let since = *ready_since.get_or_insert_with(Instant::now);
                    if since.elapsed() >= STABLE_RESET {
                        streak = 0;
                    }
                    poll = Duration::from_secs(5);
                    sup.update(&app, |s| {
                        s.state = "ready";
                        s.owned = true;
                        s.pid = Some(pid);
                    });
                }
                _ => {
                    misses += 1;
                    if ready_since.is_some() && misses < 3 {
                        // Was ready a moment ago: keep the state, probe again soon.
                        tokio::time::sleep(Duration::from_secs(1)).await;
                        continue;
                    }
                    ready_since = None;
                    let since = *unhealthy_since.get_or_insert_with(Instant::now);
                    if since.elapsed() >= HANG_LIMIT {
                        println!("[Supervisor] backend pid={pid} unhealthy for {}s — restarting", HANG_LIMIT.as_secs());
                        if let Some(o) = sup.owned.lock().ok().and_then(|mut g| g.take()) {
                            o.kill();
                        }
                        let wait = BACKOFF_S[streak.min(BACKOFF_S.len() - 1)];
                        next_spawn_at = Instant::now() + Duration::from_secs(wait);
                        streak += 1;
                        unhealthy_since = None;
                        sup.update(&app, |s| {
                            s.state = "restarting";
                            s.owned = false;
                            s.pid = None;
                            s.last_error = Some(format!("backend unhealthy for {}s; killed", HANG_LIMIT.as_secs()));
                        });
                    } else {
                        sup.update(&app, |s| {
                            s.state = "starting";
                            s.owned = true;
                            s.pid = Some(pid);
                        });
                    }
                }
            },
            None => match result {
                Probe::Ready | Probe::Starting => {
                    let state = if matches!(result, Probe::Ready) { "adopted" } else { "starting" };
                    poll = Duration::from_secs(5);
                    sup.update(&app, |s| {
                        s.state = state;
                        s.owned = false;
                        s.pid = None;
                    });
                }
                Probe::Foreign => sup.update(&app, |s| {
                    s.state = "port_busy";
                    s.owned = false;
                    s.last_error = Some("port 8090 is held by a program that is not IRIS".into());
                }),
                Probe::Unresponsive => sup.update(&app, |s| {
                    s.state = "unresponsive";
                    s.owned = false;
                }),
                Probe::Absent => {
                    if !sup.spawn_enabled() {
                        sup.update(&app, |s| {
                            s.state = "offline";
                            s.owned = false;
                        });
                    } else if Instant::now() >= next_spawn_at {
                        match spawn_backend(&app, &sup) {
                            Ok(o) => {
                                let pid = o.pid;
                                let is_restart = sup.snapshot().map(|s| s.state == "restarting").unwrap_or(false);
                                if let Ok(mut g) = sup.owned.lock() {
                                    *g = Some(o);
                                }
                                sup.update(&app, |s| {
                                    s.state = "starting";
                                    s.owned = true;
                                    s.pid = Some(pid);
                                    if is_restart {
                                        s.restarts += 1;
                                    }
                                });
                            }
                            Err(e) => {
                                let missing = e.contains("not found");
                                let wait = BACKOFF_S[streak.min(BACKOFF_S.len() - 1)];
                                next_spawn_at = Instant::now() + Duration::from_secs(wait);
                                streak += 1;
                                println!("[Supervisor] {e}");
                                sup.update(&app, |s| {
                                    s.state = if missing { "missing" } else { "restarting" };
                                    s.owned = false;
                                    s.last_error = Some(e);
                                });
                            }
                        }
                    }
                }
            },
        }

        tokio::time::sleep(poll).await;
    }
}

impl Supervisor {
    fn spawn_enabled(&self) -> bool {
        self.status.lock().map(|s| s.spawn_enabled).unwrap_or(false)
    }
}

/// Status for the Home window and the widget.
#[tauri::command]
pub fn backend_status(sup: tauri::State<'_, Arc<Supervisor>>) -> Result<BackendStatus, String> {
    sup.snapshot().ok_or_else(|| "supervisor state unavailable".to_string())
}

#[cfg(windows)]
mod job {
    use std::mem::{size_of, zeroed};
    use windows_sys::Win32::Foundation::{CloseHandle, HANDLE, STILL_ACTIVE};
    use windows_sys::Win32::System::JobObjects::{
        AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation,
        SetInformationJobObject, TerminateJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
        JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    };
    use windows_sys::Win32::System::Threading::{
        GetExitCodeProcess, OpenProcess, PROCESS_QUERY_LIMITED_INFORMATION, PROCESS_SET_QUOTA,
        PROCESS_TERMINATE,
    };

    /// A job that kills every process in it when its handle closes.
    pub struct Job(usize);
    // The handle is a kernel object id; it is safe to use from any thread.
    unsafe impl Send for Job {}
    unsafe impl Sync for Job {}

    impl Job {
        pub fn new() -> Result<Self, String> {
            unsafe {
                let h: HANDLE = CreateJobObjectW(std::ptr::null(), std::ptr::null());
                if h.is_null() {
                    return Err(format!("CreateJobObjectW error {}", std::io::Error::last_os_error()));
                }
                let mut info: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = zeroed();
                info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
                let ok = SetInformationJobObject(
                    h,
                    JobObjectExtendedLimitInformation,
                    &info as *const _ as *const core::ffi::c_void,
                    size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
                );
                if ok == 0 {
                    let e = std::io::Error::last_os_error();
                    CloseHandle(h);
                    return Err(format!("SetInformationJobObject error {e}"));
                }
                Ok(Job(h as usize))
            }
        }

        pub fn assign(&self, pid: u32) -> Result<(), String> {
            unsafe {
                let p = OpenProcess(PROCESS_SET_QUOTA | PROCESS_TERMINATE, 0, pid);
                if p.is_null() {
                    return Err(format!("OpenProcess error {}", std::io::Error::last_os_error()));
                }
                let ok = AssignProcessToJobObject(self.0 as HANDLE, p);
                let e = std::io::Error::last_os_error();
                CloseHandle(p);
                if ok == 0 {
                    return Err(format!("AssignProcessToJobObject error {e}"));
                }
                Ok(())
            }
        }

        pub fn terminate(&self) {
            unsafe {
                TerminateJobObject(self.0 as HANDLE, 1);
            }
        }
    }

    impl Drop for Job {
        fn drop(&mut self) {
            unsafe {
                CloseHandle(self.0 as HANDLE);
            }
        }
    }

    /// A handle kept open to read the process's liveness and exit code.
    pub struct ProcHandle(usize);
    unsafe impl Send for ProcHandle {}
    unsafe impl Sync for ProcHandle {}

    impl ProcHandle {
        pub fn open(pid: u32) -> Option<Self> {
            unsafe {
                let p = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid);
                if p.is_null() {
                    println!("[Supervisor] cannot open pid={pid} for liveness: {}", std::io::Error::last_os_error());
                    None
                } else {
                    Some(ProcHandle(p as usize))
                }
            }
        }

        fn raw_code(&self) -> Option<u32> {
            unsafe {
                let mut code: u32 = 0;
                if GetExitCodeProcess(self.0 as HANDLE, &mut code) == 0 {
                    None
                } else {
                    Some(code)
                }
            }
        }

        pub fn alive(&self) -> bool {
            // An unreadable handle counts as alive: the health probe still
            // catches a dead backend through HANG_LIMIT.
            self.raw_code().map(|c| c == STILL_ACTIVE as u32).unwrap_or(true)
        }

        pub fn exit_code(&self) -> Option<i32> {
            self.raw_code().filter(|c| *c != STILL_ACTIVE as u32).map(|c| c as i32)
        }
    }

    impl Drop for ProcHandle {
        fn drop(&mut self) {
            unsafe {
                CloseHandle(self.0 as HANDLE);
            }
        }
    }
}

#[cfg(not(windows))]
mod job {
    pub struct Job;
    impl Job {
        pub fn new() -> Result<Self, String> {
            Err("job objects are Windows only".into())
        }
        pub fn assign(&self, _pid: u32) -> Result<(), String> {
            Ok(())
        }
        pub fn terminate(&self) {}
    }
    pub struct ProcHandle;
    impl ProcHandle {
        pub fn open(_pid: u32) -> Option<Self> {
            None
        }
        pub fn alive(&self) -> bool {
            true
        }
        pub fn exit_code(&self) -> Option<i32> {
            None
        }
    }
}
