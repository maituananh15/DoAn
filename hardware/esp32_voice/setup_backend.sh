#!/usr/bin/env bash
# Overlay phụ thuộc cho bản thử; không thay đổi .venv hay source backend DoAn.
set -euo pipefail
voice_dir="$(cd -- "$(dirname -- "$0")" && pwd)"
repo_dir="$(cd -- "$voice_dir/../.." && pwd)"
command -v uv >/dev/null || { echo 'Cần uv để tạo môi trường thử riêng'; exit 1; }
for kind in tts rag; do
  runtime_python="$voice_dir/.runtime/$kind-venv/bin/python"
  test -x "$runtime_python" || uv venv --python "$repo_dir/.venv/bin/python" "$voice_dir/.runtime/$kind-venv"
  site_dir="$("$runtime_python" -c 'import sysconfig; print(sysconfig.get_path("purelib"))')"
  base_site="$("$repo_dir/.venv/bin/python" -c 'import sysconfig; print(sysconfig.get_path("purelib"))')"
  printf '%s\n' "$base_site" > "$site_dir/doan_runtime.pth"
  uv pip install --python "$runtime_python" --no-deps 'numpy==1.26.4' 'transformers==4.46.3' 'tokenizers==0.20.3' 'huggingface-hub==0.36.2' 'setuptools==80.10.2'
  if test "$kind" = tts; then
    uv pip install --python "$runtime_python" 'mutagen==1.48.1'
  fi
  if test "$kind" = rag; then
    uv pip install --python "$runtime_python" --no-deps 'sentence-transformers==3.4.1'
  fi
done
