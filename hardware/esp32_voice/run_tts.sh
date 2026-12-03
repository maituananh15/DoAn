#!/usr/bin/env bash
# Chạy source XTTS hiện tại với tên model phù hợp, không sửa backend.
set -euo pipefail
export OMP_NUM_THREADS=4 MKL_NUM_THREADS=4
voice_dir="$(cd -- "$(dirname -- "$0")" && pwd)"
repo_dir="$(cd -- "$voice_dir/../.." && pwd)"
model_dir="$repo_dir/tts_system/model"
runtime_dir="$voice_dir/.runtime/tts"
mkdir -p "$runtime_dir/model"
"$voice_dir/.runtime/tts-venv/bin/python" "$voice_dir/voice_assets.py" "$model_dir" >/dev/null
for asset in config.json; do
  test -f "$model_dir/$asset" || { echo "Thiếu model: $asset"; exit 1; }
  ln -sfn "$model_dir/$asset" "$runtime_dir/model/$asset"
done
"$voice_dir/.runtime/tts-venv/bin/python" "$voice_dir/prepare_tts.py"
ln -sfn "$runtime_dir/inference.pth" "$runtime_dir/model/model.pth"
vocab_file="$model_dir/vocab_xtts.json"
latents_file="$model_dir/voice_main.pth"
test -f "$vocab_file" && test -f "$latents_file" || { echo 'Thiếu vocab hoặc speaker latents'; exit 1; }
ln -sfn "$vocab_file" "$runtime_dir/model/vocab_xtts.json"
ln -sfn "$latents_file" "$runtime_dir/model/voice_main.pth"
cd "$runtime_dir"
exec "$voice_dir/.runtime/tts-venv/bin/python" -u "$voice_dir/clear_tts.py"
