#!/usr/bin/env bash
# Build the IRIS widget .exe (no installer). Backend + keeper paused for memory, restarted after.
cd /c/dev/IRISVOICE || exit 1
LOG="C:/Users/midas/AppData/Local/Temp/claude/32ff40d20d387743/2ab24523-9247-43e0-ba5c-ae1d933d3023/scratchpad/tauri_build.log"
echo "start $(date +%H:%M:%S)" > "$LOG"
python scripts/iris_process_manager.py stop-named keeper >> "$LOG" 2>&1
python scripts/iris_process_manager.py stop-named backend >> "$LOG" 2>&1
python scripts/iris_process_manager.py stop-named frontend >> "$LOG" 2>&1
# Turbopack cannot resolve its externals through the .next junction to D: (CLAUDE.md, 2026-09-05): a real .next for
# the build, the dev junction restored after. Renaming a junction moves the LINK only - nothing in D: is touched.
cmd //c "rename .next .next-dev-junction" >> "$LOG" 2>&1
npx tauri build --no-bundle >> "$LOG" 2>&1
RC=$?
echo "build exit=$RC at $(date +%H:%M:%S)" >> "$LOG"
if [ -e .next-dev-junction ]; then
  # only a REAL folder is ever deleted: never through a link
  if [ -d .next-build ] && [ ! -L .next-build ] && ! cmd //c "dir /AL .next-build" >/dev/null 2>&1; then rm -rf .next-build; fi
  mv .next .next-build >> "$LOG" 2>&1
  cmd //c "rename .next-dev-junction .next" >> "$LOG" 2>&1
else
  echo "junction was not moved aside - left everything as it is" >> "$LOG"
fi
ls -la src-tauri/target/release/*.exe >> "$LOG" 2>&1
python scripts/iris_process_manager.py start --detach backend -- .venv/Scripts/python.exe start-backend.py >> "$LOG" 2>&1
python scripts/iris_process_manager.py start --detach frontend -- npm run dev >> "$LOG" 2>&1
for i in $(seq 1 90); do c=$(curl -s -m 3 -o /dev/null -w "%{http_code}" http://127.0.0.1:8090/health); [ "$c" = "200" ] && break; sleep 5; done
python scripts/iris_process_manager.py start --detach keeper -- .venv/Scripts/python.exe scripts/backend_watchdog.py >> "$LOG" 2>&1
echo "services back $(date +%H:%M:%S)" >> "$LOG"
