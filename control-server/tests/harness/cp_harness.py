"""제어 서버 시험 하네스. 시험 전용이고 배포하지 않는다 (tools/cp-deploy 는 controlplane/ 만 묶는다).

진짜 서버를 띄운다. controlplane.server.Server + ops.Service + store.Store 가 DynamoDB local 의 새 테이블
위에서 127.0.0.1 에만 묶여 돈다. 서버 코드는 고치지 않는다. 주입은 이미 있는 자리만 쓴다.

| 주입 | 자리 |
|------|------|
| 응답 지연, 오류 응답(저장소 앞 또는 성공한 dispatch 뒤) | Server 에 넘기는 dispatch 를 감싼다 (control_plane.md 7.2 ops.dispatch 의 계약) |
| 커밋 뒤 실패 | Store(on_write=...) 의 "after" 주입점에서 OpError("internal") 을 던진다 (store.py 머리) |
| 서버 벽시계 | Service(now_ms=...) |
| 속도 제한 보충 시계 | RateTable(clock=...) 를 만들어 Server.rate 에 끼운다 |
| 연결을 붙들거나 답 없이 닫기 | Server 인스턴스의 on_connection 을 감싼다 (serve 가 self.on_connection 을 쓴다) |

주입은 따로 연 루프백 관리 포트의 줄 프로토콜로 건다. 한 줄 명령, 한 줄 JSON 응답이다. 명령 표는
COMMANDS 다. STUN 응답기도 같은 프로세스가 연다 (protocol.md 13장 STUN 사용 범위의 Binding 만). 응답기가 적는
매핑 주소가 루프백이 아닌 이유는 DEFAULT_MAPPED_IP 위에 있다.

가짜 피어. 관리 명령 fake_host, fake_player 가 터널 프로토콜을 조금 말하는 피어를 같은 프로세스에 띄운다. 같은
기기의 진짜 클라이언트와 짝을 지어 상대 쪽 실패를 만든다 (roadmap.md Phase 4 검증의 실패 코드 강제 발생, 기록과
실패 코드). 하네스 자신의 제어 서버에 진짜 HTTP 로 참가하고 후보를 등록한다. 서버 코드를 거치지 않는 지름길이 없다.

| 모드 | 받은 HELLO 에 하는 일 | 상대(진짜 클라이언트)의 끝 |
|------|------------------------|----------------------------|
| silent | 아무것도 보내지 않는다 | HOLE_PUNCH_TIMEOUT |
| ack_only | 매번 그 nonce 를 echo 한 HELLO_ACK 을 그 출발지로. HELLO 는 보내지 않는다 | got_ack 만. PEER_HANDSHAKE_FAILED |
| hello_only | 상대의 첫 HELLO 의 출발지로 HELLO 를 200ms 마다. HELLO_ACK 은 보내지 않는다. 상대의 CLOSE 에 멈춘다 | sent_ack 만. PEER_HANDSHAKE_FAILED |
| close01, close03 | 상대의 첫 HELLO 의 출발지로 HELLO 한 번(상대가 epoch 를 고정한다), 곧이어 CLOSE 0x01 또는 0x03. HELLO_ACK 은 보내지 않는다 | 수립 중 상대의 CLOSE 로 CLOSED. 기록 줄 ABORTED 또는 PEER_FAILED |

장면 모드 넷은 먼저 상대를 CONNECTED 까지 데려간다. 받은 HELLO 마다 HELLO_ACK 을 그 출발지로 답하고 처음 한 번
우리 HELLO 를 보낸다. 상대가 우리 nonce 를 echo 하면 SCENE_DELAY_S 뒤에 장면을 연다. 연 뒤에는 상대에게 답하지
않는다. 장면은 tools/phase4-capture 의 C6~C9 가 캡처로 볼 상황이다.

| 모드 | 장면 | 절 |
|------|------|----|
| close_then_keepalive | CLOSE 0x00, 그 뒤 같은 세션 값으로 KEEPALIVE 를 1초마다 12개 | C6 |
| renegotiate | 같은 주소에서 새 epoch, 새 nonce, sequence 0 의 HELLO 하나 | C7 |
| probe5 | 후보 밖 출발지 다섯 곳에서 고정된 epoch 로 sequence 를 전진시키는 KEEPALIVE 하나씩. 1초 뒤 한 바퀴 더 | C8 |
| flood | 후보 밖 출발지 하나에서 고정된 epoch 의 HELLO 를 초당 20회로 10초. 그 출발지는 받은 것에 답하지 않는다 | C9 |

이 코드가 정한 것. 문서가 정하지 않은 자리다.

| 무엇 | 값 | 근거 |
|------|-----|------|
| 후보 | 가짜 피어마다 0.0.0.0:0 에 묶은 UDP 소켓 하나. 기본 경로 인터페이스의 IPv4 와 그 포트를 local 후보 하나로 등록한다 | 서버 위생(control_plane.md 4.4)이 루프백을 거부한다. 같은 기기의 자기 주소는 클라이언트의 수신 후보 위생(protocol.md 10.1 자기 서브넷 행의 표)을 통과한다 |
| LAN 주소를 고르는 법 | LAN_PROBE(192.0.2.1:9)로 UDP connect 만 하고 getsockname. 루프백이나 0.0.0.0/8 이면 명령이 실패한다 | UDP connect 는 경로만 고르고 패킷을 보내지 않는다. 문서용 대역이라 경로가 있어도 닿을 곳이 없다 |
| 상대 | 헤더의 peer_id 로 가른다. 상대마다 epoch(0 아닌 secrets 32비트), nonce(secrets 16바이트), 0 부터 오르는 sequence 하나 | protocol.md 4.3, 4.4, 5.1 의 시도 단위. 가짜 호스트에 플레이어가 여럿 붙어도 쌍마다 따로다 |
| 받은 것의 검사 | 8.1 공통 검사 1~6번, 7번(peer_id 의 공개키를 아는가), 8번(태그). 걸리면 fake.drop 줄만. 태그가 틀리면 reason=bad_tag | 9번부터는 보지 않는다. 상대의 세션을 미리 모르고, 처음 온 HELLO 가 상대를 정한다 |
| 키 | 참가마다 X25519 키 쌍 하나(tunnel_crypto). 공개키를 register_candidate 의 public_key 로 보낸다. 상대의 공개키는 ready 가 참인 peers 원소에서 읽는다. 호스트는 host_report 의 응답, 플레이어는 get_peers 를 PEERS_POLL_S 마다 불러 호스트의 공개키를 얻을 때까지. 보내는 것은 모두 그 쌍 키로 봉인한다 | 진짜 클라이언트가 그 키로만 연다. 가짜 플레이어는 원래 get_peers 를 부르지 않았다 |
| HELLO 의 virtual_ip | 서버가 준 자기 가상 IP | 상대가 8.2 에서 대조한다 |
| hello_only 의 끝 | 그 상대의 CLOSE 를 받거나 fake_clear, clear, quit | 상대는 실패하며 학습한 주소로 CLOSE 0x03 을 보낸다(9.6) |
| 가짜 호스트의 host_report | 등록 직후 한 번, 그 뒤 HOST_REPORT_OPEN_S(5초)마다. 정원 간격(30초)은 쓰지 않는다. departed 는 보내지 않는다 | 확인이 늦지 않게 한다. 가짜 호스트는 세션 끝을 추적하지 않는다 |
| host_report 의 오류 | rate_limited, internal, unavailable, 전송 오류는 다음 주기에 다시. 그 밖은 멈춘다 | control_plane.md 4.6 호스트의 오류 표 |
| 제어 서버 호출의 시간 제한 | 연결과 응답 각각 CP_CALL_TIMEOUT_S(10초) | 시험 장치다. burn 의 응답 대기와 같은 값 |
| 개수 | 동시에 MAX_FAKES(8)개까지 | 다른 주입처럼 상한을 둔다 |
| clear | 가짜 피어도 모두 멈춘다 | lobby-check 가 장면마다 clear 로 비운다. 앞 장면의 피어가 다음 장면에 남지 않게 한다 |
| 소켓 | 스레드 하나가 select 로 소켓들을 짧게 기다리며 돈다 | 이유는 FakeEndpoint 의 설명에 있다 |
| 장면을 여는 때 | 상대의 HELLO_ACK 이 우리 nonce 를 echo 한 뒤 SCENE_DELAY_S(2초) | 상대는 그 HELLO_ACK 을 보낸 순간 CONNECTED 다(9.2). 2초는 상대의 진입 송신(KEEPALIVE, ROSTER)이 장면 앞에 끝나게 한다 |
| 후보 밖 출발지 | 처음 쓸 때 0.0.0.0:0 에 하나씩 연다. 받은 것은 줄만 내고 답하지 않는다 | probe5 와 flood 의 출발지는 등록한 후보가 아니어야 한다(10.4 (c)). flood 는 roadmap 의 (a) 처럼 답하지 않는 주입기다 |

로그. 서버의 줄(control_plane.md 7.5)은 그대로 표준 오류에 나간다. 하네스의 줄은 `HARNESS <이벤트> 이름=값`
이고 같은 표준 오류에 나간다. **하네스 줄에도 room_id, peer_token, client_nonce 를 싣지 않는다.** 같은 흐름에서
roadmap Phase 3 의 "서버 로그에 room_id 와 peer_token 이 없다" 를 grep 하기 때문이다. 관리 응답에는 실릴 수 있다.

정리. 테이블은 끝날 때 지운다. 가짜 피어는 끝날 때 소켓을 닫는다. 관리 명령 quit, Ctrl+C, Ctrl+Break, 그리고 --exit-on-stdin-eof 를 주면 표준
입력의 EOF(부른 프로세스가 죽음)에 멈춘다. 강제 종료(TerminateProcess)만은 정리하지 못한다. DynamoDB local 은
-inMemory 라 컨테이너를 멈추면 같이 사라진다.

DynamoDB local 에 닿지 않으면 건너뛰지 않는다. 종료 코드 3 과 띄우는 명령을 낸다.

    .venv/Scripts/python tests/harness/cp_harness.py [--ddb http://127.0.0.1:8001] [--port 0] [--admin-port 0]
"""

