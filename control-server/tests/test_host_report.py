"""control_plane.md 4.6 host_report. 갱신 판정 표(RENEW_DUE, STALE), 확인 경합 케이스 표, 서버 회수 케이스 표, 방 참가 통제 표(ADMISSION).

표는 이 파일이 출처다. 행을 고치려면 여기를 고친다. 변이는 tests/mutants/host_report.py.

needs="store" 인 행은 DynamoDB local 에서 ops.Service 로 돈다 (--store). 순서는 store.on_write 의
"before" 에서 다른 연산을 끼워 넣어 만든다. 하네스(Env)는 tests/test_ops.py 의 것을 쓴다.
"""

import pytest

from controlplane.constants import HOST_REPORT_FULL_S, JOIN_REGISTER_GRACE_S, PUNCH_DELAY_MS, ROOM_LEASE_S, STORAGE_GRACE_S
from controlplane.ops import KEEP, RECLAIM, SKIP, confirm_allowed, reclaim_verdict, room_write_due, stale_items
from test_ops import CAND, CAND_H, NOW, code_of, logs, env, pair_of  # noqa: F401 - logs, env 는 픽스처다


def params(table, needs=None):
    """needs 가 주어지면 그 표시의 행만, 아니면 표시 없는 행만 낸다."""
    out = []
    for c in table:
        if c.get("needs") != needs:
            continue
        marks = [pytest.mark.store] if c.get("needs") == "store" else []
        out.append(pytest.param(c, id=c["id"], marks=marks))
    return out


# ---------------------------------------------------------------------------
# 출처: control_plane.md 4.6 처리 순서 4번과 6.5 TTL. 갱신이 무엇을 쓰는지의 순수 판정(ops.room_write_due,
# ops.stale_items). 저장소 없이 돈다. 연산의 결과는 tests/test_ops.py 의 renew-* 행이 본다.
# ---------------------------------------------------------------------------
_LEFT_MAX = (ROOM_LEASE_S - HOST_REPORT_FULL_S) * 1000   # 이만큼 이하로 남으면 민다
RENEW_DUE = [
    {"id": "fresh-same-lock", "locked": False, "lock": False, "left_ms": _LEFT_MAX + 1, "due": False,
     "note": "남은 임대가 넉넉하고 잠금이 그대로다"},
    {"id": "boundary", "locked": False, "lock": False, "left_ms": _LEFT_MAX, "due": True,
     "note": "ROOM_LEASE_S - HOST_REPORT_FULL_S 와 같으면 민다"},
    {"id": "low", "locked": True, "lock": True, "left_ms": 1, "due": True, "note": "곧 만료된다"},
    {"id": "lock-on", "locked": False, "lock": True, "left_ms": ROOM_LEASE_S * 1000, "due": True,
     "note": "잠금이 바뀌면 남은 임대와 상관없이 쓴다"},
    {"id": "lock-off", "locked": True, "lock": False, "left_ms": ROOM_LEASE_S * 1000, "due": True,
     "note": "푸는 것도 같다"},
    {"id": "fresh-locked", "locked": True, "lock": True, "left_ms": _LEFT_MAX + 1, "due": False,
     "note": "잠긴 방에 같은 잠금을 다시 보낸다"},
]


@pytest.mark.parametrize("case", RENEW_DUE, ids=[c["id"] for c in RENEW_DUE])
def test_renew_due(case):
    room = {"expires_at_ms": NOW + case["left_ms"], "locked": case["locked"]}
    assert room_write_due(room, case["lock"], NOW) is case["due"]


_NOW_S = NOW // 1000
_FLOOR = _NOW_S + STORAGE_GRACE_S // 2   # 남은 ttl 이 STORAGE_GRACE_S 의 절반보다 적으면 다시 쓴다
STALE = [
    {"id": "fresh", "sks": ["PEER#1"], "ttls": {"PEER#1": _FLOOR}, "skip": [], "expect": [],
     "note": "남은 ttl 이 정확히 절반이면 쓰지 않는다"},
    {"id": "stale", "sks": ["PEER#1"], "ttls": {"PEER#1": _FLOOR - 1}, "skip": [], "expect": ["PEER#1"],
     "note": "절반보다 적다"},
    {"id": "unread-ttl", "sks": ["PEER#1"], "ttls": {}, "skip": [], "expect": ["PEER#1"],
     "note": "ttl 을 읽지 못한 항목(서버 회수가 넘긴 PEER#)은 쓴다. 판정 불가를 넉넉함으로 바꾸지 않는다"},
    {"id": "room-excluded", "sks": ["ROOM"], "ttls": {"ROOM": 0}, "skip": [], "expect": [],
     "note": "ROOM 은 room_write_due 가 정한다"},
    {"id": "removed-excluded", "sks": ["VIP#10.100.0.2", "NAME#a"], "ttls": {}, "skip": ["VIP#10.100.0.2"],
     "expect": ["NAME#a"], "note": "2번이 지운 항목은 쓰지 않는다 (6.3 갱신 행)"},
    {"id": "order-kept", "sks": ["PEER#2", "PAIR#1-2", "VIP#10.100.0.3"],
     "ttls": {"PEER#2": _FLOOR - 5, "PAIR#1-2": _FLOOR + 5, "VIP#10.100.0.3": _FLOOR - 1}, "skip": [],
     "expect": ["PEER#2", "VIP#10.100.0.3"], "note": "읽은 순서대로, 넉넉한 항목만 뺀다"},
]


