#!/usr/bin/env bash
set -euo pipefail
voice_dir="$(cd -- "$(dirname -- "$0")" && pwd)"
if systemctl --user is-active --quiet esp32-speech.service; then
  echo 'Bản echo đang chạy. Dừng trước: systemctl --user stop esp32-speech.service'
  exit 1
fi
exec "$voice_dir/.venv/bin/python" -u "$voice_dir/voice_bridge.py" "$@"
