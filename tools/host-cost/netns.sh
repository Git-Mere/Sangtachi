#!/usr/bin/env bash
# 인원 확대 측정의 플레이어 네임스페이스 (ADR 0044). 기기 G 에서 sudo 로 돈다.
#
#   netns.sh up <개수> <바깥 인터페이스> <호스트 IPv4>
#                                          hc1..hcK 를 만든다. 다리 hcbr(192.168.88.1/24) 아래 192.168.88.(10+i)
#   netns.sh down                          hc* 네임스페이스, 다리, 규칙을 지운다
#
# 바깥으로는 MASQUERADE 하나로 나간다. 리눅스 기본 NAT 라 포트를 되도록 보존한다. 홀펀칭의 다양성이 아니라
# 호스트 비용을 재는 장치다.
#
# 측정 호스트(같은 LAN 의 기기 A)와는 NAT 없이 오간다. A 에는 192.168.88.0/24 를 이 기기로 보내는 경로를 둔다.
# A 는 플레이어의 local 후보로 먼저 보내므로 Windows 방화벽의 상태 기반 처리가 응답을 통과시킨다. NAT 를 거치면
# 플레이어의 출발지가 A 가 보낸 적 없는 주소가 되어 요청하지 않은 인바운드로 막힌다.
set -euo pipefail

BR=hcbr
NET=192.168.88
MARK="sangtachi-host-cost"

down() {
    for ns in $(ip netns list | awk '/^hc[0-9]+/{print $1}'); do
        ip netns pids "$ns" | xargs -r kill -TERM 2>/dev/null || true
        ip netns del "$ns"
        rm -rf "/etc/netns/$ns"
    done
    ip link del "$BR" 2>/dev/null || true
    while iptables -t nat -S POSTROUTING | grep -q -- "$MARK"; do
        iptables -t nat -S POSTROUTING | grep -- "$MARK" | head -1 | sed 's/^-A/-D/' | xargs iptables -t nat
    done
    while iptables -S FORWARD | grep -q -- "$MARK"; do
        iptables -S FORWARD | grep -- "$MARK" | head -1 | sed 's/^-A/-D/' | xargs iptables
    done
}

up() {
    local count=$1 out=$2 host_ip=$3
    [[ $host_ip =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "host must be an IPv4 address" >&2; exit 2; }
    [[ $count =~ ^[0-9]+$ ]] && (( count >= 1 && count <= 30 )) || { echo "count must be 1..30" >&2; exit 2; }
    ip link show "$out" > /dev/null
    down
    sysctl -q -w net.ipv4.ip_forward=1
    ip link add "$BR" type bridge
    ip addr add "$NET.1/24" dev "$BR"
    ip link set "$BR" up
    iptables -t nat -A POSTROUTING -s "$NET.0/24" -d "$host_ip" -j RETURN -m comment --comment "$MARK"
    iptables -t nat -A POSTROUTING -s "$NET.0/24" -o "$out" -j MASQUERADE -m comment --comment "$MARK"
    iptables -I FORWARD 1 -i "$BR" -o "$out" -j ACCEPT -m comment --comment "$MARK"
    iptables -I FORWARD 1 -i "$out" -o "$BR" -s "$host_ip" -j ACCEPT -m comment --comment "$MARK"
    iptables -I FORWARD 1 -i "$out" -o "$BR" -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT -m comment --comment "$MARK"
    for i in $(seq 1 "$count"); do
        local ns=hc$i
        ip netns add "$ns"
        ip link add "hcv$i" type veth peer name "hcv$i-n"
        ip link set "hcv$i" master "$BR" up
        ip link set "hcv$i-n" netns "$ns"
        ip netns exec "$ns" ip addr add "$NET.$((10 + i))/24" dev "hcv$i-n"
        ip netns exec "$ns" ip link set "hcv$i-n" up
        ip netns exec "$ns" ip link set lo up
        ip netns exec "$ns" ip route add default via "$NET.1"
        mkdir -p "/etc/netns/$ns"
        echo "nameserver 1.1.1.1" > "/etc/netns/$ns/resolv.conf"
    done
    echo "up $count"
}

case "${1:-}" in
    up) up "${2:?count}" "${3:?outer interface}" "${4:?host IPv4}" ;;
    down) down; echo down ;;
    *) echo "usage: $0 up <count> <outer interface> <host IPv4> | down" >&2; exit 2 ;;
esac