@pytest.mark.parametrize("case", STALE, ids=[c["id"] for c in STALE])
def test_stale_items(case):
    assert stale_items(case["sks"], case["ttls"], set(case["skip"]), NOW) == case["expect"]


# ---------------------------------------------------------------------------
# 출처: control_plane.md 4.6 host_report, 케이스 표 (확인 경합).
#   H 는 호스트의 host_report, P 는 플레이어의 register_candidate 다.
# 열: 순서 | 5번 읽기가 보는 것 | PAIR# 기록 | 호스트가 다음에 하는 것.
# pair_writes 는 "PAIR# 기록" 열의 횟수다. 문서가 횟수를 적지 않은 행은 None.
# 전부 저장소가 있어야 돈다. 마지막 행은 결함 있는 구현을 돌려 이 표가 잡는지 보는 행이다.
# ---------------------------------------------------------------------------
CONFIRM_RACE = [
    {"id": "p-then-h-confirm", "needs": "store",
     "order": "`P` → `H(confirm=[P])`", "read_sees": "P 의 후보 있음",
     "pair_record": "1회", "pair_writes": 1, "host_next": "펀치"},
    {"id": "h-confirm-then-p", "needs": "store",
     "order": "`H(confirm=[P])` → `P`", "read_sees": "P 의 후보 없음",
     "pair_record": "**0회.** 3번의 조건이 안 맞는다", "pair_writes": 0,
     "host_next": "다음 주기에 다시 `confirm`"},
    {"id": "h-without-confirm", "needs": "store",
     "order": "`H` 가 `confirm` 없이 부름", "read_sees": "P 의 후보 있음",
     "pair_record": "0회", "pair_writes": 0,
     "host_next": "응답의 `peers` 를 보고 다음 주기에 `confirm`"},
    {"id": "h-twice-same-p", "needs": "store",
     "order": "같은 `P` 로 `H` 를 두 번", "read_sees": "—",
     "pair_record": "1회. 두 번째는 `PAIR#` 가 이미 있다", "pair_writes": 1, "host_next": "없음"},
    {"id": "departed-and-confirm-same-p", "needs": "store",
     "order": "`H(departed=[P], confirm=[P])`", "read_sees": "P 없음",
     "pair_record": "0회", "pair_writes": 0, "host_next": "없음"},
    {"id": "unconditional-write-impl", "needs": "store",
     "order": "3번을 조건 없이 쓰는 구현", "read_sees": "—",
     "pair_record": "**후보 없는 쌍에도 기록. 이 표가 잡는 결함이다**", "pair_writes": None,
     "host_next": "—"},
]


def _pair_lines(env):
    return env.events("pair.ready")


