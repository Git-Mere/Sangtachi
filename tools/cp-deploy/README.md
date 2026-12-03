# cp-deploy

제어 서버나 텔레메트리 서비스를 EC2 한 대에 배포하고, 배포한 서버에 요청을 돌려 본다. 설계의 출처는
[`docs/kor/control_plane.md`](../../docs/kor/control_plane.md) 7.6 설정과 배포와
[`docs/kor/architecture.md`](../../docs/kor/architecture.md) 3.4 텔레메트리 서비스다.

공개 레포라 주소, 키 경로, 테이블 이름은 인자로만 받는다. 실제 값은 `deploy/aws.local.md`(ignore 됨)에
있다.

## deploy.py

```text
python tools/cp-deploy/deploy.py --host <Elastic IP> --key <키 파일> --table <테이블> --region <리전>
python tools/cp-deploy/deploy.py --target tm --host <Elastic IP> --key <키 파일> --table <텔레메트리 테이블> --cp-table <제어 평면 테이블> --region <리전>
python tools/cp-deploy/deploy.py --init-tls --host <Elastic IP> --key <키 파일>
```

레포 루트에서 Git Bash 로 돌린다. 마지막 줄이 `VERDICT: pass` 여야 한다. `--target` 의 기본값은 `cp`(제어 서버)다.
`--target tm` 은 실제 인스턴스에 배포해 연기 시험까지 통과했다. 되돌리기 경로는 `cp` 로만 돌렸다.

| 단계 | 무엇 |
|------|------|
| 입력 검사 | `--host` 는 공인 유니캐스트 IPv4 리터럴만. 테이블, 리전, 사용자 이름은 형식 검사. `--cp-table` 은 `tm` 에만 쓰고 `tm` 에는 필수 |
| 키 확인 | 인스턴스에 서버 키와 인증서가 없으면 아무것도 바꾸기 전에 멈춘다. 아래 "서버 키와 인증서" |
| 커밋 확인 | 대상의 경로에 커밋하지 않은 변경이 있으면 멈춘다. 올리는 것은 `git archive HEAD` 다 |
| 원격 | `python3-venv` 가 없으면 apt 로 설치. 시스템 사용자 `<서비스>`. `/opt/<서비스>/releases/<커밋>` 에 풀고 venv 에 `requirements.txt` 설치. `/opt/<서비스>/current` 를 그 릴리스로 |
| 설정 | `/etc/<서비스>.env`. 모드 0640. 내용은 아래 표 |
| 서비스 | `<서비스>.service`. `Restart=always`, 서비스 사용자로 실행, `ProtectSystem=strict` 등. 유닛 내용은 `deploy.py` 의 `unit_text` 가 만든다 |
| 고정값 | 인스턴스의 인증서를 읽어 고정값(`sha256//<base64>`)을 낸다 |
| 확인 | journal 에 `server.started` 가 30초 안에 나오는지. 이 기기에서 TLS 로 연결해 서버 인증서가 그 고정값인지 보고, 저장소에 쓰지 않는 요청 하나를 보내 아래 표의 응답을 받는지 |

| 대상 | 서비스 | 올리는 경로 | 설정 파일 | 자원 제한 | 연기 시험 |
|------|--------|-------------|-----------|-----------|-----------|
| `cp` | `sangtachi-cp`, 포트 8000 | `control-server/controlplane`, `control-server/requirements.txt` | `SANGTACHI_CP_TABLE`, `AWS_REGION` | 없음 | 없는 방의 `get_peers` -> `room_not_found` |
| `tm` | `sangtachi-tm`, 포트 8001 | 위 `controlplane` 과 `telemetry-server/telemetry`, `telemetry-server/requirements.txt` | `SANGTACHI_TM_TABLE`, `SANGTACHI_TM_CP_TABLE`, `AWS_REGION` | `MemoryMax=256M`, `CPUQuota=20%`, `IOWeight=50` | `{"v":2}` 의 `report` -> `bad_request` |

