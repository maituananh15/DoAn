#!/usr/bin/env bash
set -euo pipefail
voice_dir="$(cd -- "$(dirname -- "$0")" && pwd)"
repo_dir="$(cd -- "$voice_dir/../.." && pwd)"
cd "$repo_dir/rag_system"
exec "$voice_dir/.runtime/rag-venv/bin/python" -u rag.py
