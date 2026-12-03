"""배포한 제어 서버에 연산 다섯을 실제로 돌린다. roadmap.md Phase 3 검증의 "배포" 묶음 가운데
연산이 권한 오류 없이 도는지와 연산별 지연을 본다.

    python tools/cp-deploy/verify.py --host 203.0.113.10 --pin sha256//... [--players 4] [--concurrent]
    python tools/cp-deploy/verify.py --target tm --host 203.0.113.10 --pin sha256//... [--tm-load SECONDS] [--tm-rate R]
    python3 verify.py --target tm --host 127.0.0.1 --pin sha256//... --tm-load SECONDS --tm-rate R --tm-sources N   (인스턴스 안)

--pin 은 deploy.py 가 낸 고정값이다. 연결마다 서버 인증서가 그 값인지 확인한 뒤에만 요청을 보낸다(control_plane.md 3.6).

방 하나를 만들고 플레이어를 넣고 후보를 등록하고 호스트가 확인한 뒤 플레이어를 회수한다. 실제 테이블에
항목이 생기며 방이 만료되면 TTL 이 지운다(control_plane.md 6.5). 방 코드와 토큰은 출력하지 않는다.
"""

from __future__ import annotations

import argparse
import itertools
import json
import re
import secrets
import statistics
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from deploy import DeployError, PORT, TARGETS, check_host, post, smoke_tm  # noqa: E402

_PIN = re.compile(r"sha256//[A-Za-z0-9+/]{43}=")  # control_plane.md 3.6 고정값. SHA-256 32바이트의 base64

TIMES: dict[str, list[float]] = {}
RETRIES: list[int] = []
_LOCK = threading.Lock()


_RUN_TAG = secrets.token_hex(3)


def public_key() -> str:
    """register_candidate 의 public_key. 형식만 맞으면 된다(control_plane.md 4.4). 이 도구는 터널을 열지 않는다."""
    return secrets.token_hex(32)
_NAMES = itertools.count()


def _name() -> str:
    """create_room 과 join_room 의 표시 이름 (control_plane.md 2.7). 실행마다 다른 꼬리표에 순번을 붙여 방 안에서 겹치지
    않는다. 재시도는 같은 본문을 다시 보내므로 이름도 같다. 16자 이하, [0-9a-z]."""
    with _LOCK:
        return f"v{_RUN_TAG}{next(_NAMES)}"


PIN = ""  # main 이 --pin 으로 정한다


def call(host: str, op: str, body: dict) -> dict:
    """연산 하나. 왕복 시간에는 연결과 TLS 핸드셰이크가 든다. 클라이언트도 요청마다 연결을 연다(control_plane.md 3.3)."""
    t0 = time.perf_counter()
    resp = post(host, PORT, f"/v1/{op}", json.dumps(body).encode(), PIN, timeout=10)
    ms = (time.perf_counter() - t0) * 1000
    with _LOCK:
        TIMES.setdefault(op, []).append(ms)
    return resp


def must(resp: dict, what: str) -> dict:
    if not resp.get("ok"):
        raise DeployError(f"{what}: {resp.get('error')}")
    return resp


