#!/usr/bin/env bash
# Repeated-run gate for IRIS_NODE_WORKING_TOKENS (owner rule: >= 5 runs per task before a reasoning-cost change).
cd /c/dev/IRISVOICE || exit 1
OUT="C:/Users/midas/AppData/Local/Temp/claude/32ff40d20d387743/2ab24523-9247-43e0-ba5c-ae1d933d3023/scratchpad/gate"
mkdir -p "$OUT"
python scripts/iris_process_manager.py stop-named keeper >/dev/null 2>&1

start_backend() {
  python scripts/iris_process_manager.py stop-named backend >/dev/null 2>&1
  python scripts/iris_process_manager.py start --detach backend -- .venv/Scripts/python.exe start-backend.py >/dev/null 2>&1
  for i in $(seq 1 90); do c=$(curl -s -m 3 -o /dev/null -w "%{http_code}" http://127.0.0.1:8090/health); [ "$c" = "200" ] && break; sleep 5; done
  sleep 25
}

for arm in off on; do
  if [ "$arm" = "on" ]; then export IRIS_NODE_WORKING_TOKENS=12000; else unset IRIS_NODE_WORKING_TOKENS; fi
  start_backend
  LOG=$(ls -t .iris-logs/backend-*.log | head -1)
  echo "$arm $LOG" >> "$OUT/arms.txt"
  for task in c03_rename_across_files c03_rename_across_files c03_rename_across_files c03_rename_across_files c03_rename_across_files c02_add_slugify c02_add_slugify c02_add_slugify; do
    timeout 900 .venv/Scripts/python.exe evals/run_evals.py --task "$task" --no-model-check > "$OUT/$arm-$task-$(date +%H%M%S).txt" 2>&1
  done
done
unset IRIS_NODE_WORKING_TOKENS
start_backend
python scripts/iris_process_manager.py start --detach keeper -- .venv/Scripts/python.exe scripts/backend_watchdog.py >/dev/null 2>&1
echo DONE >> "$OUT/arms.txt"
