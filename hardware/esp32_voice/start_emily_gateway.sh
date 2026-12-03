#!/usr/bin/env bash
set -euo pipefail
voice_dir="$(cd -- "$(dirname -- "$0")" && pwd)"
exec "$voice_dir/.venv/bin/python" -u "$voice_dir/emily_gateway.py" "$@"
