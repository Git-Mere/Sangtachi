#!/usr/bin/env bash
# 측정 봇 (ADR 0044). 기기 G 에서 sudo 로 돈다. hc1..hcK 안에서 bot.js 를 하나씩 띄운다.
#
#   bots.sh start <개수> <서버 주소> <bot.js 폴더> <로그 폴더>    봇 i 의 이름은 hc_b<i>. 모드 파일은 <로그 폴더>/mode
#   bots.sh mode <gather|roam> <로그 폴더>
#   bots.sh stop
set -euo pipefail

case "${1:-}" in
    start)
        count=$2 server=$3 dir=$4 logs=$5
        mkdir -p "$logs"
        echo gather > "$logs/mode"
        chmod 644 "$logs/mode"
        for i in $(seq 1 "$count"); do
            setsid ip netns exec "hc$i" sudo -u "${SUDO_USER:-root}" node "$dir/bot.js" "$server" "hc_b$i" "$logs/mode" \
                > "$logs/b$i.log" 2>&1 < /dev/null &
        done
        echo "started $count" ;;
    mode)
        echo "$2" > "$3/mode"; echo "mode $2" ;;
    stop)
        pkill -TERM -f 'bot.js .* hc_b[0-9]+ ' || true; echo stopped ;;
    *) echo "usage: $0 start <count> <server> <bot dir> <log dir> | mode <gather|roam> <log dir> | stop" >&2; exit 2 ;;
esac
