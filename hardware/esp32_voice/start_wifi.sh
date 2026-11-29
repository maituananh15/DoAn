#!/usr/bin/env bash
# PC hiện tại làm server, robot dùng nguồn riêng và Wi-Fi cùng LAN.
set -euo pipefail
voice_dir="$(cd -- "$(dirname -- "$0")" && pwd)"
test -f "$voice_dir/.runtime/wifi-token" || { echo 'Chạy configure_wifi.py trước'; exit 1; }
if systemctl --user is-active --quiet astrobot-voice.service; then
  echo 'Dừng astrobot-voice.service trước để tránh chạy hai bridge'; exit 1
fi
exec "$voice_dir/start_gpu.sh" --wifi-listen 0.0.0.0 "$@"
