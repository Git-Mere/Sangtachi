"""실제 테이블 측정 (ADR 0044). EC2 인스턴스 안에서 돈다. 표준 라이브러리와 boto3 만 쓴다.

    python3 realtable.py --port 18000 --pin sha256//... --table <제어 평면 테이블> --region <리전> --players 15 [--rounds 10]

`--port` 는 같은 인스턴스의 루프백에 띄운 측정용 제어 서버(배포 릴리스를 복사해 `BIND_HOST` 를 바꾼 사본)다. 배포한 서버가 아니다.
사본은 인스턴스의 서버 키로 띄우므로 `--pin` 은 배포한 서버의 고정값과 같다. TLS 와 고정값 확인은 `tools/cp-deploy/deploy.py` 의
`post` 를 쓰므로 그 파일을 같은 폴더에 둔다.

1. 동시 참가. 방마다 플레이어 `--players` 명이 동시에(`--spread-s` 를 주면 그 시간 안의 무작위 시각에) `join_room` 한다. 일시 오류(internal, unavailable)면 같은
   `client_nonce` 로 1초 간격, 첫 시도를 포함해 총 3회다 (control_plane.md 8.3). 라운드마다 모두 들어왔는지 센다
2. 방 하나의 `Query` RCU. 꽉 찬 방(모두 후보를 등록하고 호스트가 확인)을 강한 일관성으로 읽고 소비 용량을 낸다.
   후보 수는 2개(지금 클라이언트)와 `MAX_CANDIDATES` 개(최악) 둘이다

라운드 사이에 `--pause-s` 를 쉰다. 쉬지 않으면 운영 테이블의 쓰기 버스트 용량을 다 써 스로틀이 난다.
방이 끝나면 플레이어를 `departed` 로 회수한다. 남은 방 항목은 방이 만료되면 TTL 이 지운다. 방 코드와 토큰은 내지 않는다.
"""

import argparse
import http.client
import json
import random
import secrets
import sys
import threading
import time

from deploy import post

ATTEMPTS = 3
TRANSIENT = ("internal", "unavailable", "transport")
PIN = ""  # main 이 --pin 으로 정한다. 이 모듈의 call 을 가져다 쓰는 스크립트는 직접 정한다


def retry_wait():
    """control_plane.md 8.3. 재시도마다 0.5~1초를 새로 뽑는다. 클라이언트와 같다."""
    time.sleep(random.uniform(0.5, 1.0))


def call(port, op, body):
    """응답 본문. 전송 오류는 클라이언트처럼 일시 오류 `transport` 로 돌려준다 (8.3). 고정값이 다르면 멈춘다."""
    try:
        return post("127.0.0.1", port, f"/v1/{op}", json.dumps(body).encode(), PIN, timeout=10)
    except (OSError, http.client.HTTPException):  # ssl.SSLError 도 OSError 다. 오류 응답의 본문을 읽다 끊긴 것도 여기다
        return {"ok": False, "error": "transport"}


def must(resp, what):
    if not resp.get("ok"):
        raise RuntimeError(f"{what}: {resp.get('error')}")
    return resp


def name(tag, i):
    return f"{tag}{i:02d}"[:16]  # control_plane.md 2.7. 16자 이하


