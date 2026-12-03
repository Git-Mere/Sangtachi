"""tests/harness/cp_harness.py 의 시험. 하네스는 시험 전용이고 배포하지 않는다.

주입 판정(check_rule, Injections.take, parse_command, RateClock)은 케이스 표로 본다. 하네스 프로세스 전체는
store 표시 행이 DynamoDB local 에서 띄워 본다. 표의 출처는 이 파일이다. control_plane.md 에 이 하네스의 표는 없다.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import socket
import ssl
import subprocess
import sys
import time
from pathlib import Path

import pytest

from controlplane.ops import PARTICIPANT_POOL
from harness import cp_harness as H

HARNESS = Path(H.__file__).resolve()
PY = sys.executable


def tls_connect(port: int, timeout: float) -> ssl.SSLSocket:
    """하네스의 제어 서버에 TLS 로 붙는다 (control_plane.md 3.6). 인증서는 확인하지 않는다."""
    raw = socket.create_connection(("127.0.0.1", port), timeout=timeout)
    return H.client_tls().wrap_socket(raw, server_hostname="harness")

# ---------------------------------------------------------------- check_rule

RULE_CASES = [
    # (kind, op, count, params, ok, note)
    ("delay", "create_room", 1, {"ms": 1500, "when": "after"}, True, "delay one op after dispatch"),
    ("delay", "*", 3, {"ms": 0, "when": "before"}, True, "any op, zero ms"),
    ("delay", "create_room", 1, {"ms": 60_001, "when": "after"}, False, "ms over the cap"),
    ("delay", "create_room", 1, {"ms": -1, "when": "after"}, False, "negative ms"),
    ("delay", "create_room", 1, {"ms": True, "when": "after"}, False, "bool is not an int"),
    ("delay", "create_room", 1, {"ms": 10, "when": "during"}, False, "unknown when"),
    ("delay", "create_room", 1, {"ms": 10}, False, "missing when"),
    ("delay", "make_room", 1, {"ms": 10, "when": "after"}, False, "unknown op"),
    ("error", "join_room", 1, {"code": "room_full", "when": "before"}, True, "error code from errors.STATUS"),
    ("error", "host_report", 2, {"code": "unauthorized", "when": "before"}, True, "host_report error"),
    ("error", "create_room", 1, {"code": "internal", "when": "after"}, True, "error after a successful dispatch"),
    ("error", "create_room", 1, {"code": "internal"}, False, "error needs when"),
    ("error", "create_room", 1, {"code": "internal", "when": "later"}, False, "unknown when for error"),
    ("error", "join_room", 1, {"code": "too_large", "when": "before"}, False, "too_large has two statuses, not offered"),
    ("error", "join_room", 1, {"code": "teapot", "when": "before"}, False, "unknown code"),
    ("error", "join_room", 1, {"code": "room_full", "when": "before", "ms": 1}, False, "extra parameter"),
    ("error", "join_room", 0, {"code": "room_full", "when": "before"}, False, "count zero"),
    ("error", "join_room", 101, {"code": "room_full", "when": "before"}, False, "count over the cap"),
    ("error", "join_room", "1", {"code": "room_full", "when": "before"}, False, "count as text"),
    ("after_commit", "join_room", 2, {}, True, "store write label"),
    ("after_commit", "register_candidates", 1, {}, True, "label differs from op name"),
    ("after_commit", "register_candidate", 1, {}, False, "op name is not a store label"),
    ("after_commit", "*", 1, {}, False, "after_commit needs one label"),
    ("hold", "*", 1, {}, True, "hold any"),
    ("hold", "create_room", 1, {}, False, "hold cannot pick an op"),
    ("drop", "*", 1, {}, True, "drop any"),
    ("drop", "*", 1, {"ms": 1}, False, "drop takes no parameter"),
    ("sleep", "*", 1, {}, False, "unknown kind"),
]


@pytest.mark.parametrize("kind,op,count,params,ok,note", RULE_CASES, ids=[c[-1] for c in RULE_CASES])
def test_check_rule(kind, op, count, params, ok, note):
    if ok:
        H.check_rule(kind, op, count, params)
    else:
        with pytest.raises(ValueError):
            H.check_rule(kind, op, count, params)


# ---------------------------------------------------------------- Injections.take

def test_take_matches_kind_and_op_and_counts_down():
    inj = H.Injections()
    inj.add("error", "join_room", 2, code="room_full", when="before")
    assert inj.take("error", "create_room") is None          # 다른 연산
    assert inj.take("delay", "join_room") is None            # 다른 종류
    assert inj.take("error", "join_room")["code"] == "room_full"
    assert inj.take("error", "join_room")["code"] == "room_full"
    assert inj.take("error", "join_room") is None            # 두 번으로 끝났다
    assert inj.pending() == []
    assert inj.fired["error"] == 2


def test_take_star_matches_every_op_and_rules_are_first_in_first_out():
    inj = H.Injections()
    inj.add("error", "*", 1, code="internal", when="before")
    inj.add("error", "create_room", 1, code="unavailable", when="before")
    assert inj.take("error", "create_room")["code"] == "internal"
    assert inj.take("error", "create_room")["code"] == "unavailable"
    assert inj.take("error", "get_peers") is None


def test_take_skips_a_rule_for_another_op_to_reach_a_later_match():
    inj = H.Injections()
    inj.add("error", "host_report", 1, code="unauthorized", when="before")
    inj.add("error", "join_room", 1, code="room_full", when="before")
    assert inj.take("error", "join_room")["code"] == "room_full"
    assert [r["op"] for r in inj.pending()] == ["host_report"]


def test_take_match_filters_on_rule_parameters():
    inj = H.Injections()
    inj.add("error", "create_room", 1, code="internal", when="after")
    assert inj.take("error", "create_room", when="before") is None
    assert inj.take("error", "create_room", when="after")["code"] == "internal"


def test_clear_drops_rules_offset_and_tally():
    inj = H.Injections()
    inj.add("hold", "*", 3)
    inj.take("hold", "*")
    inj.offset_ms = 5
    inj.clear()
    assert inj.pending() == [] and inj.offset_ms == 0 and not inj.fired


def test_add_rejects_a_bad_rule_and_keeps_the_queue():
    inj = H.Injections()
    with pytest.raises(ValueError):
        inj.add("delay", "create_room", 1, ms=10, when="sometime")
    assert inj.pending() == []


# ---------------------------------------------------------------- parse_command

PARSE_CASES = [
    ("ping", ("ping", {})),
    ("delay op=create_room count=1 ms=1500 when=after", ("delay", {"op": "create_room", "count": 1, "ms": 1500,
                                                                 "when": "after"})),
    ("error op=* count=2 code=internal when=after", ("error", {"op": "*", "count": 2, "code": "internal",
                                                              "when": "after"})),
    ("error op=* count=2 code=internal", ValueError),          # when 은 필수
    ("  clock   offset_ms=-200000  ", ("clock", {"offset_ms": -200000})),
    ("room id=abcdef", ("room", {"id": "abcdef"})),
    ("", ValueError),
    ("DELAY op=x count=1 ms=1 when=after", ValueError),       # 대소문자를 가린다
    ("delay op=create_room count=1 ms=1500", ValueError),     # 빠진 인자
    ("ping extra=1", ValueError),                             # 남는 인자
    ("delay op=a count=1 count=2 ms=1 when=after", ValueError),  # 같은 인자 두 번
    ("delay op=create_room count=one ms=1 when=after", ValueError),
    ("delay op=create_room count=1.5 ms=1 when=after", ValueError),
    ("room id=", ValueError),
    ("room id=a\u00e9", ValueError),                          # ASCII 밖
    ("room id=a/b", ValueError),
    ("burn n=1234567890123456", ValueError),                  # 16자리 정수
    ("ping=1", ValueError),
    ("fake_host name=Alice mode=silent", ("fake_host", {"name": "Alice", "mode": "silent"})),
    ("fake_player room=abcdef name=Bob mode=close03", ("fake_player", {"room": "abcdef", "name": "Bob",
                                                                      "mode": "close03"})),
    ("fake_clear", ("fake_clear", {})),
    ("fake_host name=Alice", ValueError),                      # 모드는 필수
    ("fake_player name=Bob mode=silent", ValueError),          # 방은 필수
    ("fake_clear name=x", ValueError),
]


@pytest.mark.parametrize("line,expect", PARSE_CASES, ids=[repr(c[0]) for c in PARSE_CASES])
def test_parse_command(line, expect):
    if expect is ValueError:
        with pytest.raises(ValueError):
            H.parse_command(line)
    else:
        assert H.parse_command(line) == expect


def test_every_command_has_a_handler_branch():
    source = HARNESS.read_text(encoding="utf-8")
    for verb in H.COMMANDS:
        assert f'"{verb}"' in source.split("async def handle_admin", 1)[1].split("def reset_rate", 1)[0], verb


# ---------------------------------------------------------------- RateClock

class FakeTime:
    def __init__(self) -> None:
        self.t = 100.0

    def __call__(self) -> float:
        return self.t


def test_rate_clock_freeze_thaw_advance():
    base = FakeTime()
    rc = H.RateClock(base)
    assert rc() == 100.0
    rc.freeze()
    base.t = 130.0
    assert rc() == 100.0 and rc.frozen          # 멈춰 있다
    rc.advance(6)
    assert rc() == 106.0                        # 멈춘 채로도 앞으로 민다
    rc.thaw()
    assert rc() == 136.0 and not rc.frozen      # 실제 시계 + 민 만큼. 멈춘 동안이 한꺼번에 보충된다
    rc.advance(60)
    assert rc() == 196.0


def test_rate_clock_never_goes_backwards_on_thaw():
    base = FakeTime()
    rc = H.RateClock(base)
    rc.freeze()
    rc.advance(50)          # 멈춘 값 150
    base.t = 120.0          # 실제 시계는 그보다 뒤
    rc.thaw()
    assert rc() >= 150.0


@pytest.mark.parametrize("seconds", [-1, 86_401])
def test_rate_clock_rejects_out_of_range_advance(seconds):
    with pytest.raises(ValueError):
        H.RateClock(FakeTime()).advance(seconds)


def test_frozen_rate_clock_keeps_the_bucket_empty():
    """RateTable 에 끼웠을 때 멈춘 시계는 보충하지 않는다. 풀면 보충한다 (control_plane.md 6.4)."""
    from controlplane.constants import RATE_LIMIT_BUCKET
    from controlplane.server import RateTable

    base = FakeTime()
    rc = H.RateClock(base)
    table = RateTable(clock=rc)
    rc.freeze()
    for _ in range(RATE_LIMIT_BUCKET):
        table.spend("127.0.0.1")
    base.t += 600
    assert table.exhausted("127.0.0.1")
    rc.thaw()
    assert not table.exhausted("127.0.0.1")


# ---------------------------------------------------------------- dispatch 와 쓰기 주입점

class FakeService:
    def __init__(self) -> None:
        self.calls = []

    def dispatch(self, req):
        self.calls.append(req.op)
        return {"room_id": "SECRET", "peer_id": 7, "peer_token": "t" * 32, "virtual_ip": "10.100.0.2",
                "expires_in_s": 120}


def _harness(lines):
    inj = H.Injections()
    svc = FakeService()
    h = H.Harness(None, None, svc, None, inj, H.RateClock())
    return h, inj, svc


@pytest.fixture
def captured(monkeypatch):
    lines = []
    monkeypatch.setattr(H, "_write_line", lines.append)
    return lines


def test_error_injection_answers_without_calling_the_service(captured):
    from controlplane.errors import OpError
    from controlplane.server import Request

    h, inj, svc = _harness(captured)
    inj.add("error", "join_room", 1, code="room_full", when="before")
    with pytest.raises(OpError) as exc:
        h.dispatch(Request("join_room", {}))
    assert exc.value.code == "room_full" and exc.value.status == 409
    assert svc.calls == []
    h.dispatch(Request("join_room", {}))       # 한 번으로 끝났다
    assert svc.calls == ["join_room"]


def test_error_after_runs_the_service_then_fails_the_answer(captured):
    from controlplane.errors import OpError
    from controlplane.server import Request

    h, inj, svc = _harness(captured)
    inj.add("error", "create_room", 1, code="internal", when="after")
    with pytest.raises(OpError) as exc:
        h.dispatch(Request("create_room", {}))
    assert exc.value.code == "internal" and svc.calls == ["create_room"]
    h.dispatch(Request("create_room", {}))     # 한 번으로 끝났다


def test_error_after_is_not_spent_by_a_failing_dispatch(captured):
    """after 는 성공한 dispatch 에만 걸린다. 앞 시도가 다른 이유로 실패하면 그 규칙은 남는다."""
    from controlplane.errors import OpError
    from controlplane.server import Request

    h, inj, svc = _harness(captured)
    inj.add("error", "create_room", 1, code="internal", when="before")
    inj.add("error", "create_room", 1, code="unavailable", when="after")
    with pytest.raises(OpError) as exc:
        h.dispatch(Request("create_room", {}))
    assert exc.value.code == "internal"
    with pytest.raises(OpError) as exc:
        h.dispatch(Request("create_room", {}))
    assert exc.value.code == "unavailable" and svc.calls == ["create_room"]


@pytest.mark.parametrize("when", ["before", "after"])
def test_delay_injection_holds_the_answer(captured, when):
    from controlplane.server import Request

    h, inj, svc = _harness(captured)
    inj.add("delay", "create_room", 1, ms=300, when=when)
    t = time.monotonic()
    h.dispatch(Request("create_room", {}))
    assert time.monotonic() - t >= 0.29
    t = time.monotonic()
    h.dispatch(Request("create_room", {}))
    assert time.monotonic() - t < 0.2


def test_delay_after_also_delays_an_error(captured):
    from controlplane.errors import OpError
    from controlplane.server import Request

    h, inj, svc = _harness(captured)
    inj.add("delay", "*", 1, ms=300, when="after")
    inj.add("error", "*", 1, code="internal", when="before")
    t = time.monotonic()
    with pytest.raises(OpError):
        h.dispatch(Request("get_peers", {}))
    assert time.monotonic() - t >= 0.29


def test_issued_line_carries_no_room_id_or_token(captured):
    from controlplane.server import Request

    h, inj, svc = _harness(captured)
    h.dispatch(Request("join_room", {}))
    assert captured == ["HARNESS issued op=join_room peer_id=7 virtual_ip=10.100.0.2"]
    assert "SECRET" not in "".join(captured) and "t" * 32 not in "".join(captured)


def test_after_commit_fires_only_after_a_matching_write(captured):
    from controlplane.errors import OpError

    h, inj, svc = _harness(captured)
    inj.add("after_commit", "join_room", 1)
    h.on_write("before", "join_room", "VIP#10.100.0.2")      # 쓰기 전에는 던지지 않는다
    h.on_write("after", "create_room", "ROOM")              # 다른 쓰기
    with pytest.raises(OpError) as exc:
        h.on_write("after", "join_room", "VIP#10.100.0.2")
    assert exc.value.code == "internal"
    h.on_write("after", "join_room", "VIP#10.100.0.3")       # 한 번으로 끝났다


# ---------------------------------------------------------------- STUN 응답과 로그 줄

def test_stun_response_maps_the_source():
    req = b"\x00\x01\x00\x00" + H.MAGIC + bytes(range(12))
    out = H.stun_response(req, ("127.0.0.1", 50000))
    assert out[0:2] == b"\x01\x01" and out[2:4] == b"\x00\x0c" and out[8:20] == bytes(range(12))
    port = int.from_bytes(out[26:28], "big") ^ 0x2112
    addr = ".".join(str(a ^ b) for a, b in zip(out[28:32], H.MAGIC))
    assert (addr, port) == ("127.0.0.1", 50000)


def test_stun_response_reports_the_mapped_ip_with_the_source_port():
    req = b"\x00\x01\x00\x00" + H.MAGIC + bytes(12)
    out = H.stun_response(req, ("127.0.0.1", 50000), "192.0.2.1")
    port = int.from_bytes(out[26:28], "big") ^ 0x2112
    addr = ".".join(str(a ^ b) for a, b in zip(out[28:32], H.MAGIC))
    assert (addr, port) == ("192.0.2.1", 50000)


@pytest.mark.parametrize("ip,ok", [
    ("192.0.2.1", True), ("198.51.100.254", True), ("203.0.113.7", True), ("127.0.0.1", True),
    ("192.0.2.0", False), ("192.0.2.255", False), ("192.0.2.01", False), ("192.0.3.1", False),
    ("8.8.8.8", False), ("127.0.0.2", False), ("0.0.0.0", False), ("192.0.2.1 ", False), ("", False),
])
def test_check_mapped_ip_is_an_allow_list(ip, ok):
    if ok:
        assert H.check_mapped_ip(ip) == ip
    else:
        with pytest.raises(ValueError):
            H.check_mapped_ip(ip)


def test_the_default_mapped_ip_passes_server_candidate_sanitation():
    """루프백이 아니어야 register_candidate 가 받는다 (control_plane.md 4.4). 위생 함수로 직접 본다."""
    from controlplane.candidates import sanitize_candidates
    from controlplane.errors import OpError

    stored, rejected = sanitize_candidates([{"ip": H.DEFAULT_MAPPED_IP, "port": 50000, "kind": "reflexive"}])
    assert len(stored) == 1 and rejected == 0
    with pytest.raises(OpError):
        sanitize_candidates([{"ip": "127.0.0.1", "port": 50000, "kind": "reflexive"}])


@pytest.mark.parametrize("req", [
    b"\x00\x01\x00\x00" + H.MAGIC + bytes(11),                 # 19 바이트
    b"\x01\x01\x00\x00" + H.MAGIC + bytes(12),                 # 응답이다
    b"\x00\x01\x00\x00" + b"\x00\x00\x00\x00" + bytes(12),     # 매직 쿠키가 아니다
])
def test_stun_response_ignores_non_requests(req):
    assert H.stun_response(req, ("127.0.0.1", 1)) is None


def test_hline_keeps_values_single_token_ascii():
    assert H.hline("x", a="b c", d="", e="\u00e9") == "HARNESS x a=b_c d=- e=_"


@pytest.mark.parametrize("url,ok", [
    ("http://127.0.0.1:8001", True), ("http://localhost:8001/", True), ("http://[::1]:8001", True),
    ("http://10.0.0.1:8001", False), ("https://127.0.0.1:8001", False), ("http://127.0.0.1", False),
    ("http://127.0.0.1:0", False), ("http://127.0.0.1:8001/x", False), ("http://u@127.0.0.1:8001", False),
    ("http://127.0.0.1:8001?q", False), ("http://127.0.0.1:8001\t", False), ("http://dynamodb.us-west-2.amazonaws.com:80", False),
])
def test_loopback_endpoint(url, ok):
    if ok:
        H.loopback_endpoint(url)
    else:
        with pytest.raises(ValueError):
            H.loopback_endpoint(url)


# ---------------------------------------------------------------- 프로세스 전체

def _free_closed_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_unreachable_ddb_fails_loudly_with_the_docker_command():
    """닿지 않으면 건너뛰지 않는다. 종료 코드 3, 띄우는 명령을 낸다."""
    port = _free_closed_port()
    proc = subprocess.run([PY, str(HARNESS), "--ddb", f"http://127.0.0.1:{port}"], capture_output=True,
                          timeout=120, text=True, encoding="ascii", errors="replace")
    assert proc.returncode == H.EXIT_NO_DDB, proc.stderr
    assert "HARNESS error reason=ddb_unreachable" in proc.stderr
    assert H.DOCKER_CMD in proc.stderr


def test_a_non_loopback_ddb_is_refused_before_any_call():
    proc = subprocess.run([PY, str(HARNESS), "--ddb", "http://192.0.2.1:8001"], capture_output=True, timeout=120,
                          text=True, encoding="ascii", errors="replace")
    assert proc.returncode == H.EXIT_USAGE and "not a loopback host" in proc.stderr


class Running:
    """띄운 하네스 하나. 표준 오류를 파일로 받는다."""

    def __init__(self, tmp_path, endpoint, *extra, ready_s=60):
        """프로세스 생성부터 준비 줄 파싱까지 전부 한 가드 안이다. 어디서 실패해도 close 로 정리한 뒤 다시 올린다.
        픽스처는 생성자가 돌아온 뒤에야 정리를 건다."""
        self.err_path = tmp_path / "harness.err"
        self.err = open(self.err_path, "wb")
        self.admin_port = None
        self.proc = None
        try:
            # --exit-on-stdin-eof: 표준 입력을 닫으면 하네스가 스스로 테이블을 지우고 끝난다. close 의 둘째 수단이다.
            self.proc = subprocess.Popen([PY, str(HARNESS), "--ddb", endpoint, "--exit-on-stdin-eof", *extra],
                                         stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=self.err)
            m = self.wait(r"HARNESS ready cp_port=(\d+) admin_port=(\d+) stun_ports=(\S+) table=(\S+)", ready_s)
            self._parse_ready(m)
        except BaseException:
            self.close()
            raise

    def _parse_ready(self, m):
        self.admin_port = int(m.group(2))
        self.cp_port = int(m.group(1))
        # --stun 0 이면 "-" 다. 빈 목록으로 읽는다.
        self.stun_ports = [] if m.group(3) == "-" else [int(p) for p in m.group(3).split(",")]
        self.table = m.group(4)

    def text(self) -> str:
        return self.err_path.read_bytes().decode("ascii", "replace")

    def wait(self, pattern, timeout=10):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            m = re.search(pattern, self.text())
            if m:
                return m
            if self.proc.poll() is not None:
                break
            time.sleep(0.05)
        raise AssertionError(f"no {pattern!r} in harness log:\n{self.text()}")

    def admin(self, line):
        with socket.create_connection(("127.0.0.1", self.admin_port), timeout=30) as s:
            s.sendall(line.encode("ascii") + b"\n")
            return json.loads(s.makefile("rb").readline())

    def post(self, op, body, timeout=10):
        data = json.dumps(body).encode("ascii")
        with tls_connect(self.cp_port, timeout) as s:
            s.sendall(f"POST /v1/{op} HTTP/1.1\r\nHost: t\r\nContent-Type: application/json\r\n"
                      f"Content-Length: {len(data)}\r\nConnection: close\r\n\r\n".encode("ascii") + data)
            raw = b""
            while chunk := s.recv(4096):
                raw += chunk
        head, _, body = raw.partition(b"\r\n\r\n")
        return int(head.split(b" ")[1]), json.loads(body)

    def close(self):
        """quit, 그다음 표준 입력 닫기로 끝내 테이블을 지우게 한다. 죽이는 것은 둘 다 안 될 때뿐이다(죽이면
        테이블이 남는다). 프로세스를 만들지 못했으면 로그 파일만 닫는다."""
        try:
            if self.proc is None:
                return
            if self.proc.poll() is None and self.admin_port is not None:
                try:
                    self.admin("quit")
                    self.proc.wait(30)
                except (OSError, subprocess.TimeoutExpired, ValueError):
                    pass
            if self.proc.poll() is None:
                try:
                    self.proc.stdin.close()
                    self.proc.wait(30)
                except (OSError, subprocess.TimeoutExpired):
                    self.proc.kill()
            self.proc.wait(30)
            if self.proc.stdin is not None and not self.proc.stdin.closed:
                self.proc.stdin.close()
        finally:
            self.err.close()


def _tables(endpoint):
    import boto3.session
    from botocore.config import Config

    client = boto3.session.Session().client("dynamodb", region_name=H.FAKE_REGION, endpoint_url=endpoint,
                                            config=Config(proxies={}))
    return client.list_tables()["TableNames"]


@pytest.fixture
def running(request, tmp_path):
    endpoint = request.config.store_endpoint
    h = Running(tmp_path, endpoint)
    yield h
    h.close()
    assert h.table not in _tables(endpoint), "the harness left its table behind"


@pytest.mark.store
def test_injections_reach_the_real_server(running):
    h = running
    # 커밋 뒤 실패: 클라이언트는 internal 을 받지만 방은 생겼다. 같은 nonce 의 재시도가 같은 방을 돌려준다.
    nonce = secrets.token_hex(16)
    assert h.admin("after_commit label=create_room count=1")["ok"]
    status, body = h.post("create_room", {"client_nonce": nonce, "name": "Host"})
    assert (status, body["error"]) == (500, "internal")
    assert h.admin("count")["items"]["ROOM"] == 1
    status, body = h.post("create_room", {"client_nonce": nonce, "name": "Host"})
    assert status == 200 and h.admin("count")["items"]["ROOM"] == 1
    # 커밋 뒤 실패 다음에 재생 뒤 실패. store 주입점은 재생에 걸리지 않으므로 둘째는 dispatch 뒤 오류로 만든다.
    nonce2 = secrets.token_hex(16)
    assert h.admin("after_commit label=create_room count=1")["ok"]
    assert h.admin("error op=create_room count=1 code=internal when=after")["ok"]
    statuses = [h.post("create_room", {"client_nonce": nonce2, "name": "Host2"})[0] for _ in range(3)]
    assert statuses == [500, 500, 200] and h.admin("count")["items"]["ROOM"] == 2
    room = h.admin(f"room id={body['room_id']}")
    assert room["room"]["host_peer_id"] == body["peer_id"] and room["vips"] == [
        {"virtual_ip": "10.100.0.1", "peer_id": body["peer_id"]}]

    # 오류 주입은 그 연산의 다음 요청 하나에만 걸린다.
    assert h.admin("error op=join_room count=1 code=unauthorized when=before")["ok"]
    status, other = h.post("create_room", {"client_nonce": secrets.token_hex(16), "name": "Other"})
    assert status == 200
    status, err = h.post("join_room", {"room_id": body["room_id"], "client_nonce": secrets.token_hex(16),
                                       "name": "Joiner"})
    assert (status, err["error"]) == (403, "unauthorized")
    status, joined = h.post("join_room", {"room_id": body["room_id"], "client_nonce": secrets.token_hex(16),
                                          "name": "Joiner"})
    assert status == 200 and joined["virtual_ip"] in PARTICIPANT_POOL   # 빈 주소 가운데 무작위 (2.5)
    # 관리 명령 room 의 peers 는 등록한 그대로의 name 을 싣는다. lobby-check 의 장면 name 이 읽는다.
    names = {p["peer_id"]: p["name"] for p in h.admin(f"room id={body['room_id']}")["peers"]}
    assert names == {body["peer_id"]: "Host", joined["peer_id"]: "Joiner"}

    # 지연 주입.
    assert h.admin("delay op=get_peers count=1 ms=700 when=after")["ok"]
    t = time.monotonic()
    status, _ = h.post("get_peers", {"room_id": body["room_id"], "peer_id": joined["peer_id"],
                                     "peer_token": joined["peer_token"]})
    assert status == 200 and time.monotonic() - t >= 0.69

    # 서버 시계 주입으로 room_expired. 경계는 서버가 판정한다 (control_plane.md 5.1).
    assert h.admin("clock offset_ms=121000")["ok"]
    status, err = h.post("host_report", {"room_id": body["room_id"], "peer_id": body["peer_id"],
                                         "peer_token": body["peer_token"]})
    assert (status, err["error"]) == (410, "room_expired")
    assert h.admin("clock offset_ms=0")["ok"]

    # 속도 제한 보충 시계를 멈추고 10번 태우면 다음 요청이 rate_limited 다. 저장소 앞에서 끝난다.
    assert h.admin("rate_reset")["ok"] and h.admin("rate_freeze")["ok"]
    assert h.admin("burn n=10")["statuses"] == [404] * 10
    status, err = h.post("get_peers", {"room_id": body["room_id"], "peer_id": joined["peer_id"],
                                       "peer_token": joined["peer_token"]})
    assert (status, err["error"]) == (429, "rate_limited")
    assert h.admin("rate_advance s=60")["ok"]
    status, _ = h.post("get_peers", {"room_id": body["room_id"], "peer_id": joined["peer_id"],
                                     "peer_token": joined["peer_token"]})
    assert status == 200

    # 붙들기: 응답이 오지 않는다. drop: 답 없이 닫는다.
    assert h.admin("hold count=1")["ok"]
    with tls_connect(h.cp_port, 5) as s:
        s.settimeout(1)
        s.sendall(b"POST /v1/get_peers HTTP/1.1\r\nContent-Length: 2\r\n\r\n{}")
        with pytest.raises(TimeoutError):
            s.recv(1)
    h.wait(r"HARNESS held op=get_peers")
    assert h.admin("drop count=1")["ok"]
    with tls_connect(h.cp_port, 5) as s:
        s.sendall(b"POST /v1/get_peers HTTP/1.1\r\nContent-Length: 2\r\n\r\n{}")
        try:
            assert s.recv(1) == b""
        except (ConnectionResetError, ssl.SSLError):  # drop 은 TLS 종료 없이 끊는다
            pass
    h.wait(r"HARNESS dropped op=get_peers")

    assert h.admin("pending") == {"ok": True, "rules": [], "fired": {
        "after_commit": 2, "error": 2, "delay": 1, "hold": 1, "drop": 1}, "offset_ms": 0, "rate_frozen": True}

    # 하네스 로그에도 방 코드와 토큰이 없다.
    text = h.text()
    for secret in (body["room_id"], body["peer_token"], joined["peer_token"], nonce):
        assert secret not in text


@pytest.mark.store
@pytest.mark.parametrize("how", ["quit", "stdin_eof"])
def test_the_table_is_deleted_on_exit(request, tmp_path, how):
    endpoint = request.config.store_endpoint
    h = Running(tmp_path, endpoint)
    try:
        assert h.table in _tables(endpoint)
        if how == "quit":
            assert h.admin("quit")["ok"]
        else:
            h.proc.stdin.close()
        assert h.proc.wait(30) == 0
        h.wait(rf"HARNESS table\.deleted table={h.table}")
        assert h.table not in _tables(endpoint)
    finally:
        h.close()


@pytest.mark.store
def test_ctrl_break_cleans_up(request, tmp_path):
    """Windows 의 Ctrl+Break(SIGBREAK). 새 프로세스 그룹으로 띄워 그 그룹에만 보낸다."""
    if os.name != "nt":
        pytest.skip("Windows only")
    endpoint = request.config.store_endpoint
    err_path = tmp_path / "harness.err"
    with open(err_path, "wb") as err:
        proc = subprocess.Popen([PY, str(HARNESS), "--ddb", endpoint], stdout=subprocess.DEVNULL, stderr=err,
                                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
        try:
            deadline = time.monotonic() + 60
            while "HARNESS ready" not in err_path.read_text("ascii", "replace"):
                assert time.monotonic() < deadline and proc.poll() is None
                time.sleep(0.05)
            table = re.search(r"table=(\S+)", err_path.read_text("ascii", "replace")).group(1)
            proc.send_signal(__import__("signal").CTRL_BREAK_EVENT)
            proc.wait(30)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(30)
    assert f"HARNESS table.deleted table={table}" in err_path.read_text("ascii", "replace")
    assert table not in _tables(endpoint)


# ---------------------------------------------------------------- 리뷰 c1: 정리 경로

class FakeAdmin:
    def __init__(self, ttl_fails=False, delete_fails=False):
        self.calls = []
        self.ttl_fails = ttl_fails
        self.delete_fails = delete_fails

    def create_table(self, **kw):
        self.calls.append(("create", kw["TableName"]))

    def update_time_to_live(self, **kw):
        self.calls.append(("ttl", kw["TableName"]))
        if self.ttl_fails:
            raise RuntimeError("ttl")

    def delete_table(self, **kw):
        self.calls.append(("delete", kw["TableName"]))
        if self.delete_fails:
            raise RuntimeError("delete")


def test_a_ttl_failure_after_create_deletes_the_table(captured):
    admin = FakeAdmin(ttl_fails=True)
    with pytest.raises(RuntimeError):
        H.create_table(admin, "t1")
    assert admin.calls == [("create", "t1"), ("ttl", "t1"), ("delete", "t1")]


def test_a_ttl_failure_reports_a_failed_rollback_and_keeps_the_first_error(captured):
    admin = FakeAdmin(ttl_fails=True, delete_fails=True)
    with pytest.raises(RuntimeError, match="ttl"):
        H.create_table(admin, "t1")
    assert any("reason=table_delete_failed" in line for line in captured)


def test_table_cleanup_deletes_once_and_reports_failure(captured):
    admin = FakeAdmin()
    cleanup = H.TableCleanup(admin, "t1")
    assert cleanup() is True and cleanup() is True
    assert admin.calls == [("delete", "t1")]
    bad = H.TableCleanup(FakeAdmin(delete_fails=True), "t2")
    assert bad() is False and bad() is False


def test_the_temporary_directory_is_removed_when_ddb_is_unreachable(tmp_path):
    tmp = tmp_path / "tmp"
    tmp.mkdir()
    env = dict(os.environ, TMP=str(tmp), TEMP=str(tmp), TMPDIR=str(tmp))
    proc = subprocess.run([PY, str(HARNESS), "--ddb", f"http://127.0.0.1:{_free_closed_port()}"], env=env,
                          capture_output=True, timeout=120, text=True, encoding="ascii", errors="replace")
    assert proc.returncode == H.EXIT_NO_DDB, proc.stderr
    assert list(tmp.iterdir()) == []


def test_running_cleans_up_when_the_harness_never_gets_ready(tmp_path, monkeypatch):
    started = []
    real = subprocess.Popen

    def recording(*a, **kw):
        p = real(*a, **kw)
        started.append(p)
        return p

    monkeypatch.setattr(subprocess, "Popen", recording)
    with pytest.raises(AssertionError):
        Running(tmp_path, f"http://127.0.0.1:{_free_closed_port()}", ready_s=0.5)
    assert len(started) == 1
    assert started[0].poll() is not None          # 프로세스가 끝났다
    assert started[0].stdin.closed                # 파이프를 닫았다


@pytest.mark.store
@pytest.mark.parametrize("how", ["quit", "ctrl_break"])
def test_stopping_during_a_maximum_delay_still_deletes_the_table(request, tmp_path, how):
    """리뷰 c1. 60초 지연으로 자는 dispatch 스레드가 있어도 멈춤이 곧 끝나고 테이블이 사라진다."""
    import threading

    if how == "ctrl_break" and os.name != "nt":
        pytest.skip("Windows only")
    endpoint = request.config.store_endpoint
    real = subprocess.Popen

    def new_group(*a, **kw):
        kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        return real(*a, **kw)

    if how == "ctrl_break":
        request.getfixturevalue("monkeypatch").setattr(subprocess, "Popen", new_group)
    h = Running(tmp_path, endpoint)
    try:
        assert h.admin(f"delay op=create_room count=1 ms={H.MAX_DELAY_MS} when=before")["ok"]

        def call():
            try:
                h.post("create_room", {"client_nonce": secrets.token_hex(16), "name": "Host"}, timeout=90)
            except (OSError, IndexError, ValueError):
                pass  # 하네스가 멈추며 답 없이 닫는다

        threading.Thread(target=call, daemon=True).start()
        h.wait(r"HARNESS inject kind=delay op=create_room ms=60000 when=before")
        t = time.monotonic()
        if how == "quit":
            assert h.admin("quit")["ok"]
        else:
            h.proc.send_signal(__import__("signal").CTRL_BREAK_EVENT)
        h.proc.wait(20)
        assert time.monotonic() - t < 15
        h.wait(rf"HARNESS table\.deleted table={h.table}")
        assert h.table not in _tables(endpoint)
    finally:
        h.close()


# ---------------------------------------------------------------- 리뷰 c2: 생성자 실패 정리

def test_running_closes_the_log_when_the_process_cannot_start(tmp_path, monkeypatch):
    """파일이 닫혔는지는 그 파일 객체로 직접 본다. 객체가 수거되면 닫히므로 지우기 시도로는 가를 수 없다."""
    import builtins

    opened = []

    def recording_open(*a, **kw):
        f = builtins.open(*a, **kw)
        opened.append(f)
        return f

    def refuse(*a, **kw):
        raise OSError("no process")

    monkeypatch.setattr(sys.modules[__name__], "open", recording_open, raising=False)
    monkeypatch.setattr(subprocess, "Popen", refuse)
    with pytest.raises(OSError):
        Running(tmp_path, "http://127.0.0.1:1")
    assert len(opened) == 1 and opened[0].closed


class BrokenParse(Running):
    def _parse_ready(self, m):
        super()._parse_ready(m)
        raise ValueError("parse failed after ready")


@pytest.mark.store
def test_running_cleans_up_when_parsing_the_ready_line_fails(request, tmp_path):
    """준비 줄 뒤의 실패. 프로세스가 끝나고 테이블이 사라지고 로그가 닫힌다."""
    endpoint = request.config.store_endpoint
    started = []
    real = subprocess.Popen

    def recording(*a, **kw):
        p = real(*a, **kw)
        started.append(p)
        return p

    mp = request.getfixturevalue("monkeypatch")
    mp.setattr(subprocess, "Popen", recording)
    with pytest.raises(ValueError, match="after ready"):
        BrokenParse(tmp_path, endpoint)
    text = (tmp_path / "harness.err").read_bytes().decode("ascii", "replace")
    table = re.search(r"table=(cp-harness-\w+)", text).group(1)
    assert started[0].poll() is not None
    assert f"HARNESS table.deleted table={table}" in text
    assert table not in _tables(endpoint)
    os.remove(tmp_path / "harness.err")


@pytest.mark.store
def test_running_reads_an_empty_stun_list(request, tmp_path):
    h = Running(tmp_path, request.config.store_endpoint, "--stun", "0")
    try:
        assert h.stun_ports == [] and h.admin("ping")["ok"]
    finally:
        h.close()
    assert h.table not in _tables(request.config.store_endpoint)


def test_table_cleanup_treats_a_missing_table_as_clean(captured):
    from botocore.exceptions import ClientError

    class Missing(FakeAdmin):
        def delete_table(self, **kw):
            raise ClientError({"Error": {"Code": "ResourceNotFoundException", "Message": "x"}}, "DeleteTable")

    assert H.TableCleanup(Missing(), "t3")() is True
    assert any("HARNESS table.absent table=t3" == line for line in captured)


# ---------------------------------------------------------------- 가짜 피어: 바이트 (protocol.md 4.1, 5.1, 5.2, 5.6)

# 가짜 피어(SELF)와 상대(REMOTE)의 고정 키 쌍. 상대가 보내는 것은 REMOTE_SEND 로 봉인하고, 가짜 피어가 보낸 것은
# REMOTE_RECV 로 연다.
SELF_SECRET, REMOTE_SECRET = bytes([1]) * 32, bytes([2]) * 32
SELF_PUBLIC, REMOTE_PUBLIC = H.tunnel_crypto.public_key(SELF_SECRET), H.tunnel_crypto.public_key(REMOTE_SECRET)
REMOTE_SEND, REMOTE_RECV = H.tunnel_crypto.pair_keys(REMOTE_SECRET, REMOTE_PUBLIC, SELF_PUBLIC)


def _pkt(ptype, peer_id, epoch, seq, payload=b"", key=REMOTE_SEND):
    return H.encode_packet(ptype, peer_id, epoch, seq, payload, key)


def test_header_bytes_follow_the_wire_layout():
    data = _pkt(H.HELLO, 0x01020304, 0xA1B2C3D4, 0x0000_0105, bytes(range(16)) + bytes([10, 100, 0, 2]))
    assert data[0:4] == bytes([0x53, 0x41, 0x4E, 0x47])        # magic "SANG"
    assert data[4] == 0x02                                       # version
    assert data[5] == 0x01                                       # type HELLO
    assert data[6:8] == bytes([0x00, 0x24])                      # payload_length 20 + 태그 16, big-endian
    assert data[8:12] == bytes([0x01, 0x02, 0x03, 0x04])         # peer_id big-endian
    assert data[12:16] == bytes([0xA1, 0xB2, 0xC3, 0xD4])        # session_epoch
    assert data[16:20] == bytes([0x00, 0x00, 0x01, 0x05])        # sequence
    assert len(data) == 56
    # 평문은 nonce 와 virtual_ip(big-endian). nonce 는 헤더 [8:20], AAD 는 헤더 전체다.
    assert H.tunnel_crypto.aead_open(REMOTE_SEND, data[8:20], data[:20], data[20:]) == bytes(range(16)) + bytes(
        [10, 100, 0, 2])


def test_close_is_one_reason_byte():
    data = _pkt(H.CLOSE, 7, 9, 1, b"\x03")
    assert data[:20].hex() == "53414e47" "02" "07" "0011" "00000007" "00000009" "00000001"
    assert len(data) == 37 and H.tunnel_crypto.open_packet(REMOTE_SEND, data) == b"\x03"


def _hello(peer_id=0x2A, epoch=0x55, seq=0, nonce=b"N" * 16, vip="10.100.0.1"):
    import ipaddress

    return _pkt(H.HELLO, peer_id, epoch, seq, nonce + ipaddress.IPv4Address(vip).packed)


DECODE_CASES = [
    # (데이터그램, 기대: None 이면 통과, 아니면 걸린 검사)
    (_hello(), None),
    (_hello()[:35], "short"),                                         # 헤더와 태그보다 짧다
    (b"SANH" + _hello()[4:], "magic"),
    (_hello()[:4] + b"\x01" + _hello()[5:], "version"),               # v1 은 받지 않는다
    (_hello()[:5] + b"\x09" + _hello()[6:], "unknown_type"),
    (_hello()[:5] + b"\x00" + _hello()[6:], "unknown_type"),
    (_hello() + b"\x00", "length"),                                   # payload_length 와 실제 길이가 다르다
    (_pkt(H.HELLO, 1, 1, 0, bytes(19)), "type_length"),               # HELLO 평문은 정확히 20
    (_pkt(H.CLOSE, 1, 1, 0, b""), "type_length"),                     # CLOSE 평문은 1
    (_pkt(0x03, 1, 1, 0), None),                                      # KEEPALIVE 평문 0. 36바이트
    (_pkt(0x04, 1, 1, 0, bytes(1436)), None),                         # DATA 상한. 1472바이트
    (_pkt(0x04, 1, 1, 0, bytes(1437)), "type_length"),                # DATA 상한 위
    (_pkt(0x04, 1, 1, 0, bytes(19)), "type_length"),                  # DATA 하한 아래
    (_pkt(0x08, 1, 1, 0, bytes(265)), None),                          # ROSTER 상한
    (_pkt(0x08, 1, 1, 0, bytes(266)), "type_length"),                 # ROSTER 상한 위
]


@pytest.mark.parametrize("data,expect", DECODE_CASES, ids=[str(i) for i in range(len(DECODE_CASES))])
def test_decode_packet(data, expect):
    hdr, why = H.decode_packet(data)
    if expect is None:
        assert hdr is not None and why == ""
    else:
        assert hdr is None and why == expect


def test_decode_reads_big_endian_fields():
    hdr, _ = H.decode_packet(_hello(peer_id=0x01020304, epoch=0xA1B2C3D4, seq=0xFFFFFFFF))
    assert (hdr["type"], hdr["peer_id"], hdr["epoch"], hdr["seq"]) == (H.HELLO, 0x01020304, 0xA1B2C3D4, 0xFFFFFFFF)


# ---------------------------------------------------------------- 가짜 피어: 모드

SELF_ID, SELF_VIP, REMOTE_ID = 0x0BADF00D, "10.100.0.3", 0x2A
SRC = ("10.0.0.49", 50000)


REMOTE_IDS = (REMOTE_ID, REMOTE_ID + 1, 1, 2)   # 시험이 쓰는 상대. 모두 REMOTE 의 키 쌍이다


def _peer(mode, role="player", draws=(0x11111111,), nonce=b"m" * 16):
    seq = iter(draws)
    p = H.FakePeer("Fake", role, mode, SELF_ID, SELF_VIP, 40000, SELF_SECRET, randbits=lambda n: next(seq),
                   token_bytes=lambda n: nonce)
    for remote in REMOTE_IDS:
        p.learn_key(remote, REMOTE_PUBLIC.hex())
    return p


def _open(data):
    """공통 검사를 통과하고 상대의 받는 키로 열려야 한다. 평문을 실은 헤더 사전."""
    hdr, why = H.decode_packet(data)
    assert why == ""
    hdr["payload"] = H.tunnel_crypto.open_packet(REMOTE_RECV, data)
    assert hdr["payload"] is not None
    return hdr


def _decoded(out, via=0):
    """(타입, 헤더, 목적지) 목록. 출발지가 via 여야 한다."""
    rows = []
    for kind, data, dest, source, _ in out:
        assert source == via
        hdr = _open(data)
        assert H.TYPE_NAMES[hdr["type"]] == kind
        rows.append((kind, hdr, dest))
    return rows


# (모드, 첫 HELLO 에 보내는 타입, 둘째 HELLO 에 보내는 타입)
MODE_CASES = [
    ("silent", [], []),
    ("ack_only", ["HELLO_ACK"], ["HELLO_ACK"]),
    ("hello_only", ["HELLO"], []),
    ("close01", ["HELLO", "CLOSE"], []),
    ("close03", ["HELLO", "CLOSE"], []),
]


@pytest.mark.parametrize("mode,first,second", MODE_CASES, ids=[c[0] for c in MODE_CASES])
def test_mode_reactions(captured, mode, first, second):
    p = _peer(mode)
    out1 = _decoded(p.receive(_hello(nonce=b"A" * 16), SRC, 0.0))
    out2 = _decoded(p.receive(_hello(nonce=b"A" * 16, seq=1), SRC, 0.05))
    assert [k for k, _, _ in out1] == first and [k for k, _, _ in out2] == second
    sent = out1 + out2
    for _, hdr, dest in sent:
        assert hdr["peer_id"] == SELF_ID and hdr["epoch"] == 0x11111111 and dest == SRC
    assert [hdr["seq"] for _, hdr, _ in sent] == list(range(len(sent)))     # 0 부터 오른다
    for kind, hdr, _ in sent:
        if kind == "HELLO":
            assert hdr["payload"] == b"m" * 16 + bytes([10, 100, 0, 3])    # 자기 nonce, 자기 가상 IP
        if kind == "HELLO_ACK":
            assert hdr["payload"] == b"A" * 16 + bytes([10, 100, 0, 3])    # 받은 nonce 를 echo
        if kind == "CLOSE":
            assert hdr["payload"] == bytes([{"close01": 1, "close03": 3}[mode]])
    assert any(line.startswith("HARNESS fake.rx name=Fake port=40000 type=HELLO src=10.0.0.49:50000 "
                               f"peer_id={REMOTE_ID} seq=0") for line in captured)


def test_ack_only_answers_each_source(captured):
    p = _peer("ack_only")
    other = ("10.0.0.49", 50001)
    assert _decoded(p.receive(_hello(), SRC, 0))[0][2] == SRC
    assert _decoded(p.receive(_hello(seq=1), other, 0))[0][2] == other


def test_hello_only_resends_every_200ms_with_the_same_nonce_until_close(captured):
    p = _peer("hello_only")
    first = _decoded(p.receive(_hello(), SRC, 10.0))
    assert p.due(10.1) == []
    again = _decoded(p.due(10.2))
    assert [k for k, _, _ in again] == ["HELLO"] and again[0][1]["seq"] == 1
    assert again[0][1]["payload"] == first[0][1]["payload"] and again[0][1]["epoch"] == first[0][1]["epoch"]
    assert p.due(10.3) == [] and len(p.due(10.4)) == 1
    close = _pkt(H.CLOSE, REMOTE_ID, 0x55, 5, b"\x03")
    assert p.receive(close, SRC, 10.5) == []
    assert p.due(11.0) == []
    assert any("type=CLOSE" in line and "reason=3" in line for line in captured)


def test_close_from_another_peer_does_not_stop_the_resend(captured):
    p = _peer("hello_only")
    p.receive(_hello(), SRC, 0)
    p.receive(_pkt(H.CLOSE, REMOTE_ID + 1, 1, 0, b"\x03"), SRC, 0.1)
    assert len(p.due(0.2)) == 1


def test_each_remote_gets_its_own_attempt(captured):
    p = _peer("close03", role="host", draws=(5, 6))
    a = _decoded(p.receive(_hello(peer_id=1), SRC, 0))
    b = _decoded(p.receive(_hello(peer_id=2), ("10.0.0.49", 50001), 0))
    assert {h["epoch"] for _, h, _ in a} == {5} and {h["epoch"] for _, h, _ in b} == {6}
    assert [h["seq"] for _, h, _ in b] == [0, 1]


def test_zero_epoch_is_drawn_again(captured):
    p = _peer("hello_only", draws=(0, 0, 7))
    assert _decoded(p.receive(_hello(), SRC, 0))[0][1]["epoch"] == 7


def test_sequence_does_not_wrap(captured):
    # protocol.md 4.4: 0xFFFFFFFF 를 쓴 뒤로는 보내지 않는다. 순환하면 같은 키 아래 nonce 가 다시 나온다.
    p = _peer("ack_only")
    p.receive(_hello(), SRC, 0)
    p.sessions[REMOTE_ID].seq = 0xFFFFFFFF
    assert _decoded(p.receive(_hello(seq=1), SRC, 0))[0][1]["seq"] == 0xFFFFFFFF
    with pytest.raises(RuntimeError):
        p.receive(_hello(seq=2), SRC, 0)


def _flip(data, i):
    bad = bytearray(data)
    bad[i] ^= 0x01
    return bytes(bad)


@pytest.mark.parametrize("data,reason", [
    (_hello()[:10], "short"),
    (b"SANH" + _hello()[4:], "magic"),
    (_hello(peer_id=0x77), "unknown_peer"),                 # 공개키를 모르는 상대 (8.1 7번)
    (_flip(_hello(), 30), "bad_tag"),                       # 암호문의 비트 하나 (8번)
    (_flip(_hello(), 19), "bad_tag"),                       # 헤더(AAD, nonce)의 sequence 비트 하나
    (_flip(_hello(), 55), "bad_tag"),                       # 태그의 비트 하나
    (_pkt(H.HELLO, REMOTE_ID, 0x55, 0, b"N" * 16 + bytes(4), key=REMOTE_RECV), "bad_tag"),   # 다른 방향의 키
], ids=["short", "magic", "unknown_peer", "ciphertext", "header", "tag", "wrong_key"])
def test_a_bad_datagram_is_logged_and_not_answered(captured, data, reason):
    p = _peer("ack_only")
    assert p.receive(data, SRC, 0) == [] and p.sessions == {}
    assert captured[-1].startswith(f"HARNESS fake.drop name=Fake port=40000 reason={reason} ")
    assert not any(" fake.rx " in line for line in captured)


def test_learn_key_logs_once_and_refuses_bad_keys(captured):
    p = H.FakePeer("Fake", "player", "ack_only", SELF_ID, SELF_VIP, 40000, SELF_SECRET)
    p.learn_key(REMOTE_ID, REMOTE_PUBLIC.hex())
    p.learn_key(REMOTE_ID, REMOTE_PUBLIC.hex())               # 같은 키는 줄을 다시 내지 않는다
    assert [line for line in captured if "fake.key" in line] == \
        [f"HARNESS fake.key name=Fake port=40000 peer_id={REMOTE_ID}"]
    assert p.keys[REMOTE_ID][1:] == (REMOTE_RECV, REMOTE_SEND)  # 상대의 받는 키가 우리의 보내는 키다
    for remote, value, reason in [(5, REMOTE_PUBLIC.hex().upper(), "format"), (6, None, "format"),
                                  (7, "00" * 31, "format"), (8, "00" * 32, "pair"),       # 저차 점
                                  (9, SELF_PUBLIC.hex(), "pair")]:                       # 자기 공개키
        p.learn_key(remote, value)
        assert remote not in p.keys
        assert captured[-1] == f"HARNESS fake.bad_key name=Fake peer_id={remote} reason={reason}"


def test_a_peer_learned_later_is_answered(captured):
    """상대의 공개키를 알기 전의 HELLO 는 버리고, 안 뒤의 HELLO 에는 답한다."""
    p = H.FakePeer("Fake", "host", "ack_only", SELF_ID, SELF_VIP, 40000, SELF_SECRET)
    assert p.receive(_hello(), SRC, 0) == []
    p.learn_key(REMOTE_ID, REMOTE_PUBLIC.hex())
    assert [k for k, _, _ in _decoded(p.receive(_hello(seq=1), SRC, 0))] == ["HELLO_ACK"]


@pytest.mark.parametrize("mode,reason", [("close01", 1), ("close03", 3)])
def test_a_sent_close_carries_its_reason_for_the_tx_line(captured, mode, reason):
    """CLOSE 의 이유 바이트는 봉인되어 있다. fake.tx 줄의 reason 은 보낼 것에 같이 실린 필드에서 온다."""
    out = _peer(mode).receive(_hello(), SRC, 0)
    assert [(k, extra) for k, _, _, _, extra in out] == [("HELLO", {}), ("CLOSE", {"reason": reason})]


@pytest.mark.parametrize("ptype", [0x02, 0x03, 0x05])
def test_other_types_are_logged_and_not_answered(captured, ptype):
    payload = {0x02: bytes(20), 0x03: b"", 0x05: bytes(8)}[ptype]
    p = _peer("ack_only")
    assert p.receive(_pkt(ptype, REMOTE_ID, 1, 0, payload), SRC, 0) == []
    assert "type=" + H.TYPE_NAMES[ptype] in captured[-1]


def test_unknown_mode_is_refused():
    with pytest.raises(ValueError):
        _peer("ack")


@pytest.mark.parametrize("ip,ok", [
    ("10.0.0.49", True), ("192.168.0.10", True), ("172.17.0.1", True),
    ("127.0.0.1", False), ("127.5.0.1", False), ("0.0.0.0", False), ("0.1.2.3", False),
])
def test_check_lan_ip(ip, ok):
    if ok:
        assert H.check_lan_ip(ip) == ip
    else:
        with pytest.raises(ValueError):
            H.check_lan_ip(ip)


# ---------------------------------------------------------------- 가짜 피어: 장면 모드 (tools/phase4-capture C6~C9)

ECHO_OF_OURS = _pkt(H.HELLO_ACK, REMOTE_ID, 0x55, 1, b"m" * 16 + bytes([10, 100, 0, 1]))


def _scene(mode, draws=(0x11111111, 0x22222222)):
    """상대를 CONNECTED 까지 데려간 장면 모드 피어. 장면은 t=10 에 열린다."""
    p = _peer(mode, role="player", draws=draws, nonce=b"m" * 16)
    out = _decoded(p.receive(_hello(nonce=b"A" * 16), SRC, 8.0))
    assert [k for k, _, _ in out] == ["HELLO_ACK", "HELLO"]
    assert out[0][1]["payload"][:16] == b"A" * 16 and out[1][1]["payload"][:16] == b"m" * 16
    assert p.receive(ECHO_OF_OURS, SRC, 8.0) == []
    return p


@pytest.mark.parametrize("mode", H.SCENE_MODES)
def test_scene_modes_answer_every_hello_until_the_scene_opens(captured, mode):
    p = _scene(mode)
    again = _decoded(p.receive(_hello(nonce=b"A" * 16, seq=1), SRC, 9.0))
    assert [k for k, _, _ in again] == ["HELLO_ACK"]           # 우리 HELLO 는 처음 한 번만
    assert p.due(9.99) == []
    p.due(10.0)                                                 # 장면이 열린다
    assert any(line.startswith("HARNESS fake.scene name=Fake port=40000 mode=" + mode) for line in captured)
    assert p.receive(_hello(nonce=b"A" * 16, seq=2), SRC, 10.1) == []   # 연 뒤에는 답하지 않는다


@pytest.mark.parametrize("mode", H.SCENE_MODES)
def test_an_echo_of_another_nonce_does_not_open_the_scene(captured, mode):
    p = _peer(mode, nonce=b"m" * 16)
    p.receive(_hello(nonce=b"A" * 16), SRC, 0.0)
    p.receive(_pkt(H.HELLO_ACK, REMOTE_ID, 0x55, 1, b"x" * 16 + bytes(4)), SRC, 0.0)
    assert p.due(100.0) == []


def test_close_then_keepalive_sends_close_00_then_twelve_keepalives(captured):
    p = _scene("close_then_keepalive")
    close = _decoded(p.due(10.0))
    assert [k for k, _, _ in close] == ["CLOSE"] and close[0][1]["payload"] == b"\x00"
    epoch = close[0][1]["epoch"]
    kas = []
    t = 10.0
    while t < 30.0:
        t += 0.1
        kas += _decoded(p.due(t))
    assert [k for k, _, _ in kas] == ["KEEPALIVE"] * 12
    assert {h["epoch"] for _, h, _ in kas} == {epoch}           # 같은 세션 값
    assert [h["seq"] for _, h, _ in close + kas] == list(range(2, 15))
    assert {d for _, _, d in kas} == {SRC}


def test_renegotiate_sends_one_hello_with_a_new_epoch_nonce_and_sequence(captured):
    p = _scene("renegotiate", draws=(0x11111111, 0x22222222))
    p._token_bytes = lambda n: b"z" * 16
    out = _decoded(p.due(10.0))
    assert [k for k, _, _ in out] == ["HELLO"]
    h = out[0][1]                                               # 같은 쌍 키로 열렸다 (_decoded)
    assert h["epoch"] == 0x22222222 and h["seq"] == 0 and h["payload"][:16] == b"z" * 16
    assert out[0][2] == SRC
    assert p.due(30.0) == []


def test_probe5_sends_two_rounds_of_advancing_keepalives_from_five_sources(captured):
    p = _scene("probe5")
    first = p.due(10.0)
    assert p.due(10.99) == []
    second = p.due(11.0)                                        # 잠정 경로 수명 5초 안의 둘째 바퀴
    for out, seqs in ((first, [2, 3, 4, 5, 6]), (second, [7, 8, 9, 10, 11])):
        assert [via for _, _, _, via, _ in out] == [1, 2, 3, 4, 5]
        rows = [(k, _open(d)) for k, d, _, _, _ in out]
        assert [k for k, _ in rows] == ["KEEPALIVE"] * 5
        assert [h["seq"] for _, h in rows] == seqs              # 고정된 epoch 에서 전진한다
        assert {h["epoch"] for _, h in rows} == {0x11111111}
    assert p.due(30.0) == []


def test_flood_sends_twenty_hellos_a_second_for_ten_seconds_from_one_outside_source(captured):
    p = _scene("flood")
    sent = []
    t = 10.0
    while t <= 25.0:
        sent += p.due(t)
        t = round(t + 0.01, 2)
    assert {via for _, _, _, via, _ in sent} == {1}
    hellos = [_open(d) for _, d, _, _, _ in sent]
    assert len(hellos) == 200
    assert {h["type"] for h in hellos} == {H.HELLO} and {h["epoch"] for h in hellos} == {0x11111111}
    assert {h["payload"] for h in hellos} == {b"m" * 16 + bytes([10, 100, 0, 3])}


def test_an_endpoint_sends_through_a_separate_socket_for_each_outside_source(captured):
    """via 가 다르면 출발지 포트가 다르다. 그 소켓에 온 것은 fake.rx 줄만 낸다."""
    import socket as s
    import time

    receiver = s.socket(s.AF_INET, s.SOCK_DGRAM)
    receiver.bind(("127.0.0.1", 0))
    receiver.settimeout(2)
    main = s.socket(s.AF_INET, s.SOCK_DGRAM)
    main.bind(("0.0.0.0", 0))
    ep = H.FakeEndpoint(_peer("probe5"), main)
    try:
        dest = receiver.getsockname()
        data = _pkt(0x03, 1, 1, 0)
        ports = set()
        for via in (0, 1, 2, 1):
            ep._send("KEEPALIVE", data, dest, via)
            ports.add(receiver.recvfrom(64)[1][1])
        assert len(ports) == 3 and main.getsockname()[1] in ports
        ep.start()
        receiver.sendto(_hello(), ("127.0.0.1", ep.extra[2].getsockname()[1]))
        deadline = time.monotonic() + 2
        while not any(" type=HELLO " in line and "fake.rx" in line for line in captured):
            assert time.monotonic() < deadline
            time.sleep(0.02)
    finally:
        ep.close()
        receiver.close()


# ---------------------------------------------------------------- 가짜 피어: 제어 서버 호출

def test_the_request_passes_the_real_server_parser():
    """build_request 의 바이트를 서버의 read_request 가 그대로 받는다 (control_plane.md 3.3)."""
    import asyncio

    from controlplane.server import read_request

    async def parse():
        reader = asyncio.StreamReader()
        reader.feed_data(H.build_request("join_room", {"room_id": "ABCDEF", "name": "Bob"}))
        reader.feed_eof()
        return await read_request(reader)

    req = asyncio.run(parse())
    assert req.op == "join_room" and req.body == {"room_id": "ABCDEF", "name": "Bob"}


RESPONSE_CASES = [
    # (응답 바이트, 기대: dict 면 그 본문, str 이면 CpCallError 의 code)
    (b"HTTP/1.1 200 OK\r\nContent-Length: 11\r\n\r\n{\"ok\":true}", {"ok": True}),
    (b"HTTP/1.1 404 Not Found\r\n\r\n{\"ok\":false,\"error\":\"room_not_found\",\"message\":\"x\"}", "room_not_found"),
    (b"HTTP/1.1 500 x\r\n\r\n{\"ok\":false}", "transport"),
    (b"HTTP/1.1 200 OK\r\n\r\nnot json", "transport"),
    (b"HTTP/1.1 200 OK\r\n\r\n[1]", "transport"),
    (b"HTTP/1.1 200 OK\r\n\r\n{\"ok\":1}", "transport"),
    (b"", "transport"),
    (b"HTTP/1.0 200 OK\r\n\r\n{\"ok\":true}", "transport"),
]


@pytest.mark.parametrize("raw,expect", RESPONSE_CASES, ids=[str(i) for i in range(len(RESPONSE_CASES))])
def test_parse_response(raw, expect):
    if isinstance(expect, dict):
        assert H.parse_response("op", raw) == expect
    else:
        with pytest.raises(H.CpCallError) as exc:
            H.parse_response("op", raw)
        assert exc.value.code == expect and isinstance(exc.value, ValueError)


def test_a_bad_mode_fails_before_any_call(captured):
    import asyncio

    h, _, svc = _harness(captured)
    with pytest.raises(ValueError, match="mode"):
        asyncio.run(h.handle_admin("fake_host", {"name": "Fake", "mode": "loud"}))
    assert svc.calls == [] and h.fakes == []


@pytest.mark.store
def test_fake_peers_join_through_the_real_server_and_answer_hellos(running):
    h = running
    host = h.admin("fake_host name=FakeHost mode=ack_only")
    assert host["ok"] and host["port"] > 0 and H.check_lan_ip(host["ip"])
    h.wait(rf"HARNESS fake\.started role=host mode=ack_only name=FakeHost peer_id={host['peer_id']} "
           rf"virtual_ip=10\.100\.0\.1 port={host['port']}")
    player = h.admin(f"fake_player room={host['room']} name=FakePlayer mode=silent")
    assert player["ok"] and player["virtual_ip"] in PARTICIPANT_POOL   # 빈 주소 가운데 무작위 (2.5)
    room = h.admin(f"room id={host['room']}")
    assert sorted(p["candidates"] for p in room["peers"]) == [1, 1]
    # 가짜 호스트가 다음 host_report 에서 ready:false 인 플레이어를 보고, 그다음 호출에서 confirm 한다.
    h.wait(rf"HARNESS fake\.report name=FakeHost peer_id={host['peer_id']} result=ok confirmed={player['peer_id']}",
           timeout=2 * H.HOST_REPORT_OPEN_S + 5)
    assert h.admin(f"room id={host['room']}")["pairs"] == 1

    # 가짜 플레이어는 get_peers 로 준비된 호스트의 공개키를 얻는다.
    h.wait(rf"HARNESS fake\.key name=FakePlayer port={player['port']} peer_id={host['peer_id']}")

    # 진짜 UDP. 키 쌍을 가진 참가자 하나가 public_key 와 함께 등록하고 확인을 받는다. 가짜 호스트의 등록 후보로
    # 봉인한 HELLO 를 보내면 그 쌍 키로 봉인한 HELLO_ACK 이 echo 로 온다.
    import ipaddress

    secret, public = H.tunnel_crypto.generate_key_pair()
    status, me = h.post("join_room", {"room_id": host["room"], "client_nonce": secrets.token_hex(16), "name": "Manual"})
    assert status == 200
    creds = {"room_id": host["room"], "peer_id": me["peer_id"], "peer_token": me["peer_token"]}
    status, _ = h.post("register_candidate", {**creds, "candidates": [{"ip": host["ip"], "port": 9, "kind": "local"}],
                                              "public_key": public.hex()})
    assert status == 200
    h.wait(rf"HARNESS fake\.key name=FakeHost port={host['port']} peer_id={me['peer_id']}",
           timeout=2 * H.HOST_REPORT_OPEN_S + 5)
    status, peers = h.post("get_peers", creds)
    assert status == 200 and peers["peers"][0]["ready"] is True
    send, recv = H.tunnel_crypto.pair_keys(secret, public, bytes.fromhex(peers["peers"][0]["public_key"]))
    hello = H.encode_packet(H.HELLO, me["peer_id"], 0x55, 0, b"Q" * 16 + ipaddress.IPv4Address(me["virtual_ip"]).packed,
                            send)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("0.0.0.0", 0))
        s.settimeout(5)
        s.sendto(hello, (host["ip"], host["port"]))
        data, src = s.recvfrom(2048)
    hdr, why = H.decode_packet(data)
    assert why == "" and hdr["type"] == H.HELLO_ACK and hdr["peer_id"] == host["peer_id"]
    assert H.tunnel_crypto.open_packet(recv, data) == b"Q" * 16 + bytes([10, 100, 0, 1]) and src[1] == host["port"]
    h.wait(r"HARNESS fake\.tx name=FakeHost port=\d+ type=HELLO_ACK ")

    assert h.admin("fake_clear") == {"ok": True, "stopped": 2}
    h.wait(rf"HARNESS fake\.stopped name=FakePlayer role=player peer_id={player['peer_id']}")
    assert h.admin("fake_clear") == {"ok": True, "stopped": 0}
    # clear 도 가짜 피어를 멈춘다.
    h.admin("fake_player room=" + host["room"] + " name=Third mode=silent")
    assert h.admin("clear")["ok"]
    h.wait(r"HARNESS fake\.stopped name=Third ")
    assert h.admin("fake_clear") == {"ok": True, "stopped": 0}

    # 이름 형식이 틀리면 서버가 bad_request 로 답하고 관리 응답이 그 코드를 싣는다.
    bad = h.admin("fake_player room=" + host["room"] + " name=a.b mode=silent")
    assert bad["ok"] is False and "bad_request" in bad["error"]
    # 방 코드는 하네스 로그 줄에 없다.
    assert host["room"] not in h.text()
