#!/bin/bash
set -euo pipefail
project_dir=/home/shu1004/ld/system/casp_mem_project
result_dir="$project_dir/results/smoke_local_resume_20261201"
cd "$project_dir"
exec >> "$result_dir/background.log" 2>&1
printf '%s\n' 'Waiting for any existing smoke run to finish.'
while kill -0 334251 2>/dev/null; do sleep 5; done
remaining_ids=$(.venv-py310/bin/python "$result_dir/combine_results.py" missing)
if [ -n "$remaining_ids" ]; then
  printf 'Remaining samples: %s\n' "$remaining_ids"
  if [ -r /proc/333827/cmdline ] && tr '\0' ' ' < /proc/333827/cmdline | grep -Fq 'smoke_local_resume_20261201/server.py'; then
    kill 333827 2>/dev/null || true
  fi
  for _ in $(seq 1 30); do
    if ! NO_PROXY=127.0.0.1 curl -fsS --max-time 2 http://127.0.0.1:18888/v1/models >/dev/null 2>&1; then break; fi
    sleep 2
  done
  .venv-py310/bin/python -u "$result_dir/server.py" > "$result_dir/background_server.log" 2>&1 &
  model_pid=$!
  trap 'kill "$model_pid" 2>/dev/null || true' EXIT
  for _ in $(seq 1 100); do
    if NO_PROXY=127.0.0.1 curl -fsS --max-time 3 http://127.0.0.1:18888/v1/models >/dev/null 2>&1; then break; fi
    if ! kill -0 "$model_pid" 2>/dev/null; then printf '%s\n' 'Model service failed to start.'; exit 1; fi
    sleep 3
  done
  NO_PROXY=127.0.0.1 curl -fsS --max-time 3 http://127.0.0.1:18888/v1/models >/dev/null
  read -r -a id_list <<< "$remaining_ids"
  .venv-py310/bin/python -u scripts/run_smoke.py --mode local --ids "${id_list[@]}" --output-dir "$result_dir" > "$result_dir/background_runner.log" 2>&1
fi
combined_dir=$(.venv-py310/bin/python "$result_dir/combine_results.py" combine)
.venv-py310/bin/python "$result_dir/make_report.py" "$combined_dir"
printf '%s\n' 'COMPLETE: combined/report.md'