from __future__ import annotations

import argparse
import asyncio
import ipaddress
import json
import os
import re
import secrets
import select
import shutil
import socket
import ssl
import struct
import sys
import tempfile
import threading
import time
import uuid
from collections import Counter
from pathlib import Path

_CS = Path(__file__).resolve().parents[2]  # control-server/
if os.environ.get("CP_SRC"):
    _CS = Path(os.environ["CP_SRC"]).resolve()
if str(_CS) not in sys.path:
    sys.path.insert(0, str(_CS))

from controlplane import clock as cp_clock  # noqa: E402
from controlplane import ids, log  # noqa: E402
from controlplane.constants import (DDB_CONNECT_TIMEOUT_S, DDB_MAX_ATTEMPTS, DDB_READ_TIMEOUT_S,  # noqa: E402
                                    HOST_REPORT_OPEN_S, OPS, SERVER_READ_TIMEOUT_S)
from controlplane.errors import STATUS, OpError  # noqa: E402

_TESTS = str(Path(__file__).resolve().parents[1])  # tests/. 스크립트로 띄워도 harness 패키지를 찾는다
if _TESTS not in sys.path:
    sys.path.insert(0, _TESTS)
from harness import tunnel_crypto  # noqa: E402

HOST = "127.0.0.1"
# 시험용 TLS 인증서와 키, 그 고정값 (control_plane.md 3.6). 진짜 클라이언트는 --server-pin 으로 PIN_FILE 의 값을 받는다.
TLS_DIR = Path(__file__).resolve().parents[1] / "tls"
PIN_FILE = TLS_DIR / "pin.txt"
DEFAULT_DDB = "http://127.0.0.1:8001"
DOCKER_CMD = ("docker run -d --rm --name sangtachi-ddb -p 127.0.0.1:8001:8000 amazon/dynamodb-local:3.3.1 "
              "-jar DynamoDBLocal.jar -inMemory -sharedDb")
EXIT_USAGE = 2
EXIT_NO_DDB = 3

# store.py 의 쓰기 이름(on_write 의 label). 커밋 뒤 실패를 걸 수 있는 자리의 허용 목록이다.
WRITE_LABELS = ("create_room", "join_room", "register_candidates", "release_peer", "reject_peer", "reclaim_peer",
                "confirm_pair", "renew_room", "renew_item")
# 오류 주입으로 돌려줄 수 있는 코드. errors.STATUS 의 키 전부다 (too_large 는 status 가 둘이라 뺀다).
ERROR_CODES = tuple(STATUS)
KINDS = ("delay", "error", "after_commit", "hold", "drop")
MAX_COUNT = 100
MAX_DELAY_MS = 60_000
MAX_OFFSET_MS = 10 * 365 * 86_400_000
MAX_BURN = 50
HOLD_MAX_S = 30.0
FAKE_KEY_ID = "fakeLocalOnlyNotAKey"
FAKE_SECRET = "fakeLocalOnlyNotASecret"
FAKE_REGION = "local-only"
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


# ---------------------------------------------------------------- 하네스 로그

_out_lock = threading.Lock()
_VALUE = re.compile(r"[!-<>-~]+")


def _write_line(line: str) -> None:
    with _out_lock:
        sys.stderr.write(line + "\n")
        sys.stderr.flush()


def hline(event: str, **fields: object) -> str:
    """`HARNESS <이벤트> 이름=값`. 값은 공백·'='·제어 문자 없는 ASCII 로 바꾼다. 빈 값은 '-'."""
    parts = ["HARNESS", event]
    for name, value in fields.items():
        text = str(value) if value not in ("", None) else "-"
        if not _VALUE.fullmatch(text):
            text = re.sub(r"[^!-<>-~]", "_", text) or "-"
        parts.append(f"{name}={text}")
    return " ".join(parts)


def hlog(event: str, **fields: object) -> None:
    _write_line(hline(event, **fields))


# ---------------------------------------------------------------- 주입 상태 (순수)