@pytest.mark.parametrize("case", params(CONFIRM_RACE, "store"))
def test_confirm_race(env, case):
    rid = case["id"]
    host = env.create()
    player = env.join(host)
    env.register(host, cands=CAND_H)
    pid = player["peer_id"]
    if rid == "p-then-h-confirm":
        env.register(player)
        result = env.report(host, confirm=[pid])
        assert result["confirmed"] == [pid]
        assert result["peers"][0]["ready"] is True          # 5번 읽기가 본 것. 호스트는 펀치로 간다
    elif rid == "h-confirm-then-p":
        env.writes.clear()
        result = env.report(host, confirm=[pid])
        assert result["confirmed"] == [] and result["peers"][0]["ready"] is False
        assert env.labels("confirm_pair") == []              # 3번의 조건이 안 맞으면 쓰기를 시도하지 않는다
        env.register(player)
        assert pair_of(env, host, host, player) is None
        assert _pair_lines(env) == []
        assert env.report(host, confirm=[pid])["confirmed"] == [pid]   # 다음 주기에 다시 confirm
        assert len(_pair_lines(env)) == 1
        return
    elif rid == "h-without-confirm":
        env.register(player)
        result = env.report(host)
        assert result["confirmed"] == []
        assert result["peers"] == [{"peer_id": pid, "virtual_ip": player["virtual_ip"], "name": env.names[pid],
                                    "ready": False}]
    elif rid == "h-twice-same-p":
        env.register(player)
        first = env.report(host, confirm=[pid])
        before = pair_of(env, host, host, player)
        env.clock.now += 5_000
        env.clock.mono += 5_000_000_000
        second = env.report(host, confirm=[pid])
        assert first["confirmed"] == [pid] and second["confirmed"] == []
        assert pair_of(env, host, host, player) == before
        assert len(env.labels("confirm_pair")) == 1   # 3번. PAIR# 가 이미 있으면 쓰기를 시도하지 않는다
    elif rid == "departed-and-confirm-same-p":
        env.register(player)
        env.writes.clear()
        result = env.report(host, departed=[pid], confirm=[pid])
        assert result["released"] == [pid] and result["confirmed"] == []
        assert env.labels("confirm_pair") == []   # 회수가 이긴다. 3번이 그 피어를 다시 판정하지 않는다
        assert result["peers"] == []                          # 5번 읽기: P 없음
    elif rid == "unconditional-write-impl":
        # 후보 없는 상대를 confirm 한다. 조건 없이 쓰는 구현은 여기서 PAIR# 를 쓰고 pair.ready 를 낸다.
        result = env.report(host, confirm=[pid])
        assert result["confirmed"] == []
        assert pair_of(env, host, host, player) is None
        assert _pair_lines(env) == []
        return
    else:
        pytest.fail(f"모르는 행 {rid}")
    writes = case["pair_writes"]
    assert len(_pair_lines(env)) == writes
    assert (pair_of(env, host, host, player) is not None) is (writes == 1 and rid != "departed-and-confirm-same-p")
    if writes:
        assert _pair_lines(env) == [f"INFO pair.ready host_peer_id={host['peer_id']} peer_id={pid} "
                                    f"punch_delay_ms={PUNCH_DELAY_MS}"]


@pytest.mark.store
def test_confirm_race_concurrent_host_report(env):
    """h-twice-same-p 의 경합 판. 두 확인이 둘 다 PAIR# 없음을 읽은 뒤 쓴다. 저장소 조건이 하나만 남긴다."""
    host = env.create()
    player = env.join(host)
    env.register(host, cands=CAND_H)
    env.register(player)
    inner = {}
    env.once("confirm_pair", lambda: inner.update(env.report(host, confirm=[player["peer_id"]])))
    outer = env.report(host, confirm=[player["peer_id"]])
    assert inner["confirmed"] == [player["peer_id"]] and outer["confirmed"] == []
    assert outer["peers"][0]["ready"] is True
    assert len(_pair_lines(env)) == 1
    assert env.labels("confirm_pair").count(f"PAIR#{min(host['peer_id'], player['peer_id'])}-"
                                            f"{max(host['peer_id'], player['peer_id'])}") == 2


# ---------------------------------------------------------------------------
# 출처: control_plane.md 4.6 host_report, 처리 순서 3번과 6.3 의 host_report 확인 조건.
# 문서에 표는 없다. 위 확인 경합 표의 순수한 핵심(읽은 값으로 본 사전 조건)만 펼친다.
#   3. confirm 의 각 peer_id 에 대해, 그 피어와 호출자가 둘 다 후보를 1개 이상 갖고 있고
#      그 쌍의 PAIR# 가 없으면 조건부 쓰기로 만든다.
# ---------------------------------------------------------------------------
WITH = {"candidates": [{"ip": "203.0.113.7", "port": 51000, "kind": "reflexive"}]}
EMPTY = {"candidates": []}
NO_ATTR = {}
PAIR = {"punch_delay_ms": 1000}

CONFIRM_CORE = [
    {"id": "both-have", "host": WITH, "other": WITH, "pair": None, "expect": True,
     "note": "둘 다 후보 1개 이상, PAIR# 없음. 확인 경합 표 1행의 사전 조건"},
    {"id": "other-empty", "host": WITH, "other": EMPTY, "pair": None, "expect": False,
     "note": "상대 후보 없음. 확인 경합 표 2행. 쓰면 get_peers 가 빈 후보와 함께 준비 완료를 준다"},
    {"id": "other-no-attr", "host": WITH, "other": NO_ATTR, "pair": None, "expect": False,
     "note": "candidates 속성이 없는 joined 피어(6.3 서버 회수 조건의 attribute_not_exists)"},
    {"id": "host-empty", "host": EMPTY, "other": WITH, "pair": None, "expect": False,
     "note": "호출자 쪽도 후보가 있어야 한다. '둘 다'"},
    {"id": "other-absent", "host": WITH, "other": None, "pair": None, "expect": False,
     "note": "상대 PEER# 가 없다. 확인 경합 표 5행처럼 회수된 피어"},
    {"id": "pair-exists", "host": WITH, "other": WITH, "pair": PAIR, "expect": False,
     "note": "이미 확인된 쌍. 확인 경합 표 4행의 두 번째 호출"},
]


@pytest.mark.parametrize("case", params(CONFIRM_CORE))
def test_confirm_core(case):
    assert confirm_allowed(case["host"], case["other"], case["pair"]) is case["expect"]


