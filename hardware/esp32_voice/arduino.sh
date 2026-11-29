#!/usr/bin/env bash
set -euo pipefail
voice_dir="$(cd -- "$(dirname -- "$0")" && pwd)"
arduino_bin="${ARDUINO_CLI:-/opt/arduino-ide-2.3.10/resources/app/lib/backend/resources/arduino-cli}"
fqbn='esp32:esp32:esp32s3:FlashSize=16M,PSRAM=opi,PartitionScheme=app3M_fat9M_16MB,CDCOnBoot=default'
action="${1:-compile}"
case "$action" in
  compile)
    exec "$arduino_bin" compile --fqbn "$fqbn" --build-path "$voice_dir/build" "$voice_dir/Astrobot_Voice" ;;
  compile-wss)
    "$voice_dir/.venv/bin/python" "$voice_dir/prepare_wss.py"
    exec "$arduino_bin" compile --fqbn "$fqbn" --build-path "$voice_dir/.runtime/build-wss" "$voice_dir/WSS_Check" ;;
  compile-emily)
    (cd "$voice_dir" && "$voice_dir/.venv/bin/python" -c "from prepare_wss import prepare_wss; prepare_wss(sketch='Emily')")
    exec "$arduino_bin" compile --fqbn "$fqbn" --build-path "$voice_dir/.runtime/build-emily" "$voice_dir/Emily" ;;
  compile-check)
    exec "$arduino_bin" compile --fqbn "$fqbn" --build-path "$voice_dir/build-check" "$voice_dir/Hardware_Check" ;;
  compile-wifi)
    "$voice_dir/.venv/bin/python" "$voice_dir/configure_wifi.py"
    exec "$arduino_bin" compile --fqbn "$fqbn" --build-path "$voice_dir/build-wifi" "$voice_dir/Astrobot_WiFi" ;;
  upload-wifi)
    test -f "$voice_dir/Astrobot_WiFi/pairing.h" || { echo 'Chạy compile-wifi trước'; exit 1; }
    if systemctl --user is-active --quiet astrobot-voice.service || systemctl --user is-active --quiet esp32-speech.service; then
      echo 'Dừng bridge/echo trước khi nạp'; exit 1
    fi
    exec "$arduino_bin" upload --fqbn "$fqbn" --input-dir "$voice_dir/build-wifi" --port "${2:-/dev/serial/by-id/usb-1a86_USB_Single_Serial_5C38184547-if00}" "$voice_dir/Astrobot_WiFi" ;;
  upload|upload-check|upload-wss|upload-emily)
    sketch="Astrobot_Voice"; build_dir="$voice_dir/build"
    if [[ "$action" == upload-check ]]; then sketch="Hardware_Check"; build_dir="$voice_dir/build-check"; fi
    if [[ "$action" == upload-wss ]]; then sketch="WSS_Check"; build_dir="$voice_dir/.runtime/build-wss"; fi
    if [[ "$action" == upload-emily ]]; then
      test -f "$voice_dir/Emily/pairing.h" || { echo 'Chạy compile-emily trước'; exit 1; }
      sketch="Emily"; build_dir="$voice_dir/.runtime/build-emily"
    fi
    if systemctl --user is-active --quiet esp32-speech.service; then
      echo 'Dừng echo trước: systemctl --user stop esp32-speech.service'; exit 1
    fi
    if systemctl --user is-active --quiet astrobot-voice.service; then
      echo 'Dừng bridge trước: systemctl --user stop astrobot-voice.service'; exit 1
    fi
    upload_port="${2:-/dev/serial/by-id/usb-1a86_USB_Single_Serial_5C38184547-if00}"
    if command -v fuser >/dev/null && fuser -s "$upload_port"; then
      echo 'Cổng USB đang được sử dụng; đóng bridge/Serial Monitor trước khi nạp.'; exit 1
    fi
    exec "$arduino_bin" upload --fqbn "$fqbn" --input-dir "$build_dir" --port "$upload_port" "$voice_dir/$sketch" ;;
  *) echo 'Dùng: arduino.sh compile | upload [cổng USB] | compile-wifi | upload-wifi [cổng USB] | compile-check | upload-check [cổng USB] | compile-wss | upload-wss [cổng USB] | compile-emily | upload-emily [cổng USB]'; exit 2 ;;
esac