class Injections:
    """주입 규칙의 큐. take 가 그 종류에서 연산이 맞는 첫 규칙을 하나 쓴다. 스레드 안전하다.

    규칙의 op 는 연산 이름이거나 "*" 다. after_commit 의 op 는 store 의 쓰기 이름(WRITE_LABELS)이다.
    hold 와 drop 은 연결을 읽기 전에 정하므로 op 가 "*" 뿐이다.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._rules: list[dict] = []
        self.fired: Counter = Counter()
        self.offset_ms = 0

    def add(self, kind: str, op: str, count: int, **params: object) -> dict:
        check_rule(kind, op, count, params)
        rule = {"kind": kind, "op": op, "left": count, **params}
        with self._lock:
            self._rules.append(rule)
        return dict(rule)

    def take(self, kind: str, op: str, **match: object) -> dict | None:
        """match 를 주면 규칙의 그 인자도 같아야 한다 (error 의 when)."""
        with self._lock:
            for i, rule in enumerate(self._rules):
                if rule["kind"] == kind and rule["op"] in ("*", op) and all(rule.get(k) == v for k, v in match.items()):
                    rule["left"] -= 1
                    if rule["left"] <= 0:
                        del self._rules[i]
                    self.fired[kind] += 1
                    return dict(rule)
        return None

    def pending(self) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._rules]

    def clear(self) -> None:
        with self._lock:
            self._rules.clear()
            self.fired.clear()
            self.offset_ms = 0


def check_rule(kind: str, op: str, count: object, params: dict) -> None:
    """규칙 하나의 판정. 허용 목록이다. 모르는 것은 ValueError."""
    if kind not in KINDS:
        raise ValueError("unknown kind")
    if type(count) is not int or not 1 <= count <= MAX_COUNT:
        raise ValueError("count must be 1..100")
    allowed = {"delay": {"ms", "when"}, "error": {"code", "when"}, "after_commit": set(), "hold": set(),
               "drop": set()}[kind]
    if set(params) != allowed:
        raise ValueError("wrong parameters for " + kind)
    if kind == "after_commit":
        if op not in WRITE_LABELS:
            raise ValueError("after_commit needs a store write label")
    elif kind in ("hold", "drop"):
        if op != "*":
            raise ValueError(kind + " applies to any op only")
    elif op != "*" and op not in OPS:
        raise ValueError("unknown op")
    if kind == "delay":
        ms = params["ms"]
        if type(ms) is not int or not 0 <= ms <= MAX_DELAY_MS:
            raise ValueError("ms must be 0..60000")
    if kind in ("delay", "error") and params["when"] not in ("before", "after"):
        raise ValueError("when must be before or after")
    if kind == "error" and params["code"] not in ERROR_CODES:
        raise ValueError("unknown error code")


class RateClock:
    """RateTable 의 초 단위 시계. freeze 하면 그 값에 멈추고 thaw 하면 실제 단조 시계로 돌아간다(멈춘 동안 흐른
    시간이 한꺼번에 보충된다). advance 는 앞으로만 민다. 뒤로 가지 않는다(단조)."""

    def __init__(self, base=time.monotonic) -> None:
        self._base = base
        self._lock = threading.Lock()
        self._frozen: float | None = None
        self._ahead = 0.0

    def __call__(self) -> float:
        with self._lock:
            if self._frozen is not None:
                return self._frozen
            return self._base() + self._ahead

    @property
    def frozen(self) -> bool:
        return self._frozen is not None

    def freeze(self) -> None:
        now = self()
        with self._lock:
            self._frozen = now

    def thaw(self) -> None:
        with self._lock:
            if self._frozen is not None:
                # 멈춘 값보다 뒤로 가지 않게 한다
                self._ahead = max(self._ahead, self._frozen - self._base())
            self._frozen = None

    def advance(self, seconds: float) -> None:
        if not 0 <= seconds <= 86_400:
            raise ValueError("seconds must be 0..86400")
        with self._lock:
            self._ahead += seconds
            if self._frozen is not None:
                self._frozen += seconds


# ---------------------------------------------------------------- 관리 명령 (순수 파싱)

_TOKEN = re.compile(r"[A-Za-z0-9_*#.:-]+")
# 명령 -> {인자: 형}. 형은 "int", "str". 모든 인자는 필수다. 관리 응답은 한 줄 JSON 이다.
COMMANDS: dict[str, dict[str, str]] = {
    "ping": {},
    "delay": {"op": "str", "count": "int", "ms": "int", "when": "str"},
    "error": {"op": "str", "count": "int", "code": "str", "when": "str"},
    "after_commit": {"label": "str", "count": "int"},
    "hold": {"count": "int"},
    "drop": {"count": "int"},
    "clock": {"offset_ms": "int"},
    "rate_freeze": {},
    "rate_thaw": {},
    "rate_advance": {"s": "int"},
    "rate_reset": {},
    "rate": {},
    "burn": {"n": "int"},
    "count": {},
    "room": {"id": "str"},
    "pending": {},
    "clear": {},
    "fake_host": {"name": "str", "mode": "str"},
    "fake_player": {"room": "str", "name": "str", "mode": "str"},
    "fake_clear": {},
    "quit": {},
}


def parse_command(line: str) -> tuple[str, dict]:
    """`동사 이름=값 ...`. 모르는 동사, 빠진 인자, 남는 인자, 형이 틀린 값은 ValueError."""
    if not isinstance(line, str) or not line.isascii():
        raise ValueError("ascii only")
    words = line.split()
    if not words:
        raise ValueError("empty command")
    verb, rest = words[0], words[1:]
    spec = COMMANDS.get(verb)
    if spec is None:
        raise ValueError("unknown command")
    args: dict = {}
    for word in rest:
        name, sep, value = word.partition("=")
        if not sep or name not in spec or name in args:
            raise ValueError("bad argument")
        if _TOKEN.fullmatch(value) is None:
            raise ValueError("bad value")
        if spec[name] == "int":
            if re.fullmatch(r"-?[0-9]{1,15}", value) is None:
                raise ValueError("bad integer")
            args[name] = int(value)
        else:
            args[name] = value
    if set(args) != set(spec):
        raise ValueError("missing argument")
    return verb, args


# ---------------------------------------------------------------- STUN 응답기

MAGIC = b"\x21\x12\xa4\x42"


# 응답기가 매핑으로 적는 주소. 출발지 포트는 그대로 두고 주소만 바꾼다.
#
# 루프백(127.0.0.1)을 그대로 적으면 클라이언트가 그것을 반사 후보로 등록하고, 서버의 후보 위생
# (control_plane.md 4.4, protocol.md 10.1)이 루프백을 거부해 모든 register_candidate 가 bad_request 가 된다.
# 그래서 문서용 대역(RFC 5737)의 주소를 적는다. 경로가 없는 대역이라 Phase 3 에서는 그리로 아무것도 나가지 않고,
# 위생 표의 거부 대역도 아니다. 받는 값은 이 세 대역과, 거부 경로를 일부러 밟을 때의 127.0.0.1 뿐이다 (허용 목록).
DEFAULT_MAPPED_IP = "192.0.2.1"
_MAPPED_ALLOWED = re.compile(r"(?:192\.0\.2|198\.51\.100|203\.0\.113)\.(?:25[0-4]|2[0-4][0-9]|1[0-9][0-9]|[1-9][0-9]|[1-9])"
                             r"|127\.0\.0\.1")


def check_mapped_ip(text: str) -> str:
    if not isinstance(text, str) or _MAPPED_ALLOWED.fullmatch(text) is None:
        raise ValueError("mapped ip must be in 192.0.2.0/24, 198.51.100.0/24, 203.0.113.0/24 (host part 1..254) "
                         "or be 127.0.0.1")
    return text


def stun_response(request: bytes, addr: tuple[str, int], mapped_ip: str | None = None) -> bytes | None:
    """Binding Request 면 XOR-MAPPED-ADDRESS 하나를 실은 Success Response. 아니면 None (RFC 5389).

    매핑의 포트는 출발지 포트다. 주소는 mapped_ip 이고 없으면 출발지 주소다."""
    if len(request) < 20 or request[0:2] != b"\x00\x01" or request[4:8] != MAGIC:
        return None
    host, port = (mapped_ip or addr[0]), addr[1]
    octets = bytes(int(x) for x in host.split("."))
    xport = (port ^ 0x2112).to_bytes(2, "big")
    xaddr = bytes(a ^ b for a, b in zip(octets, MAGIC))
    attr = b"\x00\x20\x00\x08" + b"\x00\x01" + xport + xaddr
    return b"\x01\x01" + len(attr).to_bytes(2, "big") + MAGIC + request[8:20] + attr


class StunResponder(asyncio.DatagramProtocol):
    def __init__(self, mapped_ip: str = DEFAULT_MAPPED_IP) -> None:
        self.transport = None
        self.port = 0
        self.mapped_ip = mapped_ip

    def connection_made(self, transport) -> None:
        self.transport = transport
        self.port = transport.get_extra_info("sockname")[1]

    def datagram_received(self, data: bytes, addr) -> None:
        out = stun_response(data, addr, self.mapped_ip)
        if out is None:
            return
        hlog("stun.request", port=self.port, src=f"{addr[0]}:{addr[1]}")
        self.transport.sendto(out, addr)


# ---------------------------------------------------------------- 가짜 피어 (터널 프로토콜의 일부)
#
# 바이트는 protocol.md 4.1 헤더, 5.1 HELLO, 5.2 HELLO_ACK, 5.6 CLOSE 다. 모든 패킷은 쌍 키로 봉인한다(tunnel_crypto).
# 받은 것은 8.1 공통 검사 1~6번, 7번(공개키를 아는 peer_id), 8번(태그)으로 가린다. 9번부터는 보지 않는다. 가짜 피어는
# 상대의 세션을 미리 모르고, 처음 온 HELLO 가 상대를 정한다.

TUNNEL_MAGIC = 0x53414E47
TUNNEL_VERSION = 0x02
HEADER_SIZE = 20
TAG_SIZE = tunnel_crypto.TAG_SIZE
_HEADER = struct.Struct(">IBBHIII")  # magic, version, type, payload_length, peer_id, session_epoch, sequence
HELLO, HELLO_ACK, KEEPALIVE, CLOSE = 0x01, 0x02, 0x03, 0x07
TYPE_NAMES = {0x01: "HELLO", 0x02: "HELLO_ACK", 0x03: "KEEPALIVE", 0x04: "DATA", 0x05: "PING", 0x06: "PONG",
              0x07: "CLOSE", 0x08: "ROSTER"}
# 8.1 검사 6번의 타입별 평문 길이 (하한, 상한). payload_length 는 평문 길이 + TAG_SIZE 다.
_TYPE_LEN = {0x01: (20, 20), 0x02: (20, 20), 0x03: (0, 0), 0x04: (20, 1436), 0x05: (8, 8), 0x06: (8, 8),
             0x07: (1, 1), 0x08: (16, 265)}
# 뒤의 넷은 장면 모드다. 상대를 CONNECTED 까지 데려간 뒤 장면 하나를 연다 (tools/phase4-capture 의 C6~C9).
SCENE_MODES = ("close_then_keepalive", "renegotiate", "probe5", "flood")
FAKE_MODES = ("silent", "ack_only", "hello_only", "close01", "close03") + SCENE_MODES
_CLOSE_REASON = {"close01": 0x01, "close03": 0x03}
HELLO_RESEND_S = 0.2  # protocol.md 11장 HELLO 재전송 간격
SCENE_DELAY_S = 2.0         # 상대가 CONNECTED 에 든 뒤 장면을 열기까지
SCENE_KEEPALIVES = 12       # close_then_keepalive 가 CLOSE 뒤에 1초마다 보내는 KEEPALIVE 수
SCENE_KEEPALIVE_S = 1.0
PROBE_SOURCES = 5           # probe5 의 후보 밖 출발지 수 (roadmap.md Phase 4 잠정 경로 상한의 "다섯 곳")
PROBE_AGAIN_S = 1.0         # probe5 의 둘째 바퀴. 잠정 경로의 수명 5초(protocol.md 11장) 안이다
FLOOD_INTERVAL_S = 0.05     # flood 는 초당 20회 (roadmap.md Phase 4 무검증 목적지 공통 예산 (a))
FLOOD_DURATION_S = 10.0
MAX_FAKES = 8
PEERS_POLL_S = 1.0          # 가짜 플레이어의 get_peers 간격. protocol.md 11장 폴링 간격과 같다
FAKE_RECV_POLL_S = 0.02
CP_CALL_TIMEOUT_S = 10
# LAN 주소를 고를 때 UDP connect 만 하는 목적지. 문서용 대역(RFC 5737)이라 어디에도 닿지 않고, UDP connect 는
# 경로만 고르므로 패킷도 나가지 않는다.
LAN_PROBE = ("192.0.2.1", 9)
_PUBLIC_KEY = re.compile(r"[0-9a-f]{64}")


def encode_packet(ptype: int, peer_id: int, epoch: int, seq: int, payload: bytes, key: bytes) -> bytes:
    """protocol.md 4.1 헤더를 필드 단위로 big-endian 으로 쓰고 key 로 봉인한다. payload 는 평문이다."""
    header = _HEADER.pack(TUNNEL_MAGIC, TUNNEL_VERSION, ptype, len(payload) + TAG_SIZE, peer_id, epoch, seq)
    return tunnel_crypto.seal_packet(key, header, payload)


def decode_packet(data: bytes) -> tuple[dict | None, str]:
    """8.1 공통 검사 1~6번. 바이트만 본다. (헤더 사전, "") 이거나 (None, 걸린 검사의 이름). 평문은 열어야 나온다."""
    if len(data) < HEADER_SIZE + TAG_SIZE:
        return None, "short"
    magic, version, ptype, length, peer_id, epoch, seq = _HEADER.unpack_from(data)
    if magic != TUNNEL_MAGIC:
        return None, "magic"
    if version != TUNNEL_VERSION:
        return None, "version"
    if ptype not in _TYPE_LEN:
        return None, "unknown_type"
    if length != len(data) - HEADER_SIZE:
        return None, "length"
    low, high = _TYPE_LEN[ptype]
    if not low <= length - TAG_SIZE <= high:
        return None, "type_length"
    return {"type": ptype, "peer_id": peer_id, "epoch": epoch, "seq": seq}, ""


def check_lan_ip(text: str) -> str:
    """후보로 등록할 주소. 서버 위생(control_plane.md 4.4)이 거부하는 루프백과 "이 네트워크" 대역이면 ValueError."""
    addr = ipaddress.IPv4Address(text)
    if addr.is_loopback or addr in ipaddress.IPv4Network("0.0.0.0/8"):
        raise ValueError("no non-loopback IPv4 on the default route")
    return text


def lan_ipv4() -> str:
    """기본 경로 인터페이스의 IPv4. LAN_PROBE 로 UDP connect 만 하고 getsockname 으로 읽는다."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(LAN_PROBE)
        except OSError as exc:
            raise ValueError("no IPv4 default route") from exc
        return check_lan_ip(s.getsockname()[0])