# ---------------------------------------------------------------------------
# 출처: control_plane.md 4.6 host_report, 서버 회수 케이스 표 (피어 | 시각 | 결과).
#   J 는 joined_at_ms, G 는 JOIN_REGISTER_GRACE_S * 1000 이다.
# 대상 조건: 호스트가 아니다. 후보가 비어 있다(5.3 joined). joined_at_ms + G <= now.
# expect 는 ops.reclaim_verdict 의 판정이다. SKIP 은 남기고 7.5 peer.reclaim_skipped 를 낸다.
# ---------------------------------------------------------------------------
HOST_ID = 11
PEER_ID = 22
J = 1_700_000_000_000
G = JOIN_REGISTER_GRACE_S * 1000


def peer(**over):
    base = {"peer_id": PEER_ID, "virtual_ip": "10.100.0.2", "candidates": [], "client_nonce": "n",
            "joined_at_ms": J}
    base.update(over)
    return {k: v for k, v in base.items() if v is not ...}


RECLAIM_CASES = [
    {"id": "empty-before-grace", "who": "후보 없음", "when": "`now < J + G`",
     "peer": peer(), "now": J + G - 1, "expect": KEEP, "reason": None, "note": "남는다"},
    {"id": "empty-at-grace", "who": "후보 없음", "when": "`now == J + G`",
     "peer": peer(), "now": J + G, "expect": RECLAIM, "reason": None,
     "note": "**지운다.** 경계는 회수 쪽이다. `released` 에 담긴다"},
    {"id": "empty-after-grace", "who": "후보 없음", "when": "`now > J + G`",
     "peer": peer(), "now": J + G + 1, "expect": RECLAIM, "reason": None,
     "note": "지운다. 그 주소가 다시 배정 대상이 된다. 어느 참가가 받는지는 2.5 배정 순서다"},
    {"id": "has-candidates-after-grace", "who": "후보 있음", "when": "`now > J + G`",
     "peer": peer(candidates=[{"ip": "203.0.113.7", "port": 51000, "kind": "reflexive"}]),
     "now": J + G + 1, "expect": KEEP, "reason": None,
     "note": "남는다. 터널이 있을 수 있는 피어는 호스트만 회수한다"},
    {"id": "registers-between-read-and-delete", "needs": "store",
     "who": "후보 없음, 읽은 뒤 지우기 전에 등록", "when": "`now > J + G`",
     "peer": None, "now": None, "expect": KEEP, "reason": None,
     "note": "**남는다.** 삭제 조건이 실패한다. 조건 없이 지우는 구현이 이 행에서 걸린다"},
    {"id": "host-self-empty", "who": "호스트 자신, 후보 없음", "when": "`now > J + G`",
     "peer": peer(peer_id=HOST_ID), "now": J + G + 1, "expect": KEEP, "reason": None,
     "note": "남는다. 지우면 호출자 자신이 사라진다"},
    {"id": "join-retry-with-reclaimed-nonce", "needs": "store",
     "who": "회수된 피어의 nonce 로 `join_room` 재시도", "when": "-",
     "peer": None, "now": None, "expect": None, "reason": None,
     "note": "새 참가다. `NONCE#` 가 없으므로 4.3 의 멱등 응답이 아니다. 위 \"왜 90초인가\" 의 첫 항 "
             "때문에 정상 클라이언트의 재시도는 회수보다 먼저 끝난다"},
    {"id": "joined-at-missing", "who": "`joined_at_ms` 필드 없음", "when": "-",
     "peer": peer(joined_at_ms=...), "now": J + G + 1, "expect": SKIP,
     "reason": "joined_at_unreadable",
     "note": "**남는다.** 판정 불가를 회수로 바꾸지 않는다. 7.5 로그의 `peer.reclaim_skipped` 를 "
             "남긴다. 요청 전체를 `internal` 로 끝내면 그 방의 임대 갱신까지 막힌다"},
]


@pytest.mark.parametrize("case", params(RECLAIM_CASES))
def test_reclaim(case):
    assert reclaim_verdict(case["peer"], HOST_ID, case["now"]) == (case["expect"], case["reason"])