- 텔레메트리 서비스는 제어 서버의 HTTP 와 수락 루프 코드를 import 하므로 릴리스 폴더에 `controlplane/` 과 `telemetry/` 를
  나란히 둔다
- `tm` 은 서비스가 뜬 뒤 `/etc/systemd/journald.conf.d/sangtachi.conf` 에 `SystemMaxUse=200M` 과 `RuntimeMaxUse=200M` 을 쓰고 내용이 바뀌었을 때만
  `systemd-journald` 를 다시 띄운다. 인스턴스 전체 설정이라 제어 서버 로그도 같이 묶인다. 서비스 되돌리기와 묶지 않는다
- 배포 잠금은 `/run/lock/<서비스>-deploy.lock` 이다. 두 대상은 서로 다른 잠금을 쓴다
- 인증서·키 경로 변수(`<접두사>_TLS_CERT`, `<접두사>_TLS_KEY`)는 설정 파일이 아니라 유닛에 둔다. 아래 "서버 키와 인증서"

### 서버 키와 인증서

`control_plane.md` 3.6 TLS 의 서버 키다. 두 서비스가 같은 키를 쓴다.

| 항목 | 값 |
|------|-----|
| 자리 | `/etc/sangtachi-tls/cert.pem`(0644), `/etc/sangtachi-tls/key.pem`(0600). 둘 다 root 소유 |
| 키 | EC P-256 |
| 인증서 | 자체 서명. 주체 `CN=sangtachi`. 유효 기간 36500일. 클라이언트는 유효 기간을 보지 않는다(3.6) |
| 서비스에 넘기는 법 | 유닛의 `LoadCredential=tls-cert:...`, `LoadCredential=tls-key:...`. 서비스 사용자는 키 원본을 읽지 못하고 systemd 가 그 서비스만 읽는 자리에 둔 사본을 읽는다. 경로 변수는 유닛의 `Environment=` 가 그 자리(`%d`)로 준다 |

**`--init-tls` 가 처음 한 번 만든다.** 인스턴스의 `openssl` 로 만들고 키는 인스턴스 밖으로 나가지 않는다. 고정값을 내고 끝난다.
서비스는 건드리지 않는다. `/etc/sangtachi-tls` 가 이미 있으면 멈춘다. 옆 폴더에 키와 인증서를 다 만든 뒤 폴더 이름을 한 번에 바꾸고, 두 실행이 겹치지 않게 잠금을 건다. 키를 바꾸는 것은 이 도구가 하지 않는다. 바꾸면 고정값이 바뀌어
배포 빌드를 다시 지어야 한다(ADR 0050 결정 6). 키를 처음 만드는 것은 저장소 소유자 승인 뒤 한다.

**배포한 서버를 손으로 확인하는 명령.** `roadmap.md` 스트레치 4 검증이다.

```text
curl -sS --insecure --tlsv1.3 --pinnedpubkey <고정값> -X POST --data '{"v":2}' https://<Elastic IP>:8001/v1/report
curl -sS --insecure --tlsv1.3 --pinnedpubkey sha256//AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA= -X POST --data '{"v":2}' https://<Elastic IP>:8001/v1/report
curl -sS -X POST --data '{"v":2}' http://<Elastic IP>:8001/v1/report
```

첫 줄은 `bad_request` 응답을 받는다. 둘째 줄(틀린 고정값)과 셋째 줄(평문)은 응답을 받지 못한다. `--insecure` 는 CA 확인을 끄고
고정값 확인만 남긴다. 제어 서버는 포트 8000 에 `get_peers` 로 같게 본다.

**인스턴스에 남는 것.** 위 사용자, 폴더, 설정 파일, 유닛, journald 드롭인이다. 릴리스 폴더는 지우지 않는다.

**원격 스크립트가 실패하면 되돌린다.** 원격 스크립트가 설정을 바꾸기 시작한 뒤 `server.started` 를
확인하기 전에 실패하거나 끊기면 앞 설정, 앞 유닛, 앞 릴리스로 되돌리고 서비스를 다시 띄운다. 그 뒤
이 기기에서 하는 연기 시험이 실패하면 되돌리지 않는다. 새 릴리스가 남고 `VERDICT` 가 나오지 않는다. 일부러 기동에 실패하는 릴리스를 올려 이 경로를 돌렸고 앞
릴리스로 돌아와 서버가 떴다. 처음 배포가 실패했을 때의 경로(서비스를 멈추고 지움)는 돌려 보지 않았다.

