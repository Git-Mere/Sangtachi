"""hostcost 의 판정. 케이스 표가 ADR 0044 의 기준과 M 을 고르는 규칙을 따른다.

    python -m pytest -q -p no:cacheprovider tools/host-cost
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hostcost as hc  # noqa: E402

P, F, U = hc.PASS, hc.FAIL, hc.UNKNOWN


@pytest.mark.parametrize("statuses, m, why", [
    ({2: P, 3: P, 4: P, 5: P, 6: F, 8: P}, 5, "N=6 failed"),
    ({2: P, 3: P, 4: P, 5: P, 6: U}, 5, "N=6 could not be judged"),
    ({2: P, 3: P, 4: P, 5: P}, 5, "N=6 not measured"),
    ({2: P, 3: P, 4: P, 5: P, 6: P, 8: P, 12: F, 16: P}, 8, "N=12 failed"),  # 처음 떨어진 N 의 바로 아래. 뒤의 통과는 보지 않는다
    ({2: P, 3: P, 4: P, 5: P, 6: P, 8: U, 12: P}, 6, "N=8 could not be judged"),
    ({2: P, 3: P, 4: P, 5: P, 6: P, 12: P}, 6, "N=8 not measured"),  # 사다리의 빈 칸 위는 주장하지 않는다
    ({2: P, 3: P, 4: P, 5: P, 6: P, 8: P, 12: P}, 12, "N=16 not measured"),  # 장치가 버틴 데까지
    ({2: P, 3: P, 4: P, 5: P, 6: P, 8: P, 12: P, 16: P}, 16, "every N in the ladder passed"),
    ({2: P, 3: P, 4: F, 5: P, 6: P, 8: P, 12: P, 16: P}, 5, "N=4 failed"),  # 지금 상한에서도 기준이 서지 않으면 올리지 않는다
    ({2: P, 3: U, 4: P, 5: P, 6: P, 8: P, 12: P, 16: P}, 5, "N=3 could not be judged"),
    ({2: P, 3: P, 4: P, 6: P, 8: P, 12: P, 16: P}, 5, "N=5 not measured"),
])
def test_choose_m(statuses, m, why):
    assert hc.choose_m(statuses) == (m, why)


def W(n, kind="gather", start=0.0, end=300.0):
    return hc.Window(n, kind, start, end)


def cpu_line(ratio, start=0.0, end=300.0, step=1.0):
    t, out = start, []
    while t <= end:
        out.append((t, ratio * t))
        t += step
    return out


@pytest.mark.parametrize("ratio, status", [
    (0.05, P),
    (0.10, P),       # 경계는 통과
    (0.1001, F),
])
def test_cpu_threshold(ratio, status):
    r = hc.judge_windows([W(2)], rtt_series(2, 4000), cpu_line(ratio))[(2, "gather")]
    assert r.cpu == pytest.approx(ratio)
    assert r.cpu_status == status


@pytest.mark.parametrize("start, end", [(0.0, 297.0), (3.0, 300.0)])  # 한쪽 끝에서 2초 넘게 비었다
def test_cpu_unknown_when_samples_do_not_reach_window_edges(start, end):
    samples = [(t, c) for t, c in cpu_line(0.01) if start <= t <= end]
    r = hc.judge_windows([W(2)], rtt_series(2, 4000), samples)[(2, "gather")]
    assert r.cpu is None and r.cpu_status == U


def test_cpu_unknown_when_counter_goes_down():
    samples = cpu_line(0.01)
    samples[150] = (samples[150][0], 0.0)  # 다른 프로세스의 표본
    r = hc.judge_windows([W(2)], rtt_series(2, 4000), samples)[(2, "gather")]
    assert r.cpu is None and r.cpu_status == U


def test_cpu_ignores_samples_outside_window():
    samples = [(-10.0, 0.0)] + cpu_line(0.02) + [(400.0, 1000.0)]
    r = hc.judge_windows([W(2)], rtt_series(2, 4000), samples)[(2, "gather")]
    assert r.cpu == pytest.approx(0.02)


def rtt_series(n, rtt_us, count=60, start=0.0, kind_offset=0, peers=None):
    peers = peers if peers is not None else list(range(1, n))
    out = []
    for p in peers:
        for i in range(count):
            out.append((start + 1 + i * 4.9, 1000 + p, rtt_us + kind_offset))
    return out


@pytest.mark.parametrize("base_us, n_us, status", [
    (4000, 14000, P),    # 정확히 +10 ms 는 통과
    (4000, 14001, F),
    (4000, 3000, P),     # 줄어도 통과
])
def test_rtt_delta(base_us, n_us, status):
    rtt = rtt_series(2, base_us, start=0.0) + rtt_series(6, n_us, start=1000.0)
    ws = [W(2), W(6, start=1000.0, end=1300.0)]
    res = hc.judge_windows(ws, rtt, cpu_line(0.01, end=1300.0))
    assert res[(6, "gather")].rtt_status == status


def test_rtt_baseline_is_same_kind():
    rtt = (rtt_series(2, 4000, start=0) + rtt_series(2, 30000, start=1000)
           + rtt_series(6, 35000, start=2000))
    ws = [W(2, "gather", 0, 300), W(2, "roam", 1000, 1300), W(6, "roam", 2000, 2300)]
    res = hc.judge_windows(ws, rtt, cpu_line(0.01, end=2300))
    assert res[(6, "roam")].rtt_delta_ms == pytest.approx(5.0)


def test_rtt_unknown_without_baseline():
    res = hc.judge_windows([W(6)], rtt_series(6, 4000), cpu_line(0.01))
    assert res[(6, "gather")].rtt_status == U


@pytest.mark.parametrize("peers, count", [
    ([1, 2, 3, 4], 60),        # 다섯이어야 한다
    ([1, 2, 3, 4, 5, 6], 60),  # 하나 많다
    ([1, 2, 3, 4, 5], 29),     # 표본이 모자란다
])
def test_rtt_unknown_when_rig_did_not_hold_n(peers, count):
    rtt = rtt_series(2, 4000) + rtt_series(6, 4000, start=1000.0, peers=peers, count=count)
    ws = [W(2), W(6, start=1000.0, end=1300.0)]
    res = hc.judge_windows(ws, rtt, cpu_line(0.01, end=1300.0))
    assert res[(6, "gather")].rtt_status == U


def judged(cpu_g, rtt_g, cpu_r, rtt_r):
    def r(c, t):
        x = hc.WindowResult(W(6))
        x.cpu_status, x.rtt_status = c, t
        return x
    return {(6, "gather"): r(cpu_g, rtt_g), (6, "roam"): r(cpu_r, rtt_r)}


@pytest.mark.parametrize("cells, status", [
    ((P, P, P, P), P),
    ((P, P, P, F), F),
    ((F, U, U, U), F),   # 떨어진 것이 하나라도 있으면 떨어진다
    ((P, P, U, P), U),
])
def test_status_of_n(cells, status):
    assert hc.status_of_n(6, judged(*cells)) == status


def test_status_of_n_missing_window_is_unknown():
    res = judged(P, P, P, P)
    del res[(6, "roam")]
    assert hc.status_of_n(6, res) == U


def test_parse_rtt_needs_time_prefix():
    lines = ["1700000000.250 INFO session.rtt peer_id=7 rtt_us=1234\n",
             "INFO session.rtt peer_id=7 rtt_us=1234\n",
             "1700000001.0 INFO session.state peer_id=7\n"]
    assert hc.parse_rtt(lines) == [(1700000000.25, 7, 1234)]


@pytest.mark.parametrize("text", ["6 walk 0 10", "6 gather 10 10", "6 gather 0 10\n6 gather 20 30"])
def test_parse_windows_rejects(text):
    with pytest.raises(ValueError):
        hc.parse_windows(text.splitlines())


def test_parse_cpu_skips_header_and_nonfinite():
    lines = ["epoch_s,cpu_s\n", "1.0,0.5\n", "2.0,nan\n", "inf,1.0\n", "3.0,0.7\n"]
    assert hc.parse_cpu(lines) == [(1.0, 0.5), (3.0, 0.7)]
