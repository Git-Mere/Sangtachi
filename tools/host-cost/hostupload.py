"""호스트 업로드의 구간별 값 (ADR 0053, ADR 0054).

    python tools/host-cost/hostupload.py --windows W --upload UPLOAD_CSV

N 과 구간마다 평균, 1초 값의 95번째 백분위수, 1초 값의 최댓값을 Mbps 로 내고, 평균과 p95 를 플레이어 수(N - 1)로 나눈
한 명당 값(kbps)과 상타치가 더하는 바이트의 비율을 낸다. 판정하지 않는다. 세는 규칙은 tools/host-cost/README.md 의
"호스트 업로드" 절이 갖고, 근거는 ADR 0053 과 0054 다. 구간 파일의 모양은 hostcost.py 와 같다. N 이 2 보다 작으면 한 명당 값은 `-` 다.
"""

import argparse
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hostcost import MAX_EDGE_GAP_S, parse_windows  # noqa: E402

ETHERNET_HEADER = 14  # 바이트. veth 의 tx_bytes 는 이더넷 프레임을 센다
# 데이터그램마다 상타치가 더하는 바이트. 바깥 IPv4 20, UDP 8, 터널 헤더 20, 태그 16 (protocol.md 3장 HEADER_SIZE, TAG_SIZE)
TUNNEL_OVERHEAD = 20 + 8 + 20 + 16


def parse_upload(lines):
    """`epoch초,바이트,패킷` 줄. 머리 줄이나 빈 줄은 건너뛴다."""
    out = []
    for line in lines:
        parts = line.strip().split(",")
        if len(parts) != 3:
            continue
        try:
            t, b, p = float(parts[0]), int(parts[1]), int(parts[2])
        except ValueError:
            continue
        if math.isfinite(t):
            out.append((t, b, p))
    return out


def upload_mbps(samples, w):
    """구간의 (평균, p95, 최댓값) Mbps. 표본이 구간 양끝에서 MAX_EDGE_GAP_S 안에 없거나, 이웃한 표본의 간격이 0 이하이거나
    MAX_EDGE_GAP_S 를 넘거나(1초 해상도가 아니다), 카운터가 줄면 None 이다."""
    inside = [s for s in samples if w.start <= s[0] <= w.end]
    if len(inside) < 2:
        return None
    if inside[0][0] - w.start > MAX_EDGE_GAP_S or w.end - inside[-1][0] > MAX_EDGE_GAP_S:
        return None

    def mbps(a, b):
        ip_bytes = (b[1] - a[1]) - ETHERNET_HEADER * (b[2] - a[2])
        return ip_bytes * 8 / (b[0] - a[0]) / 1e6

    for a, b in zip(inside, inside[1:]):
        if not 0 < b[0] - a[0] <= MAX_EDGE_GAP_S or b[1] < a[1] or b[2] < a[2]:
            return None
    rates = sorted(mbps(a, b) for a, b in zip(inside, inside[1:]))
    p95 = rates[math.ceil(0.95 * len(rates)) - 1]  # nearest-rank
    return mbps(inside[0], inside[-1]), p95, rates[-1]


def overhead_ratio(samples, w):
    """구간에서 상타치가 더한 바이트를 게임 바이트(바깥 IP 바이트에서 더한 바이트를 뺀 것)로 나눈 추정값. 구간 양끝에 가장
    가까운 표본으로 센다. upload_mbps 가 값을 내지 못하는 구간이거나 게임 바이트가 0 이하면 None 이다. 데이터그램마다 고정
    바이트만 뺀다. 그래서 제어 패킷의 페이로드(PING 8바이트, ROSTER 등)는 게임 바이트에 들고, 다리를 지나는 터널 밖 패킷도 섞인다."""
    if upload_mbps(samples, w) is None:  # 같은 구간 검사. 업로드 값이 없으면 비율도 없다
        return None
    inside = [s for s in samples if w.start <= s[0] <= w.end]
    (_, b0, p0), (_, b1, p1) = inside[0], inside[-1]
    packets = p1 - p0
    inner = (b1 - b0) - (ETHERNET_HEADER + TUNNEL_OVERHEAD) * packets
    if inner <= 0:
        return None
    return TUNNEL_OVERHEAD * packets / inner


def per_player(v, n):
    """평균과 p95 를 플레이어 수(N - 1)로 나눈 kbps 두 칸. 플레이어가 없으면 `-` 다."""
    if n < 2:
        return ["-", "-"]
    return [f"{x * 1000 / (n - 1):.0f}" for x in v[:2]]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--windows", required=True)
    ap.add_argument("--upload", required=True, help="txsample.py output")
    a = ap.parse_args(argv)
    with open(a.windows, encoding="utf-8") as f:
        windows = parse_windows(f)
    with open(a.upload, encoding="utf-8") as f:
        samples = parse_upload(f)
    print("| N | 구간 | 평균(Mbps) | 1초 p95(Mbps) | 1초 최대(Mbps) | 한 명당 평균(kbps) | 한 명당 p95(kbps) | 더한 바이트(%) |")
    print("|---|------|-----------|---------------|----------------|--------------------|-------------------|----------------|")
    for w in sorted(windows, key=lambda w: (w.n, w.kind)):
        v = upload_mbps(samples, w)
        cells = ["-"] * 5 if v is None else [f"{x:.2f}" for x in v] + per_player(v, w.n)
        o = overhead_ratio(samples, w)
        cells.append("-" if o is None else f"{o * 100:.1f}")
        print(f"| {w.n} | {w.kind} | " + " | ".join(cells) + " |")
    return 0


if __name__ == "__main__":
    sys.exit(main())