@pytest.mark.parametrize("case", params(RECLAIM_CASES, "store"))
def test_reclaim_store(env, case):
    rid = case["id"]
    host = env.create()
    nonce = env.nonce()
    player = env.join(host, nonce)
    pid = player["peer_id"]
    env.clock.now = NOW + G + 1   # 유예가 지났다 (now > J + G)
    if rid == "registers-between-read-and-delete":
        # 1번에서 후보 없음을 읽은 뒤, 서버 회수의 삭제 직전에 플레이어가 등록한다.
        env.once("reclaim_peer", lambda: env.register(player))
        result = env.report(host)
        assert result["released"] == []
        assert env.labels("reclaim_peer") == [f"PEER#{pid}"]   # 지우려 했고 조건이 막았다
        assert env.raw(host["room_id"], f"PEER#{pid}")["candidates"] == CAND
        assert env.raw(f"NONCE#{nonce}", "NONCE") is not None
        assert env.events("peer.released") == []
        assert [p["peer_id"] for p in result["peers"]] == [pid]
    elif rid == "join-retry-with-reclaimed-nonce":
        result = env.report(host)
        assert result["released"] == [pid]
        assert env.events("peer.released") == [
            f"INFO peer.released peer_id={pid} virtual_ip={player['virtual_ip']} by=server"]
        assert env.raw(f"NONCE#{nonce}", "NONCE") is None
        again = env.join(host, nonce)
        assert again["peer_id"] != pid and again["peer_token"] != player["peer_token"]
        assert again["virtual_ip"] == "10.100.0.2"           # 2.5 배정 순서. 비었으므로 같은 값이 나온다
        assert env.raw(f"NONCE#{nonce}", "NONCE")["peer_id"] == again["peer_id"]
        assert code_of(lambda: env.register(player)) == "unauthorized"
    else:
        pytest.fail(f"모르는 행 {rid}")


# ---------------------------------------------------------------------------
# 표 밖 행. 출처는 control_plane.md 4.6 서버 회수의 판정 순서 표다.
#   판정 순서: peer_id 판독 -> 호스트면 KEEP -> 후보 판독 -> 후보 있으면 KEEP -> joined_at_ms 판독
#   -> 경계 -> 지울 키(virtual_ip, client_nonce) 판독. 읽을 수 없으면 SKIP 이고 회수하지 않는다
#   (위 표 마지막 행과 같은 원칙).
#   candidates 속성이 없으면 빈 것이다. 6.3 서버 회수 조건의 attribute_not_exists(candidates) 와 같다.
# 모든 행이 now > J + G 다. 판독 규칙이 없으면 회수로 떨어지는 시각이다.
# ---------------------------------------------------------------------------
CAND = [{"ip": "203.0.113.7", "port": 51000, "kind": "reflexive"}]

RECLAIM_READ = [
    {"id": "candidates-attr-absent", "peer": peer(candidates=...), "expect": RECLAIM, "reason": None,
     "note": "속성 없음은 빈 것이다 (5.3 joined, 6.3 조건). 경계 행과 같이 회수한다"},
    {"id": "peer-id-absent", "peer": peer(peer_id=...), "expect": SKIP, "reason": "peer_id_unreadable",
     "note": "호스트인지 알 수 없다. 호스트를 지우면 호출자 자신이 사라진다"},
    {"id": "peer-id-not-int", "peer": peer(peer_id=str(PEER_ID)), "expect": SKIP, "reason": "peer_id_unreadable",
     "note": "정수가 아니면 없는 것과 같다. 저장소 숫자는 store 가 int 로 바꿔 넘긴다"},
    {"id": "peer-id-bool", "peer": peer(peer_id=True), "expect": SKIP, "reason": "peer_id_unreadable",
     "note": "bool 은 Python 에서 int 의 하위형이지만 peer_id 가 아니다"},
    {"id": "peer-id-absent-with-candidates", "peer": peer(peer_id=..., candidates=CAND), "expect": SKIP,
     "reason": "peer_id_unreadable", "note": "peer_id 판독이 맨 앞이다"},
    {"id": "candidates-not-list", "peer": peer(candidates="x"), "expect": SKIP,
     "reason": "candidates_unreadable", "note": "리스트가 아니면 후보가 있는지 알 수 없다"},
    {"id": "candidates-null", "peer": peer(candidates=None), "expect": SKIP,
     "reason": "candidates_unreadable", "note": "속성은 있는데 리스트가 아니다. 없음과 다르다"},
    {"id": "candidates-not-list-host", "peer": peer(peer_id=HOST_ID, candidates="x"), "expect": KEEP,
     "reason": None, "note": "호스트 판정이 후보 판독보다 먼저다. 호스트는 판독할 필요 없이 남는다"},
    {"id": "joined-at-not-int", "peer": peer(joined_at_ms=str(J)), "expect": SKIP,
     "reason": "joined_at_unreadable", "note": "정수가 아니면 없는 것과 같다"},
    {"id": "joined-at-bool", "peer": peer(joined_at_ms=True), "expect": SKIP, "reason": "joined_at_unreadable",
     "note": "bool 은 Python 에서 int 의 하위형이지만 시각이 아니다. True 를 1 로 읽으면 회수한다"},
    {"id": "joined-at-absent-with-candidates", "peer": peer(joined_at_ms=..., candidates=CAND), "expect": KEEP,
     "reason": None, "note": "후보가 있으면 joined_at_ms 를 볼 필요가 없다. 로그를 내지 않는다"},
    {"id": "joined-at-absent-host", "peer": peer(peer_id=HOST_ID, joined_at_ms=...), "expect": KEEP,
     "reason": None, "note": "호스트는 joined_at_ms 를 볼 필요가 없다"},
    # 판정 순서 6번. 유예가 지났을 때 지울 키(VIP#, NONCE#)를 만들 수 있는가.
    {"id": "keys-vip-absent", "peer": peer(virtual_ip=...), "expect": SKIP, "reason": "keys_unreadable",
     "note": "virtual_ip 가 없으면 VIP# 키를 만들 수 없다. 지우지 않는다"},
    {"id": "keys-vip-not-str", "peer": peer(virtual_ip=167772162), "expect": SKIP, "reason": "keys_unreadable",
     "note": "문자열이 아니면 없는 것과 같다"},
    {"id": "keys-nonce-absent", "peer": peer(client_nonce=...), "expect": SKIP, "reason": "keys_unreadable",
     "note": "client_nonce 가 없으면 NONCE# 키를 만들 수 없다"},
    {"id": "keys-nonce-not-str", "peer": peer(client_nonce=7), "expect": SKIP, "reason": "keys_unreadable",
     "note": "문자열이 아니면 없는 것과 같다"},
    {"id": "keys-absent-before-grace", "peer": peer(virtual_ip=..., joined_at_ms=J + 2), "expect": KEEP,
     "reason": None, "note": "5번이 6번보다 먼저다. 유예가 남았으면 키를 볼 필요 없이 남고 로그를 내지 않는다"},
]


