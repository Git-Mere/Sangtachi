"""플레이어 네임스페이스로 들어가는 바이트를 1초마다 적는다 (ADR 0053). 기기 G 에서 돈다. 표준 라이브러리만 쓴다.

    python3 tools/host-cost/txsample.py --out upload.csv

줄마다 `epoch초,바이트,패킷` 이다. netns.sh 가 다리에 붙인 veth(`hcv<i>`)의 송신 카운터를 모두 더한 누적값이다. 다리의
송신은 네임스페이스로 들어가는 방향이라 호스트가 플레이어에게 보낸 것이다. 바이트와 패킷은 `/proc/net/dev` 한 번 읽기에서
같이 꺼낸다. 바이트에서 이더넷 머리를 빼는 것은 분석 스크립트(hostupload.py)가 한다. 멈출 때까지 돈다.
"""

import argparse
import re
import sys
import time

INTERVAL_S = 1.0
BRIDGE_SIDE = re.compile(r"^hcv\d+$")  # 네임스페이스 쪽 끝은 hcv<i>-n 이고 이 이름 공간에 없다


def totals(text):
    """`/proc/net/dev` 의 내용에서 다리 쪽 veth 송신 카운터의 합 (바이트, 패킷)."""
    b = p = 0
    for line in text.splitlines()[2:]:
        name, _, fields = line.partition(":")
        if BRIDGE_SIDE.match(name.strip()):
            f = fields.split()
            b += int(f[8])  # 받은 것 여덟 칸 다음이 보낸 바이트, 보낸 패킷이다
            p += int(f[9])
    return b, p


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    with open(a.out, "w", encoding="utf-8", newline="\n") as f:
        f.write("epoch_s,bytes,packets\n")
        next_t = time.monotonic()
        while True:
            with open("/proc/net/dev", encoding="ascii") as dev:
                b, p = totals(dev.read())
            f.write(f"{time.time():.3f},{b},{p}\n")
            f.flush()
            next_t += INTERVAL_S
            time.sleep(max(0.0, next_t - time.monotonic()))


if __name__ == "__main__":
    sys.exit(main())
