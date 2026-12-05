"""hostupload 와 txsample. 케이스 표가 ADR 0053 의 규칙을 따른다.

    python -m pytest -q -p no:cacheprovider tools/host-cost
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hostupload as hu  # noqa: E402
import txsample  # noqa: E402
from hostcost import Window  # noqa: E402


def W(start=0.0, end=300.0):
    return Window(2, "gather", start, end)


def series(rates, pkts=0, start=0.0, step=1.0):
    """초마다 rates[i] Mbps 의 IP 바이트와 pkts 개의 패킷이 더해지는 누적 표본."""
    t, b, p = start, 0, 0
    out = [(t, b, p)]
    for r in rates:
        t += step
        b += round(r * 1e6 / 8 * step) + 14 * pkts  # 이더넷 머리. 구현의 상수와 따로 적는다
        p += pkts
        out.append((t, b, p))
    return out


@pytest.mark.parametrize("rates, pkts, mean, p95, peak", [
    ([1.0] * 300, 0, 1.0, 1.0, 1.0),
    ([1.0] * 300, 100, 1.0, 1.0, 1.0),                       # 이더넷 머리는 값에 들지 않는다
    ([1.0] * 299 + [11.0], 10, 1 + 10 / 300, 1.0, 11.0),     # 한 번의 몰림은 최댓값에만
    ([1.0] * 280 + [5.0] * 20, 10, 1 + 80 / 300, 5.0, 5.0),  # 5% 넘게 몰리면 p95 에 든다
    ([1.0] * 285 + [5.0] * 15, 10, 1 + 60 / 300, 1.0, 5.0),  # 정확히 5% 는 p95 에 들지 않는다
])
def test_values(rates, pkts, mean, p95, peak):
    v = hu.upload_mbps(series(rates, pkts), W())
    assert v == pytest.approx((mean, p95, peak))


def test_p95_is_nearest_rank():
    rates = [float(i) for i in range(1, 21)]  # 20개. ceil(0.95 * 20) = 19 번째
    v = hu.upload_mbps(series(rates), W(0.0, 20.0))
    assert v[1] == pytest.approx(19.0)


def test_p95_rounds_rank_up():
    rates = [float(i) for i in range(1, 11)]  # 10개. ceil(9.5) = 10 번째
    v = hu.upload_mbps(series(rates), W(0.0, 10.0))
    assert v[1] == pytest.approx(10.0)


def test_mean_is_total_over_time_not_mean_of_rates():
    s = [(0.0, 0, 0), (2.0, 0, 0), (3.0, 125_000, 0), (4.0, 250_000, 0)]  # 2초 동안 0, 그다음 1초씩 1 Mbps
    assert hu.upload_mbps(s, W(0.0, 4.0))[0] == pytest.approx(0.5)


def test_rate_uses_actual_sample_spacing():
    s = [(0.0, 0, 0), (2.0, 250_000, 0)] + [(2.0 + i, 250_000 + 125_000 * i, 0) for i in range(1, 299)]  # 2초 간격은 허용
    v = hu.upload_mbps(s, W())
    assert v[2] == pytest.approx(1.0)  # 2초에 2 Mbit 이면 1 Mbps 다. 1초로 나누면 2 가 된다


@pytest.mark.parametrize("start, end", [(0.0, 297.0), (3.0, 300.0)])  # 한쪽 끝에서 2초 넘게 비었다
def test_none_when_samples_do_not_reach_edges(start, end):
    s = [x for x in series([1.0] * 300) if start <= x[0] <= end]
    assert hu.upload_mbps(s, W()) is None


@pytest.mark.parametrize("field", [1, 2])  # 바이트나 패킷이 줄었다. 네임스페이스를 다시 만들었다
def test_none_when_counter_goes_down(field):
    s = [list(x) for x in series([1.0] * 300, pkts=10)]
    s[150][field] = 0
    assert hu.upload_mbps([tuple(x) for x in s], W()) is None


def test_none_when_interior_gap_breaks_resolution():
    s = [x for x in series([1.0] * 300) if not 100 < x[0] < 103]  # 100 에서 103 까지 3초가 빈다
    assert hu.upload_mbps(s, W()) is None


def test_none_when_time_does_not_advance():
    s = series([1.0] * 300)
    s[150] = (s[149][0], s[150][1], s[150][2])
    assert hu.upload_mbps(s, W()) is None


def test_none_with_one_sample():
    assert hu.upload_mbps([(150.0, 0, 0)], W(149.0, 151.0)) is None


def test_ignores_samples_outside_window():
    s = [(-10.0, 0, 0)] + series([1.0] * 300, start=0.0)
    s = [(t, b + 10**9 if t >= 0 else b, p) for t, b, p in s] + [(400.0, 10**12, 0)]
    assert hu.upload_mbps(s, W()) == pytest.approx((1.0, 1.0, 1.0))


def test_parse_upload_skips_header_and_bad_lines():
    lines = ["epoch_s,bytes,packets\n", "1.0,100,2\n", "inf,1,1\n", "2.0,x,1\n", "3.0,1\n", "4.0,300,4\n"]
    assert hu.parse_upload(lines) == [(1.0, 100, 2), (4.0, 300, 4)]


PROC_NET_DEV = """Inter-|   Receive                                                |  Transmit
 face |bytes    packets errs drop fifo frame compressed multicast|bytes    packets errs drop fifo colls carrier compressed
    lo:    5000      50    0    0    0     0          0         0     5000      50    0    0    0     0       0          0
  hcv1:   77777     777    0    0    0     0          0         0      100       1    0    0    0     0       0          0
 hcv12:   88888     888    0    0    0     0          0         0     1000      10    0    0    0     0       0          0
hcv1-n:       0       0    0    0    0     0          0         0        7       7    0    0    0     0       0          0
  hcbr:       0       0    0    0    0     0          0         0       50       5    0    0    0     0       0          0
  wlo1:       0       0    0    0    0     0          0         0        9       9    0    0    0     0       0          0
"""


def test_txsample_sums_bridge_side_veth_transmit_only():
    assert txsample.totals(PROC_NET_DEV) == (1100, 11)
