#!/usr/bin/env bash
set -euo pipefail
voice_dir="$(cd -- "$(dirname -- "$0")" && pwd)"
export OMP_NUM_THREADS=4 MKL_NUM_THREADS=4
export GEMINI_MODEL="${ASTROBOT_GEMINI_MODEL:-gemini-3.5-flash-lite}"
cd "$voice_dir/../../rag_system"
exec "$voice_dir/.runtime/rag-venv/bin/python" -u "$voice_dir/rag_hybrid.py"
