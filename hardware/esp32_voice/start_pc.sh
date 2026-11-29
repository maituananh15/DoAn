#!/usr/bin/env bash
set -euo pipefail
voice_dir="$(cd -- "$(dirname -- "$0")" && pwd)"
gpu_libs="$("$voice_dir/.venv/bin/python" - <<'PYGPU'
import sysconfig
from pathlib import Path
site=Path(sysconfig.get_path('purelib'))
paths=[site/'nvidia'/name/'lib' for name in ('cublas','cudnn','cuda_nvrtc')]
if not all(p.is_dir() for p in paths): raise SystemExit('Thiếu thư viện GPU; xem requirements-gpu.txt.')
print(':'.join(map(str,paths)))
PYGPU
)"
export LD_LIBRARY_PATH="$gpu_libs${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
exec "$voice_dir/.venv/bin/python" -u "$voice_dir/pc_ai.py" "$@"