def _new_epoch(randbits=secrets.randbits) -> int:
    """protocol.md 4.3. 0 은 쓰지 않는다."""
    while True:
        epoch = randbits(32)
        if epoch:
            return epoch


class FakeSession:
    """상대 피어 하나에 대한 가짜 피어의 시도. 처음 받은 그 상대의 HELLO 가 만든다."""

    def __init__(self, addr: tuple[str, int], key: bytes, randbits=secrets.randbits,
                 token_bytes=secrets.token_bytes) -> None:
        self.addr = addr                    # 처음 받은 HELLO 의 출발지. HELLO 와 CLOSE 는 여기로만 보낸다
        self.key = key                      # 이 쌍의 보내는 키. 재협상의 새 epoch 에도 같은 키다
        self.epoch = _new_epoch(randbits)
        self.nonce = token_bytes(16)        # 5.1. 시도에 하나, 재전송에서 같은 값
        self.seq = 0                        # 4.4. 첫 송신이 0
        self.resend_at: float | None = None  # hello_only 의 다음 HELLO 시각. None 이면 보내지 않는다
        # 장면 모드
        self.scene_at: float | None = None   # 상대의 HELLO_ACK 이 우리 nonce 를 echo 한 뒤 SCENE_DELAY_S
        self.scene_open = False              # 연 뒤에는 상대에게 답하지 않는다
        self.keepalives_left = 0
        self.keepalive_at: float | None = None
        self.flood_at: float | None = None
        self.flood_end = 0.0
        self.probe_again_at: float | None = None


class FakePeer:
    """모드별 반응. 소켓을 모른다. receive 와 due 가 보낼 것 (타입 이름, 데이터그램, 목적지, 출발지, 줄에 더할
    필드) 의 목록을 돌려준다. 출발지 0 은 후보로 등록한 소켓이고 1 부터는 후보 밖의 소켓이다 (FakeEndpoint 가 연다).

    한 스레드(FakeEndpoint)만 부른다. learn_key 만 제어 서버를 부르는 쪽이 부른다."""

    def __init__(self, name: str, role: str, mode: str, peer_id: int, virtual_ip: str, port: int, secret: bytes,
                 randbits=secrets.randbits, token_bytes=secrets.token_bytes) -> None:
        if mode not in FAKE_MODES:
            raise ValueError("mode must be one of " + ", ".join(FAKE_MODES))
        self.name, self.role, self.mode = name, role, mode
        self.peer_id = peer_id
        self.vip = ipaddress.IPv4Address(virtual_ip).packed
        self.port = port
        self.secret = secret
        self.public = tunnel_crypto.public_key(secret)
        # 상대 peer_id -> (공개키, 보내는 키, 받는 키). learn_key 만 넣는다
        self.keys: dict[int, tuple[bytes, bytes, bytes]] = {}
        self.sessions: dict[int, FakeSession] = {}
        self._randbits, self._token_bytes = randbits, token_bytes

    def learn_key(self, remote: int, public_hex: object) -> None:
        """ready 가 참인 peers 원소의 public_key. 제어 서버를 부르는 쪽(asyncio 스레드)이 부른다. 사전에 한 항목을
        넣는 것뿐이라 수신 스레드의 읽기와 겹쳐도 된다. 형이 틀리거나 쌍 키를 만들 수 없으면 fake.bad_key 줄만 낸다."""
        if not isinstance(public_hex, str) or _PUBLIC_KEY.fullmatch(public_hex) is None:
            hlog("fake.bad_key", name=self.name, peer_id=remote, reason="format")
            return
        public = bytes.fromhex(public_hex)
        if remote in self.keys and self.keys[remote][0] == public:
            return
        pair = tunnel_crypto.pair_keys(self.secret, self.public, public)
        if pair is None:
            hlog("fake.bad_key", name=self.name, peer_id=remote, reason="pair")
            return
        self.keys[remote] = (public, *pair)
        hlog("fake.key", name=self.name, port=self.port, peer_id=remote)

    def _session(self, remote: int, addr: tuple[str, int]) -> FakeSession:
        sess = self.sessions[remote] = FakeSession(addr, self.keys[remote][1], self._randbits, self._token_bytes)
        return sess

    def _packet(self, sess: FakeSession, ptype: int, payload: bytes, via: int = 0,
                dest: tuple[str, int] | None = None) -> tuple[str, bytes, tuple[str, int], int, dict]:
        """(타입 이름, 봉인한 데이터그램, 목적지, 출발지, fake.tx 줄에 더할 필드). 목적지를 주지 않으면 sess.addr 다."""
        # protocol.md 4.4: 순환하지 않는다. 같은 키 아래 nonce 가 다시 나오므로 0xFFFFFFFF 뒤에는 보내지 않는다.
        # 하네스가 닿을 일은 없으므로 조용히 버리지 않고 멈춘다.
        if sess.seq > 0xFFFFFFFF:
            raise RuntimeError("sequence exhausted")
        data = encode_packet(ptype, self.peer_id, sess.epoch, sess.seq, payload, sess.key)
        sess.seq += 1
        extra = {"reason": payload[0]} if ptype == CLOSE else {}
        return TYPE_NAMES[ptype], data, dest or sess.addr, via, extra

    def _hello(self, sess: FakeSession):
        return self._packet(sess, HELLO, sess.nonce + self.vip)

    def receive(self, data: bytes, addr: tuple[str, int], now: float) -> list:
        hdr, why = decode_packet(data)
        src = f"{addr[0]}:{addr[1]}"
        if hdr is None:
            hlog("fake.drop", name=self.name, port=self.port, reason=why, src=src)
            return []
        ptype, remote = hdr["type"], hdr["peer_id"]
        keys = self.keys.get(remote)
        if keys is None:
            hlog("fake.drop", name=self.name, port=self.port, reason="unknown_peer", src=src, peer_id=remote)
            return []
        payload = tunnel_crypto.open_packet(keys[2], data)
        if payload is None:
            hlog("fake.drop", name=self.name, port=self.port, reason="bad_tag", src=src, peer_id=remote)
            return []
        hdr["payload"] = payload
        extra = {"reason": hdr["payload"][0]} if ptype == CLOSE else {}
        hlog("fake.rx", name=self.name, port=self.port, type=TYPE_NAMES[ptype], src=src, peer_id=remote,
             seq=hdr["seq"], **extra)
        sess = self.sessions.get(remote)
        if ptype == CLOSE:
            if sess is not None:
                sess.resend_at = None
            return []
        if self.mode in SCENE_MODES:
            return self._scene_receive(ptype, hdr, remote, addr, now)
        if ptype != HELLO or self.mode == "silent":
            return []
        if self.mode == "ack_only":
            if sess is None:
                sess = self._session(remote, addr)
            return [self._packet(sess, HELLO_ACK, hdr["payload"][:16] + self.vip, dest=addr)]  # 그 데이터그램의 출발지로
        if sess is not None:
            return []  # hello_only 와 close 모드는 상대의 첫 HELLO 에만 반응한다
        sess = self._session(remote, addr)
        if self.mode == "hello_only":
            sess.resend_at = now + HELLO_RESEND_S
            return [self._hello(sess)]
        return [self._hello(sess), self._packet(sess, CLOSE, bytes([_CLOSE_REASON[self.mode]]))]

    def _scene_receive(self, ptype: int, hdr: dict, remote: int, addr: tuple[str, int], now: float) -> list:
        """장면 모드의 수립. 상대의 HELLO 에 HELLO_ACK 을 그 출발지로 답하고, 처음이면 우리 HELLO 도 보낸다.
        상대가 우리 nonce 를 echo 하면 SCENE_DELAY_S 뒤에 장면을 연다. 연 뒤에는 아무것도 답하지 않는다."""
        sess = self.sessions.get(remote)
        if sess is not None and sess.scene_open:
            return []
        if ptype == HELLO:
            out = []
            if sess is None:
                sess = self._session(remote, addr)
                out.append(self._hello(sess))
            return [self._packet(sess, HELLO_ACK, hdr["payload"][:16] + self.vip, dest=addr)] + out
        if ptype == HELLO_ACK and sess is not None and sess.scene_at is None and hdr["payload"][:16] == sess.nonce:
            sess.scene_at = now + SCENE_DELAY_S
        return []

    def _open_scene(self, sess: FakeSession, now: float) -> list:
        sess.scene_open = True
        hlog("fake.scene", name=self.name, port=self.port, mode=self.mode)
        if self.mode == "close_then_keepalive":
            # C6: CLOSE 0x00 뒤에도 같은 세션 값으로 KEEPALIVE 를 계속 보낸다.
            sess.keepalives_left = SCENE_KEEPALIVES
            sess.keepalive_at = now + SCENE_KEEPALIVE_S
            return [self._packet(sess, CLOSE, bytes([0x00]))]
        if self.mode == "renegotiate":
            # C7: 같은 주소에서 새 시도의 HELLO. epoch 와 nonce 를 새로 뽑고 sequence 는 0 부터다 (4.3, 4.4, 5.1).
            # 쌍 키는 그대로다. 키는 참가에 묶이고 epoch 에 묶이지 않는다.
            sess.epoch = _new_epoch(self._randbits)
            sess.nonce = self._token_bytes(16)
            sess.seq = 0
            return [self._hello(sess)]
        if self.mode == "probe5":
            # C8: 후보 밖의 서로 다른 출발지 다섯 곳에서 고정된 epoch 로 sequence 를 전진시키는 KEEPALIVE 하나씩.
            # PROBE_AGAIN_S 뒤에 한 바퀴 더 보낸다. 잠정 경로가 살아 있는 동안 같은 경로에서 또 와도 검증 HELLO 가
            # 다시 나가지 않는지를 보려는 것이다.
            sess.probe_again_at = now + PROBE_AGAIN_S
            return self._probe_round(sess)
        # flood. C9: 후보 밖 출발지 하나에서 고정된 epoch 의 HELLO 를 초당 20회로 10초.
        sess.flood_at = now
        sess.flood_end = now + FLOOD_DURATION_S
        return []

    def _probe_round(self, sess: FakeSession) -> list:
        return [self._packet(sess, KEEPALIVE, b"", via=k) for k in range(1, PROBE_SOURCES + 1)]

    def due(self, now: float) -> list:
        out = []
        for sess in self.sessions.values():
            if sess.probe_again_at is not None and now >= sess.probe_again_at:
                sess.probe_again_at = None
                out += self._probe_round(sess)
            if sess.resend_at is not None and now >= sess.resend_at:
                sess.resend_at = now + HELLO_RESEND_S
                out.append(self._hello(sess))
            if sess.scene_at is not None and not sess.scene_open and now >= sess.scene_at:
                out += self._open_scene(sess, now)
            if sess.keepalives_left and now >= sess.keepalive_at:
                sess.keepalives_left -= 1
                sess.keepalive_at += SCENE_KEEPALIVE_S
                out.append(self._packet(sess, KEEPALIVE, b""))
            if sess.flood_at is not None and now >= sess.flood_at:
                if now >= sess.flood_end:
                    sess.flood_at = None
                else:
                    sess.flood_at += FLOOD_INTERVAL_S
                    out.append(self._packet(sess, HELLO, sess.nonce + self.vip, via=1))
        return out


