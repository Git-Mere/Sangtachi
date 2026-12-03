"""측정용 제어 서버 (ADR 0044). 기기 A 에서 LAN 에 연다. 배포한 서버와 테이블은 건드리지 않는다.

    control-server/.venv/Scripts/python tools/host-cost/cpserve.py --src <control-server 폴더> [--port 47000]

DynamoDB local(시험 하네스와 같은 컨테이너, `scripts/harness-lib.ps1`)에 새 테이블을 만들고, `--src` 의
`python -m controlplane` 을 그 테이블에 붙여 띄운다. `--src` 는 저장소의 `control-server` 이거나 `MAX_PEERS` 만 바꾼 측정용 사본이다.
TLS 는 시험용 인증서와 키(`control-server/tests/tls`)로 연다. 클라이언트에는 그 폴더의 `pin.txt` 를 `--server-pin` 으로 준다.
서버가 끝나면 테이블을 지운다. 서버의 줄은 그대로 표준 오류에 나간다.
"""

import argparse
import os
import subprocess
import sys
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TLS_DIR = REPO / "control-server" / "tests" / "tls"
sys.path.insert(0, str(REPO / "control-server" / "tests" / "harness"))
import tempfile  # noqa: E402

from cp_harness import DEFAULT_DDB, create_table, ddb_clients, isolate_aws  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--src", required=True, type=Path, help="control-server folder of the measurement copy")
    ap.add_argument("--port", type=int, default=47000)
    ap.add_argument("--ddb", default=DEFAULT_DDB)
    a = ap.parse_args(argv)
    isolate_aws(tempfile.mkdtemp(prefix="hostcost-aws-"))  # 실제 자격 증명을 읽지 않는다
    admin, _ = ddb_clients(a.ddb)
    table = "hostcost-" + uuid.uuid4().hex[:12]
    create_table(admin, table)
    env = dict(os.environ, SANGTACHI_CP_PORT=str(a.port), SANGTACHI_CP_TABLE=table, AWS_REGION="us-west-2",
               SANGTACHI_CP_ENDPOINT=a.ddb, PYTHONPATH=str(a.src.resolve()),
               SANGTACHI_CP_TLS_CERT=str(TLS_DIR / "cert.pem"), SANGTACHI_CP_TLS_KEY=str(TLS_DIR / "key.pem"))
    print(f"cpserve table={table} port={a.port}", file=sys.stderr, flush=True)
    try:
        return subprocess.call([sys.executable, "-m", "controlplane"], env=env, cwd=a.src)
    except KeyboardInterrupt:
        return 0
    finally:
        admin.delete_table(TableName=table)
        print(f"cpserve table.deleted={table}", file=sys.stderr, flush=True)


if __name__ == "__main__":
    sys.exit(main())