def join_all(port, room, players, tag, spread_s=0.0):
    """동시 참가. spread_s 가 0 이면 모두 같은 순간에, 아니면 각자 0~spread_s 초 사이의 무작위 시각에 첫 시도를 한다.
    (참가한 응답들, 실패 코드들, 재시도 횟수들)."""
    joined, errors, retries, lock = [], [], [], threading.Lock()
    barrier = threading.Barrier(players)

    def one(i):
        body = {"room_id": room, "client_nonce": secrets.token_hex(16), "name": name(tag, i)}
        barrier.wait()
        if spread_s:
            time.sleep(random.uniform(0.0, spread_s))
        for attempt in range(ATTEMPTS):
            r = call(port, "join_room", body)
            if r.get("ok") or r.get("error") not in TRANSIENT:
                break
            if attempt + 1 < ATTEMPTS:
                retry_wait()
        with lock:
            retries.append(attempt)
            (joined if r.get("ok") else errors).append(r if r.get("ok") else r.get("error", "?"))

    threads = [threading.Thread(target=one, args=(i,)) for i in range(players)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return joined, errors, retries


def full_room(port, players, candidates, tag):
    host = must(call(port, "create_room", {"client_nonce": secrets.token_hex(16), "name": name(tag, 99)}), "create_room")
    room = host["room_id"]
    auth = {"room_id": room, "peer_id": host["peer_id"], "peer_token": host["peer_token"]}
    # 방을 채우는 것이 목적이라 한 명씩 들어온다. 동시 참가는 위 라운드가 잰다.
    joined = []
    for i in range(players):
        body = {"room_id": room, "client_nonce": secrets.token_hex(16), "name": name(tag, i)}
        for attempt in range(ATTEMPTS):
            r = call(port, "join_room", body)
            if r.get("ok") or r.get("error") not in TRANSIENT:
                break
            retry_wait()
        joined.append(must(r, "join_room"))

    def cands(base):
        return [{"ip": "203.0.113.7", "port": base + k, "kind": "reflexive"} for k in range(candidates)]
    must(call(port, "register_candidate", {**auth, "public_key": secrets.token_hex(32), "candidates": cands(40000)}),
         "register_candidate host")
    for i, p in enumerate(joined):
        must(call(port, "register_candidate", {"room_id": room, "peer_id": p["peer_id"], "peer_token": p["peer_token"],
                                               "public_key": secrets.token_hex(32),  # control_plane.md 4.4. 형식만 본다
                                               "candidates": cands(41000 + i * 10)}), "register_candidate")
    r = must(call(port, "host_report", {**auth, "confirm": [p["peer_id"] for p in joined]}), "host_report confirm")
    if len(r["confirmed"]) != len(joined):
        raise RuntimeError("not every player was confirmed")
    return room, auth, joined


def release(port, auth, joined):
    """회수. 실패해도 멈추지 않는다. 남은 피어는 방이 만료되면 TTL 이 지운다."""
    r = call(port, "host_report", {**auth, "departed": [p["peer_id"] for p in joined]})
    if not r.get("ok"):
        print(f"release failed: {r.get('error')}", flush=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--pin", required=True, help="서버 공개키 고정값 sha256//<base64>")
    ap.add_argument("--table", required=True)
    ap.add_argument("--region", required=True)
    ap.add_argument("--players", type=int, required=True)
    ap.add_argument("--rounds", type=int, default=10)
    ap.add_argument("--max-candidates", type=int, default=8)
    ap.add_argument("--skip-query", action="store_true", help="only the concurrent join")
    ap.add_argument("--spread-s", type=float, default=0.0,
                    help="each player's first attempt at a random time within this many seconds (ADR 0045). 0 = all at once (ADR 0044)")
    ap.add_argument("--pause-s", type=float, default=60.0,
                    help="pause between rounds. A 15-player round used about 580 WCU; the table refills 20 per second")
    a = ap.parse_args(argv)
    global PIN
    PIN = a.pin
    import boto3
    ddb = boto3.client("dynamodb", region_name=a.region)
    tag = "rt" + secrets.token_hex(2)
    print(f"start_utc={time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}", flush=True)

    ok_rounds = 0
    for rnd in range(a.rounds):
        host = must(call(a.port, "create_room", {"client_nonce": secrets.token_hex(16), "name": name(tag, 99)}),
                    "create_room")
        auth = {"room_id": host["room_id"], "peer_id": host["peer_id"], "peer_token": host["peer_token"]}
        joined, errors, retries = join_all(a.port, host["room_id"], a.players, tag, a.spread_s)
        vips = {p["virtual_ip"] for p in joined}
        good = not errors and len(joined) == a.players and len(vips) == a.players
        ok_rounds += good
        print(f"join round={rnd + 1} at={time.strftime('%H:%M:%S', time.gmtime())} joined={len(joined)}/{a.players} errors={errors} "
              f"retries={sorted(retries, reverse=True)[:5]} max_retry={max(retries)} ok={good}", flush=True)
        if joined:
            release(a.port, auth, joined)
        time.sleep(a.pause_s)
    # 참가만 센다. ADR 0045 의 스로틀 조건은 이 구간(start_utc ~ end_utc)의 CloudWatch 로 따로 본다.
    print(f"join rounds_ok={ok_rounds}/{a.rounds} all_joined={ok_rounds == a.rounds}", flush=True)

    for candidates in (() if a.skip_query else (2, a.max_candidates)):
        room, auth, joined = full_room(a.port, a.players, candidates, tag)
        kw = {"TableName": a.table, "KeyConditionExpression": "pk = :pk",
              "ExpressionAttributeValues": {":pk": {"S": room}}, "ConsistentRead": True,
              "ReturnConsumedCapacity": "TOTAL"}
        items, units, pages, size, keys = 0, 0.0, 0, 0, 0
        while True:
            resp = ddb.query(**kw)
            pages += 1
            items += resp["Count"]
            units += resp["ConsumedCapacity"]["CapacityUnits"]
            size += len(json.dumps(resp["Items"]))
            keys += sum("public_key" in it for it in resp["Items"])
            if "LastEvaluatedKey" not in resp:
                break
            kw["ExclusiveStartKey"] = resp["LastEvaluatedKey"]
        print(f"query candidates={candidates} items={items} pages={pages} rcu={units} json_bytes={size} with_public_key={keys}", flush=True)
        release(a.port, auth, joined)
        time.sleep(a.pause_s)
    print(f"end_utc={time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
