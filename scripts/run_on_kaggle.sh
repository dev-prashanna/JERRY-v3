#!/usr/bin/env bash
# Push once, poll every 15 seconds, then retrieve artifacts and execution logs.
set -Eeuo pipefail
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$ROOT"
command -v kaggle >/dev/null || { echo 'Install the Kaggle CLI first.' >&2; exit 1; }
KERNEL=$(python3 - <<'PY'
import json
from pathlib import Path
m = json.loads(Path('kaggle_runner/kernel-metadata.json').read_text())
assert m['machine_shape'] == 'NvidiaTeslaT4', 'Keep machine_shape=NvidiaTeslaT4'
assert m['enable_gpu'] is True and m['is_private'] is True
print(m['id'])
PY
)
mkdir -p kaggle_outputs
# Prevent two local invocations from pushing over each other's latest run.
exec 9>kaggle_outputs/.runner.lock
flock --nonblock 9 || { echo 'A Kaggle runner is already active.' >&2; exit 1; }
RUN_DIR="kaggle_outputs/runs/$(date -u +%Y%m%dT%H%M%SZ)-$$"
mkdir -p "$RUN_DIR"
tail_logs() {
    while IFS= read -r -d '' log; do
        printf '\n--- %s ---\n' "$log"
        tail -n 80 -- "$log"
    done < <(find "$RUN_DIR" -type f -name '*.log' -print0)
}
# Some Kaggle CLI releases report a rejected push with exit code zero.
if ! kaggle kernels push --path ./kaggle_runner --accelerator NvidiaTeslaT4 2>&1 | tee "$RUN_DIR/push.log"; then
    tail_logs
    exit 1
fi
if ! rg -q 'Kernel version .*successfully pushed' "$RUN_DIR/push.log"; then
    echo 'Kaggle did not confirm the push; see push.log.' >&2
    tail_logs
    exit 1
fi
failures=0
while true; do
    if status_output=$(kaggle kernels status "$KERNEL" 2>&1); then
        failures=0
        printf '%s\n' "$status_output" | tee -a "$RUN_DIR/status.log"
        status=$(python3 -c 'import re,sys; m=re.search(r"has status \"([^\"]+)\"", sys.stdin.read()); print(m[1].split(".")[-1].lower() if m else "unknown")' <<< "$status_output")
        case "$status" in
            complete|error|cancelled|canceled) break ;;
            queued|running|pending|initializing) ;;
            *) echo "Unrecognized Kaggle status: $status" >&2; exit 1 ;;
        esac
    else
        printf '%s\n' "$status_output" | tee -a "$RUN_DIR/status.log"
        failures=$((failures + 1))
        if (( failures >= 5 )); then
            echo "Status checks failed five times. Remote run may still be active: $KERNEL" >&2
            exit 1
        fi
    fi
    sleep 15
done
result=0
kaggle kernels output "$KERNEL" --path "$RUN_DIR" --force 2>&1 | tee "$RUN_DIR/download.log" || result=1
kaggle kernels logs "$KERNEL" > "$RUN_DIR/execution.log" 2>&1 || result=1
printf 'Kernel: %s\nStatus: %s\nArtifacts: %s/%s\n' "$KERNEL" "$status" "$ROOT" "$RUN_DIR"
if [[ "$status" != complete ]] || (( result != 0 )); then
    tail_logs
    exit 1
fi
if [[ -f "$RUN_DIR/nvidia-smi.txt" ]]; then
    cat "$RUN_DIR/nvidia-smi.txt"
fi
