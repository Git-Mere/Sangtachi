"""인원 확대 측정의 판정 (ADR 0044).

입력 셋을 읽어 N 마다 판정하고 M 후보를 고른다. 표준 라이브러리만 쓴다.

    python tools/host-cost/hostcost.py --windows W --log HOST_LOG --cpu CPU_CSV

판정 기준과 M 을 고르는 규칙의 출처는 ADR 0044 다. 여기서 값을 새로 정하지 않는다.
동시 참가는 실제 테이블에서 따로 판정한다. 이 도구는 CPU 와 RTT 만 본다.
"""

import argparse
import math
import re
import statistics
import sys
from dataclasses import dataclass

CPU_LIMIT = 0.10          # 한 코어의 10%
RTT_DELTA_LIMIT_MS = 10.0  # N = 2 대비
MIN_RTT_SAMPLES = 30      # 세션 하나, 구간 하나
MAX_EDGE_GAP_S = 2.0      # 구간 양끝과 가장 가까운 CPU 표본 사이. 표본 간격(1초)의 두 배
CURRENT_MAX_PEERS = 5
KINDS = ("gather", "roam")
LADDER = (2, 3, 4, 5, 6, 8, 12, 16)  # ADR 0044 측정 장치의 N

PASS, FAIL, UNKNOWN = "pass", "fail", "unknown"

_RTT = re.compile(r"^(\d+(?:\.\d+)?) INFO session\.rtt peer_id=(\d+) rtt_us=(\d+)\s*$")


@dataclass(frozen=True)
class Window:
    n: int
    kind: str
    start: float
    end: float


@dataclass
class WindowResult:
    window: Window
    cpu: float | None = None
    rtt_median_ms: float | None = None
    rtt_delta_ms: float | None = None
    cpu_status: str = UNKNOWN
    rtt_status: str = UNKNOWN
    note: str = ""


def parse_windows(lines):
    """한 줄에 `N 종류 시작 끝`. 시각은 epoch 초. `#` 뒤는 주석."""
    out = []
    for raw in lines:
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        n, kind, start, end = line.split()
        if kind not in KINDS:
            raise ValueError(f"unknown window kind: {kind}")
        w = Window(int(n), kind, float(start), float(end))
        if w.end <= w.start:
            raise ValueError(f"window ends before it starts: {raw.strip()}")
        out.append(w)
    keys = [(w.n, w.kind) for w in out]
    if len(keys) != len(set(keys)):
        raise ValueError("duplicate (N, kind) window")
    return out


def parse_rtt(lines):
    """호스트 로그. 각 줄 앞에 실행 스크립트가 붙인 epoch 초가 있다. (시각, peer_id, rtt_us)."""
    out = []
    for line in lines:
        m = _RTT.match(line)
        if m:
            out.append((float(m.group(1)), int(m.group(2)), int(m.group(3))))
    return out


def parse_cpu(lines):
    """`epoch초,누적CPU초` 줄. 머리 줄이나 빈 줄은 건너뛴다."""
    out = []
    for line in lines:
        parts = line.strip().split(",")
        if len(parts) != 2:
            continue
        try:
            t, c = float(parts[0]), float(parts[1])
        except ValueError:
            continue
        if math.isfinite(t) and math.isfinite(c):
            out.append((t, c))
    return out


def cpu_ratio(samples, w):
    """구간의 CPU 비율. 표본이 구간 양끝에서 MAX_EDGE_GAP_S 안에 없거나, 시각이 오르지 않거나, 누적 CPU 가
    줄면(다른 프로세스의 표본이 섞였다) None 이다."""
    inside = [s for s in samples if w.start <= s[0] <= w.end]
    if len(inside) < 2:
        return None
    if inside[0][0] - w.start > MAX_EDGE_GAP_S or w.end - inside[-1][0] > MAX_EDGE_GAP_S:
        return None
    for (t0, c0), (t1, c1) in zip(inside, inside[1:]):
        if t1 <= t0 or c1 < c0:
            return None
    (t0, c0), (t1, c1) = inside[0], inside[-1]
    return (c1 - c0) / (t1 - t0)


