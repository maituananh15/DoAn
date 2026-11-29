#!/usr/bin/env bash
set -euo pipefail

start_services=false
if [[ $# -eq 1 && $1 == --start ]]; then
    start_services=true
elif [[ $# -ne 0 ]]; then
    printf 'Cach dung: %s [--start]\n' "$0" >&2
    exit 2
fi

deploy_dir=/home/huyphung/DoAn/deploy
unit_dir="$HOME/.config/systemd/user"
units=(emily-rag.service emily-tts.service emily-ai.service emily-gateway.service emily-web.service)

mkdir -p -- "$unit_dir"
for unit in "${units[@]}"; do
    printf 'Chep %s (0644)\n' "$unit"
    install -m 0644 -- "$deploy_dir/systemd/$unit" "$unit_dir/$unit"
done
printf 'Nap lai cau hinh systemd user\n'
systemctl --user daemon-reload
printf 'Bat tu khoi dong cho 5 dich vu Emily\n'
systemctl --user enable "${units[@]}"
if "$start_services"; then
    for unit in "${units[@]}"; do
        printf 'Khoi dong %s\n' "$unit"
        systemctl --user start "$unit"
    done
fi
