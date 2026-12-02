#!/bin/bash
set -euo pipefail
project_dir=/home/shu1004/ld/system/casp_mem_project
result_dir="$project_dir/results/smoke_local_resume_20261201"
cd "$project_dir"
exec >> "$result_dir/boundary_job.log" 2>&1
.venv-py310/bin/python -u "$result_dir/server.py" > "$result_dir/boundary_server.log" 2>&1 &
model_pid=$!
trap 'kill "$model_pid" 2>/dev/null || true' EXIT
for _ in $(seq 1 100); do
  if NO_PROXY=127.0.0.1 curl -fsS --max-time 3 http://127.0.0.1:18888/v1/models >/dev/null 2>&1; then break; fi
  if ! kill -0 "$model_pid" 2>/dev/null; then echo 'Model service failed to start.'; exit 1; fi
  sleep 3
done
NO_PROXY=127.0.0.1 curl -fsS --max-time 3 http://127.0.0.1:18888/v1/models >/dev/null
.venv-py310/bin/python -u scripts/run_smoke.py --mode local --ids pilot-C-d7c942c3 --output-dir "$result_dir" > "$result_dir/boundary_runner.log" 2>&1
combined_dir=$(.venv-py310/bin/python "$result_dir/combine_results.py" combine)
.venv-py310/bin/python "$result_dir/make_report.py" "$combined_dir"
printf '%s\n' 'COMPLETE: combined/report.md'
