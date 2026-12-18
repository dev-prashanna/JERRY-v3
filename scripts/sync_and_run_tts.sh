#!/usr/bin/env bash
# --check builds and validates locally. No uploads or GPU jobs in this mode.
set -Eeuo pipefail
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$ROOT"
if (( $# > 1 )) || [[ ${1:-} != '' && ${1:-} != --check ]]; then
    echo 'Usage: scripts/sync_and_run_tts.sh [--check]' >&2
    exit 2
fi
command -v kaggle >/dev/null || { echo 'Install the Kaggle CLI first.' >&2; exit 1; }
mkdir -p outputs/generated_audio
exec 9>outputs/generated_audio/.tts-runner.lock
flock --nonblock 9 || { echo 'Another local TTS runner is active.' >&2; exit 1; }
python3 scripts/prepare_tts_dataset.py
python3 scripts/build_indextts_notebook.py
if [[ ${1:-} == --check ]]; then
    echo 'Local checks passed. No data uploaded and no Kaggle run started.'
    exit 0
fi
DATASET=$(python3 -c 'import json; print(json.load(open("kaggle_dataset/dataset-metadata.json"))["id"])')
KERNEL=$(python3 -c 'import json; print(json.load(open("kaggle_indextts/kernel-metadata.json"))["id"])')
RUN_DIR="outputs/generated_audio/$(date -u +%Y%m%dT%H%M%SZ)-$$"
mkdir -p "$RUN_DIR"
REMOTE_MAY_BE_ACTIVE=0
on_error() {
    code=$?
    trap - ERR
    # ERR is inherited by command substitutions; report once in the parent.
    if (( BASH_SUBSHELL > 0 )); then exit "$code"; fi
    while IFS= read -r -d '' log; do
        printf '\n--- %s ---\n' "$log"
        tail -n 80 -- "$log"
    done < <(find "$RUN_DIR" -type f -name '*.log' -print0)
    echo "TTS workflow failed; inspect $RUN_DIR." >&2
    if (( REMOTE_MAY_BE_ACTIVE )); then
        echo "A remote job may still be active: $KERNEL" >&2
    fi
    exit "$code"
}
trap on_error ERR
# Read-only discovery distinguishes an absent dataset from a failed upload.
kaggle datasets list --mine --search character-voice-clips --csv > "$RUN_DIR/datasets.csv"
exists=$(python3 - "$DATASET" "$RUN_DIR/datasets.csv" <<'PY'
import csv,sys,io
with open(sys.argv[2]) as f:
    lines=f.readlines()
start=next((i for i,line in enumerate(lines) if line.startswith('ref,')), None)
if start is None:
    # Kaggle prints this sentinel instead of a CSV header for an empty result.
    if any(line.strip() == 'No datasets found' for line in lines):
        print(0)
        sys.exit(0)
    raise SystemExit('Dataset list did not contain the expected CSV header or empty-result message')
print(int(any(row.get('ref') == sys.argv[1] for row in csv.DictReader(io.StringIO(''.join(lines[start:]))))))
PY
)
expected_version=1
if [[ "$exists" == 1 ]]; then
    kaggle datasets status "$DATASET" --format json > "$RUN_DIR/dataset-before.json"
    expected_version=$(python3 - "$RUN_DIR/dataset-before.json" <<'PY'
import json,sys
s=open(sys.argv[1]).read(); d=json.JSONDecoder().raw_decode(s[s.index('{'):])[0]
if d['status'].lower() != 'ready': raise SystemExit('Existing dataset is not ready; retry after it finishes.')
print(d['current_version_number'] + 1)
PY
)
    kaggle datasets version --dir-mode zip --path ./kaggle_dataset --message 'Update voice clips' 2>&1 | tee "$RUN_DIR/upload.log"
else
    # Datasets are private by default. Never pass --public.
    kaggle datasets create --dir-mode zip --path ./kaggle_dataset 2>&1 | tee "$RUN_DIR/upload.log"
fi
if rg -qi '(creation error|403|401|Traceback)' "$RUN_DIR/upload.log"; then
    false
fi
# Check both readiness and version so a previous ready version cannot pass.
ready=0
for ((attempt=0; attempt<120; attempt++)); do
    if kaggle datasets status "$DATASET" --format json > "$RUN_DIR/dataset-status.json" 2> "$RUN_DIR/dataset-status.log"; then
        state=$(python3 - "$RUN_DIR/dataset-status.json" "$expected_version" <<'PY'
import json,sys
s=open(sys.argv[1]).read(); d=json.JSONDecoder().raw_decode(s[s.index('{'):])[0]
status=d['status'].lower()
print('ready' if status=='ready' and d['current_version_number']>=int(sys.argv[2]) else status if status in ['error','failed'] else 'waiting')
PY
)
        if [[ "$state" == ready ]]; then ready=1; break; fi
        if [[ "$state" == error || "$state" == failed ]]; then false; fi
    fi
    echo "Waiting for dataset version $expected_version (attempt $((attempt+1))/120)"
    sleep 15
done
[[ "$ready" == 1 ]]
REMOTE_MAY_BE_ACTIVE=1
kaggle kernels push --path ./kaggle_indextts --accelerator NvidiaTeslaT4 2>&1 | tee "$RUN_DIR/push.log"
rg -q 'Kernel version .*successfully pushed' "$RUN_DIR/push.log"
failures=0
while true; do
    if status_output=$(kaggle kernels status "$KERNEL" 2>&1); then
        failures=0
        printf '%s\n' "$status_output" | tee -a "$RUN_DIR/status.log"
        status=$(python3 -c 'import re,sys; m=re.search(r"has status \"([^\"]+)\"", sys.stdin.read()); print(m[1].split(".")[-1].lower() if m else "unknown")' <<< "$status_output")
        case "$status" in
            complete|error|cancelled|canceled) break ;;
            queued|running|pending|initializing) ;;
            *) echo "Unknown Kaggle status: $status" >&2; false ;;
        esac
    else
        printf '%s\n' "$status_output" | tee -a "$RUN_DIR/status.log"
        failures=$((failures + 1))
        if (( failures >= 5 )); then false; fi
    fi
    sleep 15
done
# Retrieve logs even when synthesis or artifact download fails.
download_result=0
kaggle kernels output "$KERNEL" --path "$RUN_DIR" --force 2>&1 | tee "$RUN_DIR/download.log" || download_result=1
kaggle kernels logs "$KERNEL" > "$RUN_DIR/execution.log" 2>&1 || download_result=1
[[ "$status" == complete && "$download_result" == 0 ]]
python3 - "$RUN_DIR" <<'PY'
import json,sys,wave
from pathlib import Path
out=Path(sys.argv[1])
for job in json.loads(Path('assets/scripts.json').read_text()):
    path=out/job['output_filename']
    with wave.open(str(path)) as audio:
        assert audio.getnframes()>0, str(path)
        print(f'{path}: {audio.getnframes()/audio.getframerate():.2f}s')
PY
echo "Generated audio and logs: $ROOT/$RUN_DIR"
