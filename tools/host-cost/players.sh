#!/usr/bin/env bash
# 측정 플레이어 (ADR 0044). 기기 G 에서 sudo 로 돈다. netns.sh up 이 만든 hc1..hcK 에 콘솔 플레이어를 하나씩 띄운다.
#
#   players.sh start <개수> <방 코드> <제어 서버 IPv4:포트> <서버 고정값> <클라이언트 실행 파일> <로그 폴더>
#   players.sh stop
#
# 플레이어 i 의 이름은 hc_p<i> 다. 표준 오류는 <로그 폴더>/p<i>.log 에 줄마다 epoch 초를 붙여 쓴다.
set -euo pipefail

HOLD=3153600001  # 초. 100년. 다른 sleep 과 겹치지 않는 값

start() {
    local count=$1 room=$2 server=$3 pin=$4 exe=$5 logs=$6
    mkdir -p "$logs"
    for i in $(seq 1 "$count"); do
        ip netns list | grep -q "^hc$i\b" || { echo "namespace hc$i missing" >&2; exit 2; }
        # 표준 입력을 열어 둔다. EOF 면 클라이언트가 끝난다. 이 sleep 의 인자는 stop 이 이 스크립트의 것만 고르는 표시다.
        setsid bash -c "sleep $HOLD | ip netns exec hc$i '$exe' player --room $room --server $server --server-pin $pin --name hc_p$i \
            2> >(while IFS= read -r l; do printf '%s %s\n' \"\$(date +%s.%N | cut -c1-14)\" \"\$l\"; done > '$logs/p$i.log') \
            > '$logs/p$i.out'" < /dev/null > /dev/null 2>&1 &
    done
    echo "started $count"
}

stop() {
    pkill -INT -f 'sangtachi_client player --room' || true
    sleep 3
    pkill -KILL -f 'sangtachi_client player --room' || true
    pkill -x -f "sleep $HOLD" || true
    echo stopped
}

case "${1:-}" in
    start) start "${2:?count}" "${3:?room}" "${4:?server}" "${5:?pin}" "${6:?exe}" "${7:?log dir}" ;;
    stop) stop ;;
    *) echo "usage: $0 start <count> <room> <server> <pin> <exe> <log dir> | stop" >&2; exit 2 ;;
esac