def flow(host: str, players: int, concurrent: bool, retry: bool) -> list[str]:
    notes = []
    h = must(call(host, "create_room", {"client_nonce": secrets.token_hex(16), "name": _name()}), "create_room")
    room = h["room_id"]
    auth_h = {"room_id": room, "peer_id": h["peer_id"], "peer_token": h["peer_token"]}
    notes.append(f"create_room virtual_ip={h['virtual_ip']}")

    joined: list[dict] = []
    errors: list[str] = []

    def join() -> None:
        try:
            join_once()
        except Exception as exc:  # 스레드 안의 예외는 main 으로 올라가지 않는다. 모아서 판정한다
            with _LOCK:
                errors.append(f"exception:{type(exc).__name__}")

    def join_once() -> None:
        # control_plane.md 8.3: 일시 오류(internal, unavailable)면 같은 nonce 로 1초 간격, 총 3회.
        body = {"room_id": room, "client_nonce": secrets.token_hex(16), "name": _name()}
        for attempt in range(3 if retry else 1):
            r = call(host, "join_room", body)
            if r.get("ok") or r.get("error") not in ("internal", "unavailable"):
                break
            with _LOCK:
                RETRIES.append(attempt + 1)
            time.sleep(1)
        with _LOCK:
            (joined.append(r) if r.get("ok") else errors.append(r.get("error", "?")))

    if concurrent:
        threads = [threading.Thread(target=join) for _ in range(players)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    else:
        for _ in range(players):
            join()
    vips = sorted(p["virtual_ip"] for p in joined)
    notes.append(f"join_room x{players} ok={len(joined)} errors={errors} vips={vips}")
    if len(set(vips)) != len(vips):
        raise DeployError("가상 IP 가 겹쳤다")
    # 참가 실패를 허용하는 것은 재시도 없는 동시 참가(충돌을 일부러 보는 실험) 하나다. 그때도 internal 만이다.
    experiment = concurrent and not retry
    if errors and not (experiment and all(e == "internal" for e in errors)):
        raise DeployError(f"참가 실패: {errors}")
    if not joined:
        raise DeployError("참가한 플레이어가 없다")

    must(call(host, "register_candidate", {**auth_h, "public_key": public_key(), "candidates": [
        {"ip": "198.51.100.9", "port": 40000, "kind": "reflexive"}]}), "register_candidate host")
    for i, p in enumerate(joined):
        must(call(host, "register_candidate", {"room_id": room, "peer_id": p["peer_id"], "peer_token": p["peer_token"],
                                               "public_key": public_key(), "candidates": [{"ip": "203.0.113.7", "port": 51000 + i,
                                                               "kind": "reflexive"}]}), "register_candidate")
    for p in joined:
        r = must(call(host, "get_peers", {"room_id": room, "peer_id": p["peer_id"], "peer_token": p["peer_token"]}),
                 "get_peers before")
        if r["ready"]:
            raise DeployError("확인 전인데 ready 다")
    r = must(call(host, "host_report", {**auth_h, "confirm": [p["peer_id"] for p in joined]}), "host_report confirm")
    notes.append(f"host_report confirmed={len(r['confirmed'])} expires_in_s={r['expires_in_s']}")
    for p in joined:
        r = must(call(host, "get_peers", {"room_id": room, "peer_id": p["peer_id"], "peer_token": p["peer_token"]}),
                 "get_peers after")
        if not r["ready"]:
            raise DeployError("확인 뒤인데 ready 가 아니다")
    ids = sorted(p["peer_id"] for p in joined)
    r = must(call(host, "host_report", {**auth_h, "departed": ids}), "host_report departed")
    if sorted(r["released"]) != ids or r["peers"]:
        raise DeployError("회수가 참가한 플레이어 전부를 지우지 않았다")
    notes.append(f"host_report released={len(r['released'])} peers_left={len(r['peers'])}")
    return notes


def soak(host: str, seconds: int) -> list[str]:
    """roadmap.md Phase 3 검증의 용량 확인용 부하. 방 하나에 플레이어 넷이 들어와 확인 전까지 0.5초마다
    get_peers 를 부르고(protocol.md 11장), 호스트는 5초마다 host_report 를 부른다(4.6). 확인은 하지
    않고 seconds 동안 그 상태를 유지한 뒤 플레이어를 회수한다. 폴링이 가장 무거운 구간을 오래 만든다.
    """
    h = must(call(host, "create_room", {"client_nonce": secrets.token_hex(16), "name": _name()}), "create_room")
    room = h["room_id"]
    auth_h = {"room_id": room, "peer_id": h["peer_id"], "peer_token": h["peer_token"]}
    players = [must(call(host, "join_room", {"room_id": room, "client_nonce": secrets.token_hex(16), "name": _name()}), "join_room")
               for _ in range(4)]
    for i, p in enumerate(players):
        must(call(host, "register_candidate", {"room_id": room, "peer_id": p["peer_id"], "peer_token": p["peer_token"],
                                               "public_key": public_key(), "candidates": [{"ip": "203.0.113.7", "port": 51000 + i,
                                                               "kind": "reflexive"}]}), "register_candidate")
    stop = time.monotonic() + seconds
    start_utc = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    bad: list[str] = []
    polls = [0]

    def poll(p: dict) -> None:
        body = {"room_id": room, "peer_id": p["peer_id"], "peer_token": p["peer_token"]}
        try:
            while time.monotonic() < stop:
                r = call(host, "get_peers", body)
                with _LOCK:
                    polls[0] += 1
                    if not r.get("ok"):
                        bad.append(r.get("error", "?"))
                time.sleep(0.5)
        except Exception as exc:  # 스레드 예외는 main 으로 올라가지 않는다
            with _LOCK:
                bad.append(f"exception:{type(exc).__name__}")

    threads = [threading.Thread(target=poll, args=(p,)) for p in players]
    for t in threads:
        t.start()
    while time.monotonic() < stop:
        must(call(host, "host_report", auth_h), "host_report")
        time.sleep(5)
    for t in threads:
        t.join()
    ids = sorted(p["peer_id"] for p in players)
    r = must(call(host, "host_report", {**auth_h, "departed": ids}), "host_report departed")
    end_utc = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    if bad:
        raise DeployError(f"폴링 실패 {len(bad)}건: {sorted(set(bad))}")
    # 폴러 넷이 0.5초 간격으로 돌았다면 대략 seconds*2*4 번이다. 절반에 못 미치면 부하가 의도보다 작다.
    if polls[0] < seconds * 4:
        raise DeployError(f"폴링이 {polls[0]}번뿐이다. 의도한 부하가 아니다")
    if sorted(r["released"]) != ids or r["peers"]:
        raise DeployError("회수가 플레이어 전부를 지우지 않았다")
    return [f"soak {seconds}s polls={polls[0]} window UTC {start_utc} ~ {end_utc}"]


def load_record(instance_id: str, seq: int) -> dict:
    """텔레메트리 부하용 레코드 (architecture.md 6.3). 호스트의 interval 이고 방이 없고 시험 빌드다.
    CloudWatch 지표 어느 것에도 들지 않고(3.4 표의 room_known 조건) 분석에서도 room_known 이 null 이라 빠진다."""
    return {"v": 1, "kind": "interval", "instance_id": instance_id, "attempt": 1, "seq": seq, "role": "host",
            "room_id": None, "peer_id": None, "peer": None, "os": "linux", "ui": "console", "build_kind": "test",
            "interval_ms": 60000, "rtt_us": [], "rtt_overflow": 0, "jitter_us": None, "expected": 0, "accepted": 0,
            "bytes_out": 0, "bytes_in": 0}


LOOPBACK_HOST = "127.0.0.1"
MAX_SOURCES = 250


def loopback_sources(n: int) -> list[str]:
    """127.0.0.2 부터 n 개. 서버는 연결의 상대 IP 로 출발지를 가르므로 주소마다 예산이 따로다(3.4 입력 상한)."""
    return [f"127.0.0.{i}" for i in range(2, n + 2)]


def report(host: str, body: bytes, source: str | None) -> dict:
    """report 하나. source 가 있으면 그 주소에 bind 해 보낸다."""
    return post(host, TARGETS["tm"].port, "/v1/report", body, PIN, timeout=10, source=source)


def tm_load(host: str, seconds: int, rate: float, sources: int = 0) -> list[str]:
    """텔레메트리에 초당 rate 건을 seconds 동안 보낸다. 응답을 오류 코드별로 센다. 실제 테이블에 레코드가 남는다.

    한 출발지의 예산은 분당 54 다(3.4 입력 상한). 이 기기 하나로는 그 위가 rate_limited 로 끝난다. sources 가 있으면
    요청마다 루프백 출발지를 돌려 쓴다. 인스턴스 안에서 전체 상한까지 거는 방법이다(roadmap.md Phase 9 작업)."""
    instance_id = secrets.token_hex(16)
    rotation = itertools.cycle(loopback_sources(sources) if sources else [None])
    counts: dict[str, int] = {}
    start_utc = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    stop = time.monotonic() + seconds
    seq = 0
    while time.monotonic() < stop:
        t0 = time.monotonic()
        r = report(host, json.dumps(load_record(instance_id, seq)).encode(), next(rotation))
        key = "ok" if r.get("ok") else r.get("error", "?")
        counts[key] = counts.get(key, 0) + 1
        if r.get("ok"):
            seq += 1
        time.sleep(max(0.0, 1 / rate - (time.monotonic() - t0)))
    end_utc = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    bad = {k: n for k, n in counts.items() if k in ("internal", "?")}
    if bad:
        raise DeployError(f"텔레메트리 부하 중 실패: {bad}")
    return [f"tm load {seconds}s rate={rate}/s sources={sources or 1} {dict(sorted(counts.items()))} "
            f"window UTC {start_utc} ~ {end_utc}"]


def check_args(ns: argparse.Namespace) -> None:
    """--host 는 공인 주소다. --tm-sources 를 쓸 때만 인스턴스 안의 127.0.0.1 이다."""
    if not _PIN.fullmatch(ns.pin):
        raise DeployError("--pin 은 sha256//<base64 44자> 꼴이다")
    if ns.tm_sources:
        if ns.target != "tm" or not ns.tm_load:
            raise DeployError("--tm-sources 는 --target tm --tm-load 와 같이 쓴다")
        if not 1 <= ns.tm_sources <= MAX_SOURCES:
            raise DeployError(f"--tm-sources 는 1 이상 {MAX_SOURCES} 이하다")
        if ns.host != LOOPBACK_HOST:
            raise DeployError(f"--tm-sources 는 인스턴스 안에서 --host {LOOPBACK_HOST} 로 쓴다")
    else:
        check_host(ns.host)
    if ns.target == "tm" and not 0 < ns.tm_rate <= 50:
        raise DeployError("--tm-rate 는 0 보다 크고 50 이하다")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", required=True)
    ap.add_argument("--pin", required=True, help="서버 공개키 고정값 sha256//<base64>. deploy.py 가 낸다")
    ap.add_argument("--players", type=int, default=4, choices=range(1, 10))  # 1 ~ MAX_PEERS - 1
    ap.add_argument("--concurrent", action="store_true")
    ap.add_argument("--client-retry", action="store_true", help="8.3 의 클라이언트 재시도를 흉내 낸다")
    ap.add_argument("--soak", type=int, default=0, choices=range(0, 601), metavar="SECONDS",
                    help="용량 확인용 부하를 SECONDS 동안 만든다")
    ap.add_argument("--rounds", type=int, default=1, choices=range(1, 21))
    ap.add_argument("--target", choices=sorted(TARGETS), default="cp",
                    help="tm 이면 텔레메트리 서비스를 본다. 연기 시험과 --tm-load 만 돈다")
    ap.add_argument("--tm-load", type=int, default=0, choices=range(0, 601), metavar="SECONDS",
                    help="텔레메트리에 부하용 레코드를 SECONDS 동안 보낸다")
    ap.add_argument("--tm-rate", type=float, default=5.0, help="--tm-load 의 초당 요청 수")
    ap.add_argument("--tm-sources", type=int, default=0, metavar="N",
                    help="--tm-load 를 루프백 출발지 N 개로 보낸다. 인스턴스 안에서 --host 127.0.0.1 로 쓴다")
    ns = ap.parse_args(argv)
    global PIN
    try:
        check_args(ns)
        PIN = ns.pin
        if ns.target == "tm":
            print("tm smoke:", smoke_tm(ns.host, PIN))
            for line in tm_load(ns.host, ns.tm_load, ns.tm_rate, ns.tm_sources) if ns.tm_load else []:
                print(line)
            print("VERDICT: pass")
            return 0
        if ns.soak:
            for line in soak(ns.host, ns.soak):
                print(line)
        for i in range(0 if ns.soak else ns.rounds):
            for line in flow(ns.host, ns.players, ns.concurrent, ns.client_retry):
                print(f"[{i}] {line}")
    except DeployError as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 1
    for op, xs in sorted(TIMES.items()):
        xs = sorted(xs)
        p95 = xs[max(0, -(-len(xs) * 95 // 100) - 1)]
        print(f"latency {op}: n={len(xs)} median={statistics.median(xs):.0f}ms p95={p95:.0f}ms max={xs[-1]:.0f}ms")
    print(f"internal/unavailable 뒤 재시도 {len(RETRIES)}회")
    print("VERDICT: pass")
    return 0


if __name__ == "__main__":
    sys.exit(main())