class FakeEndpoint:
    """가짜 피어의 UDP 소켓들과 그 스레드.

    asyncio 데이터그램 전송을 쓰지 않는다. Windows 의 proactor 전송은 recvfrom 이 ConnectionResetError(닫힌
    포트로 보낸 뒤 오는 ICMP)를 내면 error_received 를 부르고 다음 수신을 걸지 않는다(Python 3.14 의
    _ProactorDatagramTransport._loop_reading). hello_only 는 상대가 끝난 뒤에도 보낼 수 있어 실제로 난다.

    소켓 0 은 후보로 등록한 것이다. 장면 모드가 후보 밖 출발지(1 부터)를 쓰면 그때 0.0.0.0:0 에 하나씩 연다.
    그 소켓에 온 것은 fake.rx 줄만 내고 답하지 않는다. 상대가 그 출발지로 무엇을 보냈는지를 하네스 로그로도
    셀 수 있게 하려는 것이다."""

    def __init__(self, peer: FakePeer, sock: socket.socket) -> None:
        self.peer = peer
        self.sock = sock
        self.extra: dict[int, socket.socket] = {}
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._run, name=f"fake-{peer.port}", daemon=True)

    def _socket(self, via: int) -> socket.socket:
        if via == 0:
            return self.sock
        if via not in self.extra:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.bind(("0.0.0.0", 0))
            self.extra[via] = s
            hlog("fake.source", name=self.peer.name, port=self.peer.port, via=via, src_port=s.getsockname()[1])
        return self.extra[via]

    def _send(self, kind: str, data: bytes, dest: tuple[str, int], via: int = 0, extra: dict | None = None) -> None:
        try:
            sock = self._socket(via)
            sock.sendto(data, dest)
        except OSError as exc:
            hlog("fake.tx_error", name=self.peer.name, port=self.peer.port, type=kind, exc=type(exc).__name__)
            return
        seq = int.from_bytes(data[16:20], "big")
        hlog("fake.tx", name=self.peer.name, port=sock.getsockname()[1], type=kind, dst=f"{dest[0]}:{dest[1]}",
             seq=seq, **(extra or {}))

    def _log_extra(self, sock: socket.socket, data: bytes, addr: tuple[str, int]) -> None:
        """헤더만 읽는다. 답하지 않으므로 열지 않는다."""
        hdr, why = decode_packet(data)
        port = sock.getsockname()[1]
        if hdr is None:
            hlog("fake.drop", name=self.peer.name, port=port, reason=why, src=f"{addr[0]}:{addr[1]}")
        else:
            hlog("fake.rx", name=self.peer.name, port=port, type=TYPE_NAMES[hdr["type"]], src=f"{addr[0]}:{addr[1]}",
                 peer_id=hdr["peer_id"], seq=hdr["seq"])

    def _run(self) -> None:
        while not self.stop.is_set():
            out = []
            socks = [self.sock, *self.extra.values()]
            try:
                ready, _, _ = select.select(socks, [], [], FAKE_RECV_POLL_S)
            except OSError as exc:
                if not self.stop.is_set():
                    hlog("error", reason="fake_select_failed", port=self.peer.port, exc=type(exc).__name__)
                break
            for sock in ready:
                try:
                    data, addr = sock.recvfrom(2048)
                except ConnectionResetError:
                    hlog("fake.icmp", name=self.peer.name, port=sock.getsockname()[1])
                    continue
                except OSError as exc:
                    if not self.stop.is_set():
                        hlog("error", reason="fake_recv_failed", port=self.peer.port, exc=type(exc).__name__)
                    self.stop.set()
                    break
                if sock is self.sock:
                    out += self.peer.receive(data, addr, time.monotonic())
                else:
                    self._log_extra(sock, data, addr)
            for item in out + self.peer.due(time.monotonic()):
                self._send(*item)

    def start(self) -> None:
        self.thread.start()

    def close(self) -> None:
        self.stop.set()
        self.thread.join(2)
        self.sock.close()
        for s in self.extra.values():
            s.close()


# 가짜 피어가 하네스 자신의 제어 서버에 보내는 요청. control_plane.md 3.3 의 형식 그대로다.

class CpCallError(ValueError):
    def __init__(self, op: str, code: str) -> None:
        super().__init__(f"{op} failed: {code}")
        self.code = code


def build_request(op: str, body: dict) -> bytes:
    data = json.dumps(body, separators=(",", ":")).encode("ascii")
    return (f"POST /v1/{op} HTTP/1.1\r\nHost: harness\r\nContent-Type: application/json\r\n"
            f"Content-Length: {len(data)}\r\nConnection: close\r\n\r\n").encode("ascii") + data


def parse_response(op: str, raw: bytes) -> dict:
    """응답 바이트 전체. ok 가 참인 본문을 돌려준다. 오류 봉투면 그 코드, 형이 틀리면 transport 의 CpCallError."""
    head, sep, body = raw.partition(b"\r\n\r\n")
    try:
        if not sep or not head.startswith(b"HTTP/1.1 "):
            raise ValueError("not an HTTP/1.1 response")
        reply = json.loads(body)
    except ValueError as exc:
        raise CpCallError(op, "transport") from exc
    if not isinstance(reply, dict) or reply.get("ok") is not True:
        code = reply.get("error") if isinstance(reply, dict) else None
        raise CpCallError(op, code if isinstance(code, str) else "transport")
    return reply


