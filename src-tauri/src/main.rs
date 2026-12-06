#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod backend_supervisor;
mod commands;
pub mod ws_client;

use std::sync::Arc;
use tauri::{Emitter, Listener, Manager, PhysicalSize, RunEvent};

fn main() {
    let app = tauri::Builder::default()
        .manage(Arc::new(tokio::sync::Mutex::new(ws_client::WsClient::new())))
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_deep_link::init())
        .plugin(tauri_plugin_dialog::init())
        // v2: register Caducean commands (thin HTTP proxies to Python FastAPI)
        // v3 (Phase 1): register WS client commands (Rust-side WebSocket)
        .invoke_handler(tauri::generate_handler![
            commands::caducean::caducean_get_state,
            commands::caducean::caducean_get_direction_signal,
            commands::caducean::caducean_set_params,
            commands::caducean::caducean_health,
            commands::ws::start_ws_client,
            commands::ws::ws_send,
            commands::ws::ws_disconnect,
            commands::ws::get_ws_connection_state,
            commands::launcher::launch_launcher,
            commands::launcher::launch_widget,
            commands::wings::detach_wing,
            commands::wings::reattach_wing,
            backend_supervisor::backend_status,
        ])
        .setup(move |app| {
            // Start, watch and stop the backend in ONE place. The supervisor
            // adopts a backend that already answers on 8090, spawns the
            // bundled one only into an empty port, restarts it when it dies
            // or hangs, and keeps its tree in a job that dies with the app.
            // See backend_supervisor.rs for the measured reasons.
            let supervisor = backend_supervisor::start(&app.handle());
            app.manage(supervisor);

            let window = app.get_webview_window("main").unwrap();

            window.set_decorations(false).ok();
            window.set_shadow(false).ok();
            window.set_always_on_top(true).ok();
            window.set_skip_taskbar(true).ok();

            // Must be resizable=true so the JS API can expand/contract the window
            // when chat/dashboard wings open.  The user cannot drag-resize because
            // there are no window decorations, so this doesn't expose a resize handle.
            window.set_resizable(true).ok();

            // 420 is the idle frame in lib/orbWingGeometry — the orb alone,
            // with room for its labels, the voice haze and the level-2 radial
            // menu. It was 680, which silently floored every attempt the
            // frontend made to shrink the window at idle; a transparent window
            // cannot be clicked through, so those extra pixels blocked the
            // desktop underneath for nothing.
            let min_size = PhysicalSize::new(420u32, 420u32);
            window.set_min_size(Some(min_size)).ok();
            // No max size — the window expands dynamically when chat/dashboard wings open
            window.set_max_size(None::<PhysicalSize<u32>>).ok();

            // ── The launcher window ───────────────────────────────────────
            // The launcher used to be a SEPARATE Tauri application in the
            // iris-launcher submodule. It is now a second window of this one,
            // so showing it costs a show() instead of a cargo build plus a
            // dev-server boot.
            //
            // ── The launcher window ───────────────────────────────────────
            // The window the user meets first: the widget is hidden at startup
            // so a fresh install picks a mode, and can set up a wallet, before
            // the widget ever appears.
            //
            // Built by commands::launcher::build_launcher_window so that
            // launch_launcher can REBUILD it — closing a Tauri window destroys
            // it, and "show the existing one" is not enough once the user has
            // closed the launcher even once.
            match commands::launcher::build_launcher_window(&app.handle()) {
                Ok(_) => println!("[Tauri] Launcher window created"),
                Err(e) => {
                    // Never fatal. If the launcher cannot come up, the widget
                    // must still be reachable rather than leaving the user with
                    // no window at all.
                    println!("[Tauri] Launcher window failed ({e}) — showing the widget instead");
                    window.show().ok();
                    window.set_focus().ok();
                }
            }

            // ── Deep link handler ─────────────────────────────────────────
            let app_handle = app.handle().clone();
            app.listen("deep-link", move |event| {
                if let Ok(payload) = serde_json::from_str::<Vec<String>>(&event.payload()) {
                    if let Some(url) = payload.first() {
                        println!("Deep link received: {}", url);
                        if let Some(window) = app_handle.get_webview_window("main") {
                            let _ = window.emit("deep-link", url);
                        }
                    }
                }
            });

            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building tauri application");

    app.run(move |app_handle, event| {
        match event {
            RunEvent::ExitRequested { .. } => {
                // Exit is allowed. It used to be prevented here AFTER the
                // backend was killed, which left an invisible process with no
                // backend and no window once the last window closed.
                println!("[Tauri] Exit requested - triggering cleanup");
                if let Some(window) = app_handle.get_webview_window("main") {
                    window.emit("app-cleanup", ()).ok();
                }
            }
            RunEvent::Exit => {
                // Stop the backend tree this app started. An adopted backend
                // (started by someone else) is left running.
                if let Some(sup) = app_handle.try_state::<Arc<backend_supervisor::Supervisor>>() {
                    sup.shutdown();
                }
                println!("[Tauri] Application exiting - cleanup complete");
            }
            _ => {}
        }
    });
}