- 배포는 대상마다 잠금으로 한 번에 하나다
- 되돌리기가 `/etc/<서비스>.env.prev` 나 유닛의 `.prev` 를 제자리에 놓지 못하면 그 파일을 남기고,
  그것이 남아 있는 동안 다음 배포를 거부한다. 손으로 확인하고 지운 뒤 다시 한다. `current` 를 되돌리거나
  다시 띄우는 단계의 실패는 파일을 남기지 않고 메시지만 낸다

**자격 증명을 다루지 않는다.** 서버는 인스턴스의 IAM 역할을 쓴다.

돌리면서 고친 것이 셋이다. 지금 코드가 그 뒤의 것이다.

- 원격 스크립트를 텍스트 모드로 넘기면 Windows 가 줄 끝을 CRLF 로 바꿔 원격 bash 가 깨진다.
  바이트로 넘긴다
- `mktemp -d` 가 0700 으로 만든 릴리스 폴더에 서비스 사용자가 들어가지 못했다. 권한을 맞춘다
- 실패한 릴리스가 `Restart=always` 로 거듭 재시작하면 systemd 의 시작 횟수 제한에 걸려, 되돌린 뒤의
  restart 가 "Start request repeated too quickly" 로 거부됐다. 그동안 서버가 약 2분 내려가 있었다.
  restart 앞에 `systemctl reset-failed` 를 둔다

## verify.py

```text
python tools/cp-deploy/verify.py --host <Elastic IP> --pin <고정값> [--players 4] [--concurrent] [--client-retry] [--rounds N] [--soak SECONDS]
```

방 하나를 만들고 플레이어를 넣고, 후보를 등록하고, 호스트가 확인하고, 플레이어를 회수한다.
연산마다 이 기기에서 잰 왕복 시간을 낸다. 왕복 시간에는 연결과 TLS 핸드셰이크가 든다.

`--pin` 은 `deploy.py` 가 낸 고정값이다. 요청마다 서버 인증서가 그 값인지 확인한 뒤에만 보낸다. 다르면 멈춘다. 실제 테이블에 항목이 생기고 방이 만료되면 TTL 이 지운다.
방 코드와 토큰은 내지 않는다.

- `--players` 는 1~9(`MAX_PEERS - 1`)이고 기본 4 다
- `--concurrent` 는 플레이어가 동시에 참가한다. 실제 테이블에서 트랜잭션 충돌이 난다
  (`control_plane.md` 7.6)
- `--client-retry` 는 `control_plane.md` 8.3 의 클라이언트 재시도를 흉내 낸다
- `--soak SECONDS` 는 용량 확인용 부하다. 방 하나에 플레이어 넷이 0.5초마다 `get_peers` 를 부르고
  호스트가 5초마다 `host_report` 를 부르는 상태를 그 시간 동안 유지한다. 끝에 그 구간을 UTC 로 낸다.
  CloudWatch 의 테이블 지표를 그 구간으로 본다(`roadmap.md` Phase 3 검증의 배포 묶음)
- CloudWatch 지표는 인스턴스에서 읽는다. 역할에 `cloudwatch:GetMetricStatistics` 가 있다
  (`control_plane.md` 7.6). 실제로 돌린 명령의 모양은 아래다. 소비 용량 지표는 이대로 시각과 지표
  이름만 바꾼다

  ```text
  aws cloudwatch get-metric-statistics --region <리전> --namespace AWS/DynamoDB \
    --metric-name ConsumedReadCapacityUnits --dimensions Name=TableName,Value=<테이블> \
    --start-time <UTC 시작> --end-time <UTC 끝> --period 60 --statistics Sum --output json
  ```

