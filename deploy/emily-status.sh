#!/usr/bin/env bash
set -euo pipefail

deploy_dir=$(cd -- "$(dirname -- "$0")" && pwd)
result=0

health_check() {
    local code
    case "$1" in
        rag)
            "$deploy_dir/wait-port.py" 127.0.0.1 4040 1 >/dev/null 2>&1
            ;;
        tts)
            curl --noproxy '*' -fsS -m 5 http://127.0.0.1:3636/health >/dev/null 2>&1
            ;;
        ai)
            curl --noproxy '*' -fsS -m 5 http://127.0.0.1:8877/api/health >/dev/null 2>&1
            ;;
        gateway)
            # An HTTP rejection (including 401/426) still proves the gateway is alive.
            code=$(curl --noproxy '*' -s -m 5 -o /dev/null -w '%{http_code}' http://127.0.0.1:8766/ 2>/dev/null) || true
            # A 5xx would mean something broken is answering on the port.
            [[ "$code" =~ ^[1-4][0-9]{2}$ ]]
            ;;
        web)
            code=$(curl --noproxy '*' -s -m 5 -o /dev/null -w '%{http_code}' http://127.0.0.1:5050/dang-nhap 2>/dev/null) || return 1
            [[ "$code" == 200 ]]
            ;;
    esac
}

for name in rag tts ai gateway web tunnel; do
    unit="emily-$name.service"
    if [[ "$name" == tunnel ]]; then
        unit=astrobot-tunnel.service
    fi
    state=$(systemctl --user is-active "$unit" 2>/dev/null) || true
    state=${state:-unknown}
    health='LỖI'
    if [[ "$name" == tunnel ]]; then
        if [[ "$state" == active ]]; then
            health=OK
        fi
    elif health_check "$name"; then
        health=OK
    fi
    printf '%s  %s  health %s\n' "$name" "$state" "$health"
    if [[ "$state" != active || "$health" != OK ]]; then
        result=1
    fi
done
exit "$result"