@pytest.mark.parametrize("case", params(RECLAIM_READ))
def test_reclaim_read(case):
    assert reclaim_verdict(case["peer"], HOST_ID, J + G + 1) == (case["expect"], case["reason"])


# ---------------------------------------------------------------------------
# 출처: control_plane.md 4.3 join_room 의 "잠긴 방의 새 참가는 room_locked 다", 4.6 host_report 의 수락과 거절,
# 처리 순서 2번과 4번, "거절은 PAIR# 가 있는 피어를 지우지 않는다", 6.3 의 거절 행과 취소 사유 2번,
# ADR 0043 방 참가 통제. 문서에 표는 없다. 규칙마다 한 행이다. 전부 저장소가 있어야 돈다.
# ---------------------------------------------------------------------------
ADMISSION = [
    {"id": "locked-join", "needs": "store",
     "note": "잠긴 방의 새 참가는 room_locked 다. 자리를 선점하지 않고 풀을 돌지 않는다. 트랜잭션을 시도하지 않는다"},
    {"id": "unlock-join", "needs": "store",
     "note": "잠금 해제. lock 을 생략한 다음 host_report 가 잠금을 거짓으로 쓰고, 그 뒤의 참가가 성공한다"},
    {"id": "locked-same-nonce", "needs": "store",
     "note": "같은 client_nonce 의 재시도는 잠긴 방에서도 처음 발급한 것을 준다. 잠기기 전에 성립한 참가다"},
    {"id": "locked-expired", "needs": "store",
     "note": "만료가 잠금보다 먼저다. 잠긴 채 만료된 방은 room_expired 다"},
    {"id": "locked-between-read-and-write", "needs": "store",
     "note": "사전 읽기 뒤 트랜잭션 직전에 호스트가 잠갔다. ROOM ConditionCheck 가 막고 room_locked 다. 다음 주소로 "
             "넘어가지 않는다"},
    {"id": "unlocked-before-reread", "needs": "store",
     "note": "ConditionCheck 가 잠금으로 실패한 뒤 다시 읽기 전에 잠금이 풀렸다. 취소 사유 2번의 internal 이다"},
    {"id": "reject-frees-seat", "needs": "store",
     "note": "거절한 참가자의 자리가 바로 빈다. PEER#, VIP#, NAME#, NONCE# 가 지워지고 peer.released 가 by=reject 다. "
             "그 주소를 다음 참가자가 받는다. 거절된 참가자의 get_peers 는 unauthorized 다"},
    {"id": "reject-registered", "needs": "store",
     "note": "후보를 등록했지만 수락하지 않은 참가자도 거절로 지운다. PAIR# 가 없기 때문이다"},
    {"id": "reject-paired-kept", "needs": "store",
     "note": "거절은 PAIR# 가 있는 피어를 지우지 않는다. released 에 담지 않고 오류도 아니다. 그 피어의 ttl 은 갱신이 민다"},
    {"id": "reject-paired-race", "needs": "store",
     "note": "읽은 뒤 거절을 쓰기 전에 다른 host_report 가 그 쌍을 확인했다. PAIR# ConditionCheck 가 막는다"},
    {"id": "reject-and-confirm", "needs": "store",
     "note": "같은 요청의 reject 와 confirm 이 같은 peer_id 를 담으면 회수가 이긴다. 3번이 그 피어를 다시 판정하지 않는다"},
    {"id": "reject-paired-and-confirm", "needs": "store",
     "note": "거절이 PAIR# 때문에 지우지 않은 피어도 3번이 다시 판정하지 않는다. 확인 쓰기를 시도하지 않는다"},
    {"id": "reject-not-reclaimed", "needs": "store",
     "note": "reject 에 든 피어는 서버 회수가 다시 판정하지 않는다. 유예가 지난 후보 없는 참가자의 회수는 by=reject 다"},
    {"id": "reject-race-not-reclaimed", "needs": "store",
     "note": "위 행의 경합 판. 다른 요청이 먼저 지워 이 요청의 released 에 없어도 reject 의 대상은 서버 회수가 다시 "
             "판정하지 않는다"},
    {"id": "reject-unknown-and-self", "needs": "store",
     "note": "없는 peer_id 와 호출자 자신은 건너뛴다. 쓰기를 시도하지 않고 released 가 비고 오류가 아니다"},
    {"id": "reject-nonce-unreadable", "needs": "store",
     "note": "대상의 client_nonce 만 읽을 수 없으면 NONCE# 만 빼고 지운다 (6.3 거절 행)"},
    {"id": "reject-peer-unreadable", "needs": "store",
     "note": "대상 PEER# 를 읽을 수 없으면 internal 이다. 지우지 않는다"},
]