- `ThrottledRequests` 는 차원이 `TableName` 과 `Operation` 둘이다. `TableName` 하나로 읽으면 스로틀이
  있어도 빈 결과가 나온다. `--dimensions Name=TableName,Value=<테이블> Name=Operation,Value=Query` 처럼
  연산마다 읽는다. 테이블 단위로는 `ReadThrottleEvents` 와 `WriteThrottleEvents` 를 읽는다
- 사건 수를 세는 지표는 사건이 없는 분에 데이터점이 없다. 빈 결과를 0 으로 읽기 전에 같은 차원의 다른
  지표(예: `SuccessfulRequestLatency` 의 `SampleCount`)로 질의가 맞는지 대조한다

- 왕복 시간은 이 기기에서 리전까지의 네트워크를 포함한다. 서버 쪽 시간은 journal 의
  `http.request` 줄의 `ms` 다

```text
python tools/cp-deploy/verify.py --target tm --host <Elastic IP> --pin <고정값> [--tm-load SECONDS] [--tm-rate R]
```

- `--target tm` 은 텔레메트리 서비스의 연기 시험(`deploy.py` 와 같은 `bad_request`)을 돌린다
- `--tm-load SECONDS` 는 초당 `--tm-rate`(기본 5) 건의 `report` 를 보내고 응답을 오류 코드별로 센다. 레코드는 호스트의
  `interval`, `room_id` 가 `null`, `build_kind` 가 `test` 다. CloudWatch 지표 어느 것에도 들지 않고 분석에서도 빠지지만 실제
  텔레메트리 테이블에 남는다. 한 출발지의 예산이 분당 54 이므로 이 기기 하나로는 그 위가 `rate_limited` 다
- 연기 시험은 실제 인스턴스에서 통과했다. `--tm-load` 는 실제 인스턴스에서 아래 `--tm-sources` 와 같이 돌렸다

```text
python3 verify.py --target tm --host 127.0.0.1 --pin <고정값> --tm-load SECONDS --tm-rate R --tm-sources N
```

- 전체 상한까지의 부하는 인스턴스 안에서 이렇게 건다(`roadmap.md` Phase 9 작업). `verify.py` 와 `deploy.py` 를 인스턴스의 한
  폴더에 올려 시스템 `python3` 로 돌린다. 둘 다 표준 라이브러리만 쓴다
- `--tm-sources N` 은 요청마다 출발지를 `127.0.0.2` 부터 N 개의 루프백 주소로 돌려 쓴다. 서버는 연결의 상대 IP 로 출발지를
  가르므로 주소마다 예산이 따로다. 이때 `--host` 는 `127.0.0.1` 만 받는다. N 은 1~250 이다
- 출발지 하나가 받는 것은 초당 `R / N` 건이다. 이것이 0.9(분당 54)를 넘으면 `rate_limited` 가 섞인다. 전체 상한만 보려면
  N 을 `2R` 이상으로 둔다. 예를 들어 `--tm-rate 5 --tm-sources 12` 는 상한에 닿고, `--tm-rate 8 --tm-sources 20` 은 상한을 넘겨
  `unavailable` 이 나온다
- 연기 시험은 `127.0.0.1` 을 출발지로 쓴다. 부하 출발지와 겹치지 않는다
- 부하 프로그램이 같은 인스턴스의 CPU 를 쓰고 망과 보안 그룹을 지나지 않는다. 결과와 같이 적는다

## 시험

```text
python -m pytest -q -p no:cacheprovider tools/cp-deploy
```

입력 검사의 케이스 표(`deploy.py`, `verify.py`)와 대상별 유닛, 설정 파일, 올리는 경로다. 고정값 계산은 시험 인증서의 고정값과
맞춰 보고, 고정값이 다르면 요청을 보내지 않는 것은 시험 인증서로 띄운 텔레메트리 수락 루프로 본다. `--tm-sources` 는 진짜 텔레메트리
수락 루프를 루프백에 띄워 출발지가 주소마다 따로 잡히는지 본다. 원격 동작은 시험하지 않는다. 텔레메트리 관련 행은
`telemetry-server` 와 `control-server` 의 패키지를 import 한다.
