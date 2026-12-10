#!/usr/bin/env bash
set -euo pipefail
voice_dir="$(cd -- "$(dirname -- "$0")" && pwd)"
export OMP_NUM_THREADS=4 MKL_NUM_THREADS=4
# Khi chưa đặt biến môi trường, config.py đọc GEMINI_MODEL từ .env của dự án.
if [[ -n "${ASTROBOT_GEMINI_MODEL:-}" ]]; then
    export GEMINI_MODEL="$ASTROBOT_GEMINI_MODEL"
elif [[ -z "${GEMINI_MODEL:-}" ]]; then
    unset GEMINI_MODEL
fi
cd "$voice_dir/../../rag_system"
exec "$voice_dir/.runtime/rag-venv/bin/python" -u "$voice_dir/rag_hybrid.py"