def rtt_median_ms(samples, w):
    """구간 안 표본의 중앙값(ms). 세션이 정확히 N - 1 개이고 각자 표본이 MIN_RTT_SAMPLES 이상이어야 한다."""
    per_peer = {}
    for t, peer, rtt in samples:
        if w.start <= t <= w.end:
            per_peer.setdefault(peer, []).append(rtt)
    if len(per_peer) != w.n - 1:
        return None, f"sessions={len(per_peer)} expected={w.n - 1}"
    short = [p for p, v in per_peer.items() if len(v) < MIN_RTT_SAMPLES]
    if short:
        return None, f"too few rtt samples for {len(short)} session(s)"
    pooled = [v for vs in per_peer.values() for v in vs]
    return statistics.median(pooled) / 1000.0, ""


def judge_windows(windows, rtt_samples, cpu_samples):
    results = {}
    for w in windows:
        r = WindowResult(w)
        r.cpu = cpu_ratio(cpu_samples, w)
        if r.cpu is not None:
            r.cpu_status = PASS if r.cpu <= CPU_LIMIT else FAIL
        r.rtt_median_ms, r.note = rtt_median_ms(rtt_samples, w)
        results[(w.n, w.kind)] = r
    for (n, kind), r in results.items():
        base = results.get((2, kind))
        if r.rtt_median_ms is None or base is None or base.rtt_median_ms is None:
            if base is None or base.rtt_median_ms is None:
                r.note = (r.note + "; " if r.note else "") + "no N=2 baseline"
            continue
        r.rtt_delta_ms = r.rtt_median_ms - base.rtt_median_ms
        r.rtt_status = PASS if r.rtt_delta_ms <= RTT_DELTA_LIMIT_MS else FAIL
    return results


def status_of_n(n, results):
    """두 구간 모두 두 기준을 통과해야 PASS. 하나라도 FAIL 이면 FAIL. 나머지는 UNKNOWN."""
    statuses = []
    for kind in KINDS:
        r = results.get((n, kind))
        statuses += [UNKNOWN, UNKNOWN] if r is None else [r.cpu_status, r.rtt_status]
    if FAIL in statuses:
        return FAIL
    if UNKNOWN in statuses:
        return UNKNOWN
    return PASS


def choose_m(statuses):
    """ADR 0044 "M 을 고르는 규칙". statuses 는 잰 N 의 판정. 돌려주는 값은 (M, 이유).

    LADDER 를 차례로 본다. 5 이하에서 떨어지거나 판정할 수 없거나 재지 않은 N 이 있으면 5 다. 그 위에서는 그런 첫 N 의
    바로 아래 값이 M 이다. 끝까지 통과하면 LADDER 의 마지막 값이다.
    """
    m = CURRENT_MAX_PEERS
    for n in LADDER:
        s = statuses.get(n)
        why = {None: "not measured", FAIL: "failed", UNKNOWN: "could not be judged"}.get(s)
        if why is not None:
            return m, f"N={n} {why}"  # 5 이하에서 멈추면 m 은 아직 5 다
        if n > CURRENT_MAX_PEERS:
            m = n
    return m, "every N in the ladder passed"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--windows", required=True)
    ap.add_argument("--log", required=True, help="host log with epoch-second line prefixes")
    ap.add_argument("--cpu", required=True, help="cpusample.py output")
    a = ap.parse_args(argv)
    with open(a.windows, encoding="utf-8") as f:
        windows = parse_windows(f)
    with open(a.log, encoding="utf-8", errors="replace") as f:
        rtt = parse_rtt(f)
    with open(a.cpu, encoding="utf-8") as f:
        cpu = parse_cpu(f)
    results = judge_windows(windows, rtt, cpu)

    def fmt(v, spec):
        return "-" if v is None else format(v, spec)

    print("| N | 구간 | CPU | CPU 판정 | RTT 중앙값(ms) | N=2 대비(ms) | RTT 판정 | 메모 |")
    print("|---|------|-----|----------|----------------|--------------|----------|------|")
    for (n, kind), r in sorted(results.items()):
        print(f"| {n} | {kind} | {fmt(r.cpu, '.3f')} | {r.cpu_status} | {fmt(r.rtt_median_ms, '.2f')} | "
              f"{fmt(r.rtt_delta_ms, '+.2f')} | {r.rtt_status} | {r.note} |")
    statuses = {n: status_of_n(n, results) for n in sorted({n for n, _ in results})}
    print()
    for n, s in statuses.items():
        print(f"N={n}: {s}")
    m, why = choose_m(statuses)
    print(f"\nM candidate: {m} ({why}). Concurrent join is judged separately on the real table.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
