#!/usr/bin/env bash
# Chuyển model VinAI chính thức sang CTranslate2 int8, chạy cục bộ trên CPU hoặc GPU.
set -euo pipefail
voice_dir="$(cd -- "$(dirname -- "$0")" && pwd)"
model_size="${1:-small}"
case "$model_size" in small|medium) ;; *) echo "Dùng: $0 [small|medium]"; exit 2 ;; esac
convert_python="$voice_dir/.runtime/rag-venv/bin/python"
test -x "$convert_python" || { echo 'Chạy setup_backend.sh trước'; exit 1; }
if test -f "$voice_dir/models/phowhisper-$model_size-ct2/model.bin" && test -f "$voice_dir/models/phowhisper-$model_size-ct2/tokenizer.json" && test -f "$voice_dir/models/phowhisper-$model_size-ct2/preprocessor_config.json"; then
  echo "Đã có PhoWhisper $model_size int8."
  exit 0
fi
uv pip install --python "$convert_python" 'ctranslate2==4.6.0'
"$convert_python" -u - "$voice_dir" "$model_size" <<'PY'
import sys
from pathlib import Path
from ctranslate2.converters import TransformersConverter
root = Path(sys.argv[1])
size = sys.argv[2]
output = root/'models'/f'phowhisper-{size}-ct2'
print(f'Tải PhoWhisper-{size} từ VinAI chính thức và chuyển sang int8...', flush=True)
converter = TransformersConverter(f'vinai/PhoWhisper-{size}', copy_files=['tokenizer.json', 'preprocessor_config.json'])
converter.convert(str(output), quantization='int8', force=True)
print(f'PhoWhisper {size} int8 đã sẵn sàng.', flush=True)
PY
