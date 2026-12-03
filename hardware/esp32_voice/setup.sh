#!/usr/bin/env bash
set -euo pipefail
voice_dir="$(cd -- "$(dirname -- "$0")" && pwd)"
python3 -m venv "$voice_dir/.venv"
"$voice_dir/.venv/bin/python" -m pip install -r "$voice_dir/requirements.txt"
"$voice_dir/.venv/bin/python" "$voice_dir/prepare_models.py"