def _set_attr(env, room_id, sk, name, value):
    env.store.client.update_item(TableName=env.store.table, Key={"pk": {"S": room_id}, "sk": {"S": sk}},
                                 UpdateExpression="SET #a = :v", ExpressionAttributeNames={"#a": name},
                                 ExpressionAttributeValues={":v": value})


@pytest.mark.parametrize("case", params(ADMISSION, "store"))
def test_admission(env, case, monkeypatch):
    rid = case["id"]
    host = env.create()
    room_id = host["room_id"]
    if rid == "locked-join":
        env.report(host, lock=True)
        before = env.sks(room_id)
        env.writes.clear()
        assert code_of(lambda: env.join(host)) == "room_locked"
        assert env.writes == [] and env.sks(room_id) == before
        assert env.events("vip.claimed") == []
    elif rid == "unlock-join":
        env.report(host, lock=True)
        assert code_of(lambda: env.join(host)) == "room_locked"
        env.report(host)
        assert env.raw(room_id, "ROOM")["locked"] is False
        assert env.join(host)["virtual_ip"] == "10.100.0.2"
    elif rid == "locked-same-nonce":
        nonce = env.nonce()
        first = env.join(host, nonce)
        env.report(host, lock=True)
        env.writes.clear()
        assert env.join(host, nonce) == first
        assert env.writes == []
    elif rid == "locked-expired":
        env.report(host, lock=True)
        env.clock.now = NOW + ROOM_LEASE_S * 1000
        assert code_of(lambda: env.join(host)) == "room_expired"
    elif rid == "locked-between-read-and-write":
        env.once("join_room", lambda: env.report(host, lock=True))
        assert code_of(lambda: env.join(host)) == "room_locked"
        assert len(env.labels("join_room")) == 1
        assert [sk for sk in env.sks(room_id) if sk.startswith("VIP#")] == ["VIP#10.100.0.1"]
    elif rid == "unlocked-before-reread":
        env.once("join_room", lambda: env.report(host, lock=True))
        real = env.store.get_room
        calls = []

        def get_room(rid_):
            calls.append(rid_)
            if len(calls) == 1:   # 취소 사유 2번의 다시 읽기 직전. 사전 읽기는 Query 다 (2.5)
                env.report(host, lock=False)
            return real(rid_)
        monkeypatch.setattr(env.store, "get_room", get_room)
        assert code_of(lambda: env.join(host)) == "internal"
        assert len(calls) == 1 and len(env.labels("join_room")) == 1
    elif rid == "reject-frees-seat":
        nonce = env.nonce()
        player = env.join(host, nonce, name="Mallory")
        pid = player["peer_id"]
        result = env.report(host, reject=[pid])
        assert result["released"] == [pid] and result["peers"] == []
        assert env.events("peer.released") == [f"INFO peer.released peer_id={pid} virtual_ip=10.100.0.2 by=reject"]
        assert sorted(env.sks(room_id)) == sorted(["ROOM", f"PEER#{host['peer_id']}", "VIP#10.100.0.1",
                                                   f"NAME#{env.names[host['peer_id']].lower()}"])
        assert env.raw(f"NONCE#{nonce}", "NONCE") is None
        assert code_of(lambda: env.get_peers(player)) == "unauthorized"
        assert env.join(host, name="Mallory")["virtual_ip"] == "10.100.0.2"
    elif rid == "reject-registered":
        player = env.join(host)
        env.register(host, cands=CAND_H)
        env.register(player)
        result = env.report(host, reject=[player["peer_id"]])
        assert result["released"] == [player["peer_id"]]
        assert env.raw(room_id, f"PEER#{player['peer_id']}") is None
    elif rid in ("reject-paired-kept", "reject-paired-race", "reject-paired-and-confirm"):
        player = env.join(host)
        pid = player["peer_id"]
        env.register(host, cands=CAND_H)
        env.register(player)
        if rid == "reject-paired-race":
            env.once("reject_peer", lambda: env.report(host, confirm=[pid]))
        else:
            env.report(host, confirm=[pid])
        env.writes.clear()
        env.logs.clear()
        env.age_ttls(room_id)
        if rid == "reject-paired-and-confirm":
            env.store.client.delete_item(TableName=env.store.table, Key={"pk": {"S": room_id},
                                         "sk": {"S": f"PAIR#{min(host['peer_id'], pid)}-{max(host['peer_id'], pid)}"}})
            # 1번의 읽기는 PAIR# 없음을 본다. 거절 직전에 다른 요청이 그 쌍을 확인한다.
            env.once("reject_peer", lambda: env.report(host, confirm=[pid]))
            result = env.report(host, reject=[pid], confirm=[pid])
            assert result["confirmed"] == []
            assert env.labels("confirm_pair") == [pair_sk_of(host, player)]   # 끼어든 요청의 것 하나뿐이다
        else:
            result = env.report(host, reject=[pid])
        assert result["released"] == []
        assert env.events("peer.released") == []
        assert env.raw(room_id, f"PEER#{pid}") is not None
        assert pair_of(env, host, host, player) is not None
        assert [p["ready"] for p in result["peers"]] == [True]
        if rid == "reject-paired-kept":
            assert f"PEER#{pid}" in env.labels("renew_item")
    elif rid == "reject-and-confirm":
        player = env.join(host)
        env.register(host, cands=CAND_H)
        env.register(player)
        env.writes.clear()
        result = env.report(host, reject=[player["peer_id"]], confirm=[player["peer_id"]])
        assert result["released"] == [player["peer_id"]] and result["confirmed"] == []
        assert env.labels("confirm_pair") == []
        assert pair_of(env, host, host, player) is None
    elif rid == "reject-not-reclaimed":
        player = env.join(host)
        env.clock.now = NOW + G + 1
        env.writes.clear()
        result = env.report(host, reject=[player["peer_id"]])
        assert result["released"] == [player["peer_id"]]
        assert env.labels("reclaim_peer") == []
        assert [line.rsplit(" ", 1)[1] for line in env.events("peer.released")] == ["by=reject"]
    elif rid == "reject-race-not-reclaimed":
        player = env.join(host)
        env.clock.now = NOW + G + 1
        env.once("reject_peer", lambda: env.report(host, departed=[player["peer_id"]]))
        env.writes.clear()
        result = env.report(host, reject=[player["peer_id"]])
        assert result["released"] == []
        assert env.labels("reclaim_peer") == []
        assert [line.rsplit(" ", 1)[1] for line in env.events("peer.released")] == ["by=host"]
    elif rid == "reject-unknown-and-self":
        player = env.join(host)
        env.writes.clear()
        unknown = 4_000_000_000 if player["peer_id"] != 4_000_000_000 else 4_000_000_001
        result = env.report(host, reject=[unknown, host["peer_id"]])
        assert result["released"] == [] and env.labels("reject_peer") == []
        assert env.raw(room_id, f"PEER#{host['peer_id']}") is not None
        assert [p["peer_id"] for p in result["peers"]] == [player["peer_id"]]
    elif rid == "reject-nonce-unreadable":
        nonce = env.nonce()
        player = env.join(host, nonce)
        _set_attr(env, room_id, f"PEER#{player['peer_id']}", "client_nonce", {"N": "7"})
        result = env.report(host, reject=[player["peer_id"]])
        assert result["released"] == [player["peer_id"]]
        assert env.raw(room_id, f"PEER#{player['peer_id']}") is None
        assert env.raw(room_id, f"VIP#{player['virtual_ip']}") is None
        assert env.raw(f"NONCE#{nonce}", "NONCE") is not None
    elif rid == "reject-peer-unreadable":
        player = env.join(host)
        _set_attr(env, room_id, f"PEER#{player['peer_id']}", "virtual_ip", {"N": "7"})
        env.writes.clear()
        assert code_of(lambda: env.report(host, reject=[player["peer_id"]])) == "internal"
        assert env.labels("reject_peer") == []
        assert env.raw(room_id, f"PEER#{player['peer_id']}") is not None
    else:
        pytest.fail(f"모르는 행 {rid}")


def pair_sk_of(a, b):
    lo, hi = sorted((a["peer_id"], b["peer_id"]))
    return f"PAIR#{lo}-{hi}"
