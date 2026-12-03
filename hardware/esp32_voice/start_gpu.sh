#!/usr/bin/env bash
# Cấu hình thử: PhoWhisper-medium GPU, giữ start.sh CPU để quay lại.
set -euo pipefail
voice_dir="$(cd -- "$(dirname -- "$0")" && pwd)"
model_dir="$voice_dir/models/phowhisper-medium-ct2"
test -f "$model_dir/model.bin" || { echo 'Chạy prepare_asr.sh medium trước'; exit 1; }
gpu_libs="$("$voice_dir/.venv/bin/python" - <<'PYGPU'
import sysconfig
from pathlib import Path
site = Path(sysconfig.get_path('purelib'))
paths = [site/'nvidia'/name/'lib' for name in ('cublas', 'cudnn', 'cuda_nvrtc')]
if not all(path.is_dir() for path in paths):
    raise SystemExit('Cài requirements-gpu.txt vào .venv của bridge trước')
print(':'.join(str(path) for path in paths))
PYGPU
)"
export LD_LIBRARY_PATH="$gpu_libs${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
exec "$voice_dir/start.sh" --whisper-model "$model_dir" --asr-device cuda --asr-compute-type int8_float16 "$@"