def client_tls() -> ssl.SSLContext:
    """하네스 자신의 서버에 붙는 클라이언트. 같은 프로세스의 서버라 인증서를 확인하지 않는다."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


async def cp_call(port: int, op: str, body: dict) -> dict:
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(HOST, port, ssl=client_tls(), server_hostname="harness"), CP_CALL_TIMEOUT_S)
    except (OSError, TimeoutError) as exc:
        raise CpCallError(op, "transport") from exc
    try:
        writer.write(build_request(op, body))
        await writer.drain()
        raw = await asyncio.wait_for(reader.read(), CP_CALL_TIMEOUT_S)  # 서버가 응답 뒤 닫는다
    except (OSError, TimeoutError) as exc:
        raise CpCallError(op, "transport") from exc
    finally:
        writer.close()
    return parse_response(op, raw)


# host_report 의 오류 가운데 다음 주기에 다시 부르는 것. control_plane.md 4.6 호스트의 오류 표와 같다.
REPORT_RETRY_CODES = frozenset({"rate_limited", "internal", "unavailable", "transport"})


class Fake:
    """관리 명령 하나가 만든 가짜 피어. 끝낼 때 close."""

    def __init__(self, endpoint: FakeEndpoint) -> None:
        self.endpoint = endpoint
        self.task: asyncio.Task | None = None  # 호스트의 host_report 주기 또는 플레이어의 get_peers 폴링

    def close(self) -> None:
        if self.task is not None:
            self.task.cancel()
        self.endpoint.close()
        peer = self.endpoint.peer
        hlog("fake.stopped", name=peer.name, role=peer.role, peer_id=peer.peer_id, port=peer.port)


# ---------------------------------------------------------------- AWS 격리와 테이블

def loopback_endpoint(url: str) -> str:
    """tests/conftest.py 의 같은 이름 함수와 같은 규칙. 루프백 http URL 만 받는다."""
    from urllib.parse import urlsplit

    if not isinstance(url, str) or not url.isascii() or any(ch.isspace() for ch in url):
        raise ValueError("endpoint has spaces or non-ascii")
    parts = urlsplit(url)
    if parts.scheme != "http":
        raise ValueError("http only")
    if parts.username is not None or parts.password is not None or parts.query or parts.fragment:
        raise ValueError("no userinfo, query or fragment")
    if parts.path not in ("", "/"):
        raise ValueError("no path")
    host = parts.hostname
    if host not in LOOPBACK_HOSTS:
        raise ValueError("not a loopback host")
    port = parts.port
    if port is None or port == 0:
        raise ValueError("port required")
    return f"http://[{host}]:{port}" if ":" in host else f"http://{host}:{port}"


def isolate_aws(tmpdir: str) -> None:
    """이 프로세스의 AWS 설정을 가짜 값으로 바꾼다. 실제 자격 증명과 프로파일을 읽지 않는다 (conftest 와 같은 목록)."""
    for name in list(os.environ):
        if name.upper().startswith("AWS_"):
            del os.environ[name]
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        os.environ.pop(name, None)
    cfg = Path(tmpdir) / "aws-config-empty"
    cred = Path(tmpdir) / "aws-credentials-empty"
    cfg.write_text("", encoding="ascii")
    cred.write_text("", encoding="ascii")
    os.environ.update({"AWS_CONFIG_FILE": str(cfg), "AWS_SHARED_CREDENTIALS_FILE": str(cred),
                       "AWS_ACCESS_KEY_ID": FAKE_KEY_ID, "AWS_SECRET_ACCESS_KEY": FAKE_SECRET,
                       "AWS_EC2_METADATA_DISABLED": "true", "NO_PROXY": "127.0.0.1,localhost,::1",
                       "no_proxy": "127.0.0.1,localhost,::1"})


def ddb_clients(endpoint: str):
    """(관리용, 서버용). 서버용은 배포와 같은 시간 제한과 시도 횟수다 (control_plane.md 7.6)."""
    import boto3.session
    from botocore.config import Config

    admin = boto3.session.Session().client(
        "dynamodb", region_name=FAKE_REGION, endpoint_url=endpoint,
        config=Config(proxies={}, connect_timeout=2, read_timeout=10, retries={"max_attempts": 5, "mode": "standard"}))
    server = boto3.session.Session().client(
        "dynamodb", region_name=FAKE_REGION, endpoint_url=endpoint,
        config=Config(proxies={}, connect_timeout=DDB_CONNECT_TIMEOUT_S, read_timeout=DDB_READ_TIMEOUT_S,
                      retries={"mode": "standard", "total_max_attempts": DDB_MAX_ATTEMPTS}))
    return admin, server


def create_table(admin, table: str) -> None:
    """테이블과 TTL. 테이블을 만든 뒤 TTL 설정이 실패하면 그 테이블을 지우고 예외를 그대로 올린다.

    지우기마저 실패하면 hlog 로 알리고 원래 예외를 올린다. 테이블 이름은 줄에 실린다(비밀이 아니다)."""
    admin.create_table(
        TableName=table,
        KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}, {"AttributeName": "sk", "KeyType": "RANGE"}],
        AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"},
                              {"AttributeName": "sk", "AttributeType": "S"}],
        ProvisionedThroughput={"ReadCapacityUnits": 25, "WriteCapacityUnits": 25})
    try:
        admin.update_time_to_live(TableName=table, TimeToLiveSpecification={"Enabled": True, "AttributeName": "ttl"})
    except BaseException:
        try:
            admin.delete_table(TableName=table)
            hlog("table.deleted", table=table)
        except Exception as exc:
            hlog("error", reason="table_delete_failed", table=table, exc=type(exc).__name__)
        raise


def _error_code(exc: BaseException) -> str | None:
    """botocore ClientError 의 오류 코드. 아니면 None."""
    response = getattr(exc, "response", None)
    if isinstance(response, dict):
        return response.get("Error", {}).get("Code")
    return None


class TableCleanup:
    """테이블을 한 번만 지운다. amain 의 finally 와 main 의 finally 가 둘 다 부른다. 먼저 부른 쪽이 지운다.

    amain 의 finally 에서 지우는 것은 asyncio.run 이 실행기 스레드를 기다리는 동안 막혀도 테이블이 먼저
    사라지게 하려는 것이다. 성공하면 True."""

    def __init__(self, admin, table: str) -> None:
        self.admin = admin
        self.table = table
        self._lock = threading.Lock()
        self.done: bool | None = None  # None 이면 아직 시도하지 않았다

    def __call__(self) -> bool:
        with self._lock:
            if self.done is None:
                try:
                    self.admin.delete_table(TableName=self.table)
                    hlog("table.deleted", table=self.table)
                    self.done = True
                except Exception as exc:  # 정리 실패는 알리고 끝낸다
                    if _error_code(exc) == "ResourceNotFoundException":  # 만들어지기 전에 멈췄다
                        hlog("table.absent", table=self.table)
                        self.done = True
                        return True
                    hlog("error", reason="table_delete_failed", table=self.table, exc=type(exc).__name__)
                    self.done = False
            return self.done


def sk_kind(sk: str) -> str:
    if sk == "ROOM":
        return "ROOM"
    if sk == "NONCE":
        return "NONCE"
    for prefix in ("PEER", "VIP", "NAME", "PAIR"):
        if sk.startswith(prefix + "#"):
            return prefix
    return "OTHER"


# ---------------------------------------------------------------- 표준 입력 EOF

class StdinWatch:
    """--exit-on-stdin-eof. 표준 입력이 닫히면 closed 를 켜고 걸어 둔 함수를 부른다. 기동 초기에 시작한다.

    테이블을 만드는 중(boto3 호출 중)에 닫혀도 그 호출이 끝난 뒤 _run 이 closed 를 보고 정리한다."""

    def __init__(self) -> None:
        self.closed = threading.Event()
        self._lock = threading.Lock()
        self._callback = None

    def start(self) -> None:
        threading.Thread(target=self._watch, name="stdin-eof", daemon=True).start()

    def _watch(self) -> None:
        try:
            while sys.stdin.buffer.read(4096):
                pass
        except (OSError, ValueError):
            pass
        with self._lock:
            self.closed.set()
            callback = self._callback
        if callback is not None:
            callback()

    def on_close(self, callback) -> None:
        with self._lock:
            self._callback = callback
            fire = self.closed.is_set()
        if fire:
            callback()


_STDIN = StdinWatch()


# ---------------------------------------------------------------- 하네스 본체

class Harness:
    def __init__(self, admin_client, store, service, server, inj: Injections, rate_clock: RateClock) -> None:
        self.admin_client = admin_client
        self.store = store
        self.service = service
        self.server = server
        self.inj = inj
        self.rate_clock = rate_clock
        self.cp_port = 0
        self.stop: asyncio.Event | None = None
        # 멈출 때 켠다. 지연 주입은 이것을 기다리며 잔다. 깨지 않으면 asyncio.run 이 기본 실행기의 스레드를
        # 기다리느라 최대 MAX_DELAY_MS 동안 끝나지 않는다.
        self.stopping = threading.Event()
        self.fakes: list[Fake] = []

    # dispatch 를 감싼다. 스레드 풀에서 돈다.
    #
    # error 의 when=before 는 저장소에 닿기 전에 그 코드로 답한다. when=after 는 진짜 dispatch 가 성공한 뒤에만
    # 걸리고 그 응답을 그 코드로 바꾼다. 쓰기가 있었으면 커밋 뒤 실패이고, 멱등 재생(같은 nonce)이었으면 재생 뒤
    # 실패다. store 의 after_commit 은 쓰기가 있어야 걸리므로 재생에는 걸리지 않는다. 둘을 이어 쓰면 첫 시도는
    # 커밋 뒤, 둘째 시도는 재생 뒤에 실패하게 만들 수 있다.
    def dispatch(self, req):
        op = req.op if isinstance(req.op, str) else "-"
        delay = self.inj.take("delay", op)
        error = self.inj.take("error", op, when="before")
        if delay is not None and delay["when"] == "before":
            hlog("inject", kind="delay", op=op, ms=delay["ms"], when="before")
            self.stopping.wait(delay["ms"] / 1000)
        try:
            if error is not None:
                hlog("inject", kind="error", op=op, code=error["code"], when="before")
                raise OpError(error["code"], "harness injection")
            result = self.service.dispatch(req)
            if op in ("create_room", "join_room"):
                hlog("issued", op=op, peer_id=result.get("peer_id"), virtual_ip=result.get("virtual_ip"))
            late = self.inj.take("error", op, when="after")
            if late is not None:
                hlog("inject", kind="error", op=op, code=late["code"], when="after")
                raise OpError(late["code"], "harness injection")
            return result
        finally:
            if delay is not None and delay["when"] == "after":
                hlog("inject", kind="delay", op=op, ms=delay["ms"], when="after")
                self.stopping.wait(delay["ms"] / 1000)

    # Store 의 쓰기 주입점.
    def on_write(self, phase: str, label: str, sk: str) -> None:
        if phase != "after":
            return
        rule = self.inj.take("after_commit", label)
        if rule is not None:
            hlog("inject", kind="after_commit", label=label, sk=sk)
            raise OpError("internal", "harness after-commit injection")

    # Server.on_connection 을 감싼다.
    async def on_connection(self, reader, writer, *, _orig) -> None:
        rule = self.inj.take("hold", "*")
        kind = "hold"
        if rule is None:
            rule = self.inj.take("drop", "*")
            kind = "drop"
        if rule is None:
            await _orig(reader, writer)
            return
        from controlplane.server import Closed, TLSFailed, read_request

        async def handshake_and_read():
            await self.server.start_tls(writer)  # 진짜 서버처럼 TLS 를 세운 뒤 요청을 읽는다 (3.6)
            return await read_request(reader)

        op = "-"
        try:
            try:
                req = await asyncio.wait_for(handshake_and_read(), SERVER_READ_TIMEOUT_S)
                op = req.op
            except (OpError, Closed, TLSFailed, TimeoutError, OSError):
                pass
            hlog("held" if kind == "hold" else "dropped", op=op)
            if kind == "hold":
                try:
                    await asyncio.wait_for(reader.read(), HOLD_MAX_S)  # 상대가 닫을 때까지
                except (TimeoutError, OSError):
                    pass
        finally:
            writer.transport.abort() if kind == "drop" else writer.close()

    # ------------------------------------------------------------ 관리 명령

    async def handle_admin(self, verb: str, args: dict) -> dict:
        inj = self.inj
        if verb == "ping":
            return {"ok": True, "cp_port": self.cp_port}
        if verb == "delay":
            return {"ok": True, "rule": inj.add("delay", args["op"], args["count"], ms=args["ms"], when=args["when"])}
        if verb == "error":
            return {"ok": True, "rule": inj.add("error", args["op"], args["count"], code=args["code"],
                                                when=args["when"])}
        if verb == "after_commit":
            return {"ok": True, "rule": inj.add("after_commit", args["label"], args["count"])}
        if verb in ("hold", "drop"):
            return {"ok": True, "rule": inj.add(verb, "*", args["count"])}
        if verb == "clock":
            if abs(args["offset_ms"]) > MAX_OFFSET_MS:
                raise ValueError("offset too large")
            inj.offset_ms = args["offset_ms"]
            hlog("clock", offset_ms=inj.offset_ms)
            return {"ok": True, "offset_ms": inj.offset_ms}
        if verb == "rate_freeze":
            self.rate_clock.freeze()
            hlog("rate", action="freeze")
            return {"ok": True}
        if verb == "rate_thaw":
            self.rate_clock.thaw()
            hlog("rate", action="thaw")
            return {"ok": True}
        if verb == "rate_advance":
            self.rate_clock.advance(args["s"])
            hlog("rate", action="advance", s=args["s"])
            return {"ok": True}
        if verb == "rate_reset":
            self.reset_rate()
            hlog("rate", action="reset")
            return {"ok": True}
        if verb == "rate":
            return {"ok": True, "frozen": self.rate_clock.frozen, "tokens": self.server.rate.peek(HOST)}
        if verb == "burn":
            if not 1 <= args["n"] <= MAX_BURN:
                raise ValueError("n must be 1..50")
            return {"ok": True, "statuses": await self.burn(args["n"])}
        if verb == "count":
            return {"ok": True, "items": await asyncio.to_thread(self.count_items)}
        if verb == "room":
            room_id = ids.normalize_room_id(args["id"])
            return {"ok": True, **(await asyncio.to_thread(self.room_items, room_id))}
        if verb == "pending":
            return {"ok": True, "rules": inj.pending(), "fired": dict(inj.fired), "offset_ms": inj.offset_ms,
                    "rate_frozen": self.rate_clock.frozen}
        if verb == "clear":
            inj.clear()
            self.rate_clock.thaw()
            self.reset_rate()
            self.stop_fakes()
            hlog("clear")
            return {"ok": True}
        if verb == "fake_host":
            return await self.start_fake("host", args["name"], args["mode"])
        if verb == "fake_player":
            return await self.start_fake("player", args["name"], args["mode"], room=args["room"])
        if verb == "fake_clear":
            return {"ok": True, "stopped": self.stop_fakes()}
        if verb == "quit":
            self.stop.set()
            return {"ok": True}
        raise ValueError("unknown command")

    # ------------------------------------------------------------ 가짜 피어

    async def start_fake(self, role: str, name: str, mode: str, room: str | None = None) -> dict:
        """소켓을 묶고, 하네스 자신의 제어 서버에 참가와 후보 등록을 진짜 HTTP 로 보낸 뒤 수신 스레드를 띄운다.

        참가마다 키 쌍을 새로 만들고 공개키를 후보 등록에 싣는다. 호스트면 host_report 주기 작업, 플레이어면
        get_peers 폴링 작업도 띄운다. 둘 다 상대의 공개키를 가짜 피어에 넣는다. 관리 응답에는 room 이 실린다.
        하네스 로그 줄에는 싣지 않는다."""
        if mode not in FAKE_MODES:
            raise ValueError("mode must be one of " + ", ".join(FAKE_MODES))
        if len(self.fakes) >= MAX_FAKES:
            raise ValueError(f"at most {MAX_FAKES} fake peers")
        ip = lan_ipv4()
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.bind(("0.0.0.0", 0))
            port = sock.getsockname()[1]
            nonce = secrets.token_hex(16)
            if role == "host":
                issued = await cp_call(self.cp_port, "create_room", {"client_nonce": nonce, "name": name})
            else:
                issued = await cp_call(self.cp_port, "join_room", {"room_id": room, "client_nonce": nonce,
                                                                   "name": name})
            creds = {"room_id": issued["room_id"], "peer_id": issued["peer_id"], "peer_token": issued["peer_token"]}
            secret, public = tunnel_crypto.generate_key_pair()
            await cp_call(self.cp_port, "register_candidate",
                          {**creds, "candidates": [{"ip": ip, "port": port, "kind": "local"}],
                           "public_key": public.hex()})
            peer = FakePeer(name, role, mode, issued["peer_id"], issued["virtual_ip"], port, secret)
        except BaseException:
            sock.close()
            raise
        fake = Fake(FakeEndpoint(peer, sock))
        fake.endpoint.start()
        self.fakes.append(fake)
        hlog("fake.started", role=role, mode=mode, name=name, peer_id=peer.peer_id,
             virtual_ip=issued["virtual_ip"], port=port)
        reply = {"ok": True, "peer_id": peer.peer_id, "port": port, "ip": ip, "virtual_ip": issued["virtual_ip"]}
        if role == "host":
            fake.task = asyncio.create_task(self.fake_report(peer, creds))
            reply["room"] = creds["room_id"]
        else:
            fake.task = asyncio.create_task(self.fake_peers(peer, creds))
        return reply

    async def fake_report(self, peer: FakePeer, creds: dict) -> None:
        """control_plane.md 8.4 의 7번 호스트 쪽. 응답의 ready:false 상대를 다음 호출의 confirm 에 넣는다.

        모든 참가 요청을 바로 수락하는 사람 대신이다(4.6 수락과 거절). 가짜 호스트에 붙는 시험은 수락을 보지 않는다.
        """
        confirm: list[int] = []
        while True:
            try:
                reply = await cp_call(self.cp_port, "host_report", {**creds, "confirm": confirm})
            except CpCallError as exc:
                hlog("fake.report", name=peer.name, peer_id=peer.peer_id, result=exc.code)
                if exc.code not in REPORT_RETRY_CODES:
                    hlog("fake.report_stopped", name=peer.name, peer_id=peer.peer_id)
                    return
            else:
                confirm = [p["peer_id"] for p in reply["peers"] if not p["ready"]]
                for p in reply["peers"]:
                    if p["ready"]:
                        peer.learn_key(p["peer_id"], p.get("public_key"))
                hlog("fake.report", name=peer.name, peer_id=peer.peer_id, result="ok",
                     confirmed=",".join(str(i) for i in reply["confirmed"]),
                     waiting=",".join(str(i) for i in confirm))
            await asyncio.sleep(HOST_REPORT_OPEN_S)

    async def fake_peers(self, peer: FakePeer, creds: dict) -> None:
        """가짜 플레이어. get_peers 를 PEERS_POLL_S 마다 불러 ready 가 참인 호스트의 공개키를 얻으면 멈춘다.

        오류는 host_report 와 같은 표로 다룬다. 성공 응답은 줄을 내지 않는다(PEERS_POLL_S 마다라 많다). 얻으면 fake.key 줄이다."""
        while True:
            try:
                reply = await cp_call(self.cp_port, "get_peers", creds)
            except CpCallError as exc:
                hlog("fake.peers", name=peer.name, peer_id=peer.peer_id, result=exc.code)
                if exc.code not in REPORT_RETRY_CODES:
                    hlog("fake.peers_stopped", name=peer.name, peer_id=peer.peer_id)
                    return
            else:
                for p in reply["peers"]:
                    if p["ready"]:
                        peer.learn_key(p["peer_id"], p.get("public_key"))
                if any(p["peer_id"] in peer.keys for p in reply["peers"]):
                    return
            await asyncio.sleep(PEERS_POLL_S)

    def stop_fakes(self) -> int:
        fakes, self.fakes = self.fakes, []
        for fake in fakes:
            fake.close()
        return len(fakes)

    def reset_rate(self) -> None:
        from controlplane.server import RateTable

        self.server.rate = RateTable(clock=self.rate_clock, counters=self.server.counters)

    async def burn(self, n: int) -> list[int]:
        """없는 방 join_room 을 n 번 보낸다. 출발지는 127.0.0.1 이다 (6.4 속도 제한의 출발지)."""
        statuses = []
        for _ in range(n):
            while True:
                room_id = ids.new_room_id()
                if await asyncio.to_thread(self.store.get_room, room_id) is None:
                    break
            # name 은 2.7 형식이어야 한다. 형식 오류는 room_not_found 전에 bad_request 로 끝나 예산을 쓰지 않는다 (7.3).
            body = json.dumps({"room_id": room_id, "client_nonce": secrets.token_hex(16),
                               "name": "burn"}).encode("ascii")
            reader, writer = await asyncio.open_connection(HOST, self.cp_port, ssl=client_tls(),
                                                           server_hostname="harness")
            try:
                writer.write(b"POST /v1/join_room HTTP/1.1\r\nHost: harness\r\nContent-Type: application/json\r\n"
                             b"Content-Length: " + str(len(body)).encode("ascii") + b"\r\nConnection: close\r\n\r\n"
                             + body)
                await writer.drain()
                head = await asyncio.wait_for(reader.readuntil(b"\r\n"), 10)
                statuses.append(int(head.split(b" ")[1]))
            finally:
                writer.close()
        return statuses

    def count_items(self) -> dict:
        counts: Counter = Counter()
        start = None
        while True:
            kwargs = {"TableName": self.store.table, "ConsistentRead": True, "ProjectionExpression": "sk"}
            if start is not None:
                kwargs["ExclusiveStartKey"] = start
            resp = self.admin_client.scan(**kwargs)
            for item in resp.get("Items", []):
                counts[sk_kind(item["sk"]["S"])] += 1
            start = resp.get("LastEvaluatedKey")
            if not start:
                break
        return {k: counts.get(k, 0) for k in ("ROOM", "PEER", "VIP", "NAME", "PAIR", "NONCE", "OTHER")}

    def room_items(self, room_id: str) -> dict:
        from boto3.dynamodb.types import TypeDeserializer

        de = TypeDeserializer()
        items = []
        start = None
        while True:
            kwargs = {"TableName": self.store.table, "ConsistentRead": True,
                      "KeyConditionExpression": "pk = :pk", "ExpressionAttributeValues": {":pk": {"S": room_id}}}
            if start is not None:
                kwargs["ExclusiveStartKey"] = start
            resp = self.admin_client.query(**kwargs)
            items += [{k: de.deserialize(v) for k, v in it.items()} for it in resp.get("Items", [])]
            start = resp.get("LastEvaluatedKey")
            if not start:
                break
        peers, vips, pairs, room = [], [], 0, None
        for it in items:
            kind = sk_kind(it["sk"])
            if kind == "ROOM":
                room = {"host_peer_id": int(it["host_peer_id"]), "expires_at_ms": int(it["expires_at_ms"])}
            elif kind == "PEER":
                # name 은 lobby-check 의 표시 이름 확인이 읽는다 (roadmap.md Phase 4 "로비 명령 name"). 없으면 None.
                peers.append({"peer_id": int(it["peer_id"]), "virtual_ip": it["virtual_ip"],
                              "name": it.get("name"), "candidates": len(it.get("candidates", []))})
            elif kind == "VIP":
                vips.append({"virtual_ip": it["sk"][4:], "peer_id": int(it["peer_id"])})
            elif kind == "PAIR":
                pairs += 1
        return {"room": room, "peers": peers, "vips": vips, "pairs": pairs}

    async def admin_connection(self, reader, writer) -> None:
        try:
            while True:
                line = await reader.readline()
                if not line:
                    break
                try:
                    text = line.decode("ascii").strip()
                    verb, args = parse_command(text)
                    reply = await self.handle_admin(verb, args)
                    hlog("admin", verb=verb, ok="true")
                except (ValueError, OpError, UnicodeDecodeError) as exc:
                    reply = {"ok": False, "error": type(exc).__name__ + ": " + str(exc)}
                    hlog("admin", verb="-", ok="false")
                except Exception as exc:  # 관리 연결 하나의 실패가 하네스를 죽이지 않는다
                    reply = {"ok": False, "error": type(exc).__name__}
                    hlog("admin", verb="-", ok="false")
                writer.write(json.dumps(reply, separators=(",", ":"), ensure_ascii=True).encode("ascii") + b"\n")
                await writer.drain()
        except OSError:
            pass
        finally:
            writer.close()


async def amain(args, admin_client, server_client, table: str, cleanup=None) -> None:
    from controlplane.__main__ import install_stop_signals
    from controlplane.ops import Service
    from controlplane.server import Server, tls_context
    from controlplane.store import Store

    inj = Injections()
    rate_clock = RateClock()
    holder: dict = {}

    store = Store(table, server_client, on_write=lambda p, l, s: holder["h"].on_write(p, l, s))
    service = Service(store, now_ms=lambda: cp_clock.now_wall_ms() + inj.offset_ms)
    server = Server(lambda req: holder["h"].dispatch(req), service_counters=service.counters,
                    ssl_context=tls_context(str(TLS_DIR / "cert.pem"), str(TLS_DIR / "key.pem")))
    h = Harness(admin_client, store, service, server, inj, rate_clock)
    holder["h"] = h
    h.reset_rate()
    orig = server.on_connection
    server.on_connection = lambda r, w: h.on_connection(r, w, _orig=orig)  # 인스턴스 속성. serve 가 이것을 쓴다

    loop = asyncio.get_running_loop()
    stop = asyncio.Event()
    h.stop = stop
    restore = install_stop_signals(loop, stop)
    _STDIN.on_close(lambda: loop.call_soon_threadsafe(stop.set))

    ready = loop.create_future()
    serve_task = asyncio.create_task(server.serve(HOST, args.port, stop, on_ready=ready.set_result))
    admin_srv = None
    stun = []
    try:
        done, _ = await asyncio.wait({serve_task, ready}, return_when=asyncio.FIRST_COMPLETED)
        if serve_task in done:
            serve_task.result()  # bind 실패 등. 그대로 올린다
        h.cp_port = ready.result()
        admin_srv = await asyncio.start_server(h.admin_connection, HOST, args.admin_port)
        admin_port = admin_srv.sockets[0].getsockname()[1]
        for _ in range(args.stun):
            transport, proto = await loop.create_datagram_endpoint(lambda: StunResponder(args.stun_mapped_ip),
                                                                   local_addr=(HOST, 0))
            stun.append((transport, proto))
        hlog("ready", cp_port=h.cp_port, admin_port=admin_port,
             stun_ports=",".join(str(p.port) for _, p in stun) or "-", table=table, mapped_ip=args.stun_mapped_ip)
        await serve_task
    finally:
        stop.set()
        h.stopping.set()  # 지연 주입으로 자는 dispatch 스레드를 깨운다
        h.stop_fakes()
        restore()
        if cleanup is not None:
            cleanup()  # 실행기 종료를 기다리기 전에 지운다. 블로킹이지만 끝나는 중이다
        if admin_srv is not None:
            admin_srv.close()
        for transport, _ in stun:
            transport.close()
        if not serve_task.done():
            serve_task.cancel()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sangtachi control-plane test harness (loopback only)")
    parser.add_argument("--ddb", default=DEFAULT_DDB, help="DynamoDB local URL. loopback only")
    parser.add_argument("--port", type=int, default=0, help="control-plane port on 127.0.0.1. 0 = OS chooses")
    parser.add_argument("--admin-port", type=int, default=0, help="admin port on 127.0.0.1. 0 = OS chooses")
    parser.add_argument("--stun", type=int, default=2, help="number of local STUN responders (0..4)")
    parser.add_argument("--stun-mapped-ip", default=DEFAULT_MAPPED_IP,
                        help="address the STUN responders report as mapped (documentation ranges or 127.0.0.1)")
    parser.add_argument("--exit-on-stdin-eof", action="store_true", help="stop when standard input closes")
    args = parser.parse_args(argv)
    for name in ("port", "admin_port"):
        if not 0 <= getattr(args, name) <= 65535:
            print(f"harness: --{name.replace('_', '-')} must be 0..65535", file=sys.stderr)
            return EXIT_USAGE
    if not 0 <= args.stun <= 4:
        print("harness: --stun must be 0..4", file=sys.stderr)
        return EXIT_USAGE
    try:
        check_mapped_ip(args.stun_mapped_ip)
    except ValueError as exc:
        print(f"harness: --stun-mapped-ip rejected: {exc}", file=sys.stderr)
        return EXIT_USAGE
    try:
        endpoint = loopback_endpoint(args.ddb)
    except ValueError as exc:
        print(f"harness: --ddb rejected: {exc}", file=sys.stderr)
        return EXIT_USAGE

    if args.exit_on_stdin_eof:
        _STDIN.start()
    tmp = tempfile.mkdtemp(prefix="cp-harness-")
    try:
        return _run(args, endpoint, tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _run(args, endpoint: str, tmp: str) -> int:
    """테이블을 만들고 서버를 돌린 뒤 지운다. 부르는 쪽이 tmp 를 지운다.

    테이블 생성 호출부터 끝까지가 한 try 안이다. 생성 호출 중이나 직후에 Ctrl+C 가 와도 finally 가 지운다.
    그때 테이블이 아직 없으면 TableCleanup 이 ResourceNotFoundException 을 "없음" 으로 받는다. DynamoDB 에
    닿지 않아 만들지 못한 경로만 지우기를 건너뛴다."""
    isolate_aws(tmp)
    log.set_sink(_write_line)
    from botocore.exceptions import BotoCoreError, ClientError

    admin_client, server_client = ddb_clients(endpoint)
    table = "cp-harness-" + uuid.uuid4().hex
    cleanup = TableCleanup(admin_client, table)
    unreachable = False
    rc = 0
    try:
        try:
            create_table(admin_client, table)
        except (BotoCoreError, ClientError) as exc:
            unreachable = True
            hlog("error", reason="ddb_unreachable", endpoint=endpoint, exc=type(exc).__name__)
            print(f"harness: DynamoDB local is not reachable at {endpoint} or refused the table setup "
                  f"({type(exc).__name__}).", file=sys.stderr)
            print(f"harness: start it with: {DOCKER_CMD}", file=sys.stderr)
            return EXIT_NO_DDB
        if _STDIN.closed.is_set():  # 테이블을 만드는 동안 부른 쪽이 끝났다
            return 0
        asyncio.run(amain(args, admin_client, server_client, table, cleanup))
    except KeyboardInterrupt:
        rc = 130
    except Exception as exc:
        hlog("error", reason="crashed", exc=type(exc).__name__)
        rc = 1
    finally:
        if not unreachable and not cleanup():
            rc = rc or 1
    return rc


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)  # 지연 주입으로 자고 있는 dispatch 스레드를 기다리지 않는다
