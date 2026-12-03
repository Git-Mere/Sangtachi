# Required tests

**이 파일은 사람이 직접 하는 실측의 인수인계다.** 아직 무엇을 재야 하고 무엇을 먼저 하는지만 적는다. 실측 데이터를 받을 때마다
고친다. 시험 절차는 [`README.md`](README.md), 보고서와 원본은 날짜 폴더(로컬), 끝난 실측의 경과는
[`docs/kor/commit_history/`](../docs/kor/commit_history/README.md) 가 갖는다. 같은 기기에서 되는 확인은 여기 적지 않는다.

## 키트

| 항목 | 값 |
|------|-----|
| 키트 | 스트레치 실측 묶음은 커밋 `c9de2dc` 의 원본이다. Windows 는 GUI 배포물(`scripts/package-gui.ps1 -ServerPin <고정값>`, [`windows-prereq.md`](../docs/kor/windows-prereq.md) 4절), Linux 는 Release 콘솔([`linux-prereq.md`](../docs/kor/linux-prereq.md) 1절, `mere-galaxy` 의 `~/sangtachi-p9r` 은 이 커밋으로 지었다)이다. 서버 고정값은 `deploy/aws.local.md` 에 있다. 이전 키트 `field-kit-p8`(커밋 `3b92ced`)은 v1 터널이라 지금 서버에 붙지 못한다. 이전 태그 `field-kit-p5`, `field-kit-p7`, `field-kit-p7b` 는 남겨 둔다 |
| 왜 이 빌드인가 | 서버가 `public_key` 없는 등록을 거절하고 터널이 v2 다([ADR 0051](../docs/kor/decisions/0051-스트레치-5-터널을-x25519-와-chacha20-poly1305-로-암호화하고-인증한다.md)). 시연의 플레이어는 GUI 로 참가하고 호스트로 Linux 기기를 쓴다 |
| 만드는 법 | [`README.md`](README.md) "준비" 는 `field-kit-p7b` 의 콘솔 키트를 적는다. GUI 배포물과 Linux 빌드는 위 두 절이 적는다 |
| NFR-2 | Minecraft 시험과 같은 빌드로 파일 전송 시험을 다시 돈다([`roadmap.md`](../docs/kor/roadmap.md) Phase 7 검증, [ADR 0036](../docs/kor/decisions/0036-phase-8-minecraft-검증-키트.md)). 키트를 바꾸면 그 날 Minecraft 전에 한 번 돈다 |

## 다음에 할 것

남은 Phase 8, 9 실측은 없다. 시연 망은 [ADR 0038](../docs/kor/decisions/0038-시연-호스트를-집-wi-fi-에-둔다.md) 이 정하고 그 리허설과 T-7 은
2026-11-02 에 끝났다([`experiments.md`](../docs/kor/experiments.md) 3.4, 4장). 시연 망의 매핑 수명은 재지 않는다([ADR 0037](../docs/kor/decisions/0037-시연-전-확인을-리허설-한-번으로.md)).

시연에서 연결이 실패하거나 끊길 때의 원인 조사는 [`roadmap.md`](../docs/kor/roadmap.md) Phase 8 작업이 갖는다. 소유자의 휴대폰은 Wi-Fi 를 끄고 핫스팟을 켠다. Wi-Fi 가 켜져 있으면
핫스팟이 학교 망을 거쳐 나간다. 학교 유선 LAN 과 학교 Wi-Fi 의 두 기기는 서로 연결되지 않았고 학교 유선 LAN 에서는 Tailscale 이 막혔다(2026-11-02).

**스트레치 실측은 한 번에 한다.** 스트레치 1~5 의 구현과 배포가 끝났다. 스트레치 3 의 사람이 보는 확인 가운데 남은 조합도 같이 한다. 아래를 같은 날에 돈다. 판정은 각 항목이 가리키는
[`roadmap.md`](../docs/kor/roadmap.md) 절의 검증이 갖는다.

| # | 무엇 | 어떻게 | 판정 |
|---|------|--------|------|
| 1 | 수락부터 Minecraft 까지 | Linux 콘솔 호스트(`mere-galaxy`)와 Windows GUI 플레이어로 방을 만들고, 호스트가 `approve <이름>` 으로 수락해 Minecraft 접속까지 간다. 이 한 번이 스트레치 1 과 4 의 그 항목을 같이 채운다. 봉인한 터널(스트레치 5)도 이 세션이 지난다 | 스트레치 1, 4 검증 |
| 2 | 그 구간의 DynamoDB 사용량 | 1번 구간의 CloudWatch 테이블 지표에서 읽기, 쓰기, 스로틀을 본다. 방법은 [`tools/cp-deploy/README.md`](../tools/cp-deploy/README.md) `verify.py` 절의 명령이다 | 스트레치 1 검증 |
| 3 | TLS 뒤의 요청당 시간 | 1번 구간의 서버 `http.request` 로그의 `ms` 를 TLS 전 값과 견준다. TLS 전 값은 TLS 배포(2026-12-03 00:31 UTC) 전 인스턴스 journal 의 같은 줄이고 git 이 무시하는 `tools/tm-analysis/local/cp-http-request-pre-tls.log` 에 뽑아 두었다(2026-11-01 부터 29,108줄). 스캐너가 보낸 잘못된 요청도 섞여 있으므로 `op` 가 연산 이름인 줄만 견준다 | 스트레치 4 검증 |
| 4 | 봉인 전후 비교 | Phase 9 와 같은 환경 묶음에서 RTT, 손실, 호스트 CPU 를 잰다. 봉인 전 값은 Phase 9 결과(`experiments.md`)다 | 스트레치 5 검증 |
| 5 | MTU 최대 크기 | 태그로 어댑터 여유가 36바이트로 줄었다. [`experiments.md`](../docs/kor/experiments.md) 2장과 같게 `ping -f -l 1372` 와 콘솔 `send 1 1436` 을 보내고 캡처에 IP 조각이 없는지 본다 | 스트레치 5 검증 |
| 6 | 홀펀칭 인원 | 진짜 기기를 몇 대 붙일 수 있는지 그날 정해, 그 인원의 플레이어가 서로 다른 기기에서 호스트에 붙는지 본다. 주장하는 인원은 이 수까지다 | 스트레치 2 검증 |
| 7 | 10명 방의 읽기 용량 | 플레이어 아홉이 함께 수락을 기다리며 0.5초마다 60초 폴링하는 최악을 실제 테이블에서 돌리고, 그 구간의 CloudWatch 1분 합으로 읽기와 스로틀을 본다. 부하 스크립트는 2026-12-01 측정 때 쓴 git 이 무시하는 `.prime/s2/ec2b/poll1.py`(`worst` 모드)이고, 방 하나의 `Query` RCU 는 `tools/host-cost/realtable.py` 가 잰다. 둘 다 인스턴스 루프백에 띄운 측정용 서버 사본에 붙는다(`realtable.py` 머리). **그대로는 돌지 않는다.** 아래 "측정 도구 준비" 를 먼저 한다. 시험 항목을 쓰고 지우므로 소유자 승인 뒤. `public_key` 로 폴링 한 번이 2 RCU 가 될 것으로 추정한다([`control_plane.md`](../docs/kor/control_plane.md) 7.6). 20 을 넘으면 RCU 를 올릴지 소유자가 정한다 | 스트레치 5 검증 |
| 8 | Windows GUI 끼리의 수락 흐름 | Windows GUI 호스트와 Windows GUI 플레이어로 참가 요청 줄, 남은 초, `Accept`, 수락 뒤 `CONNECTED` 와 명부를 사람이 본다. Windows 기기가 둘 있어야 한다. 2026-12-02 에는 Linux 콘솔 호스트와 GUI 플레이어, GUI 호스트와 Linux 콘솔 플레이어만 봤다 | 스트레치 3 검증 |

**측정 도구 준비 (7번 앞, 에이전트).** 2026-12-01 의 측정 도구는 스트레치 4, 5 전의 서버에 맞춰져 있다.

- 측정용 서버 사본을 지금 릴리스(`c9de2dc`)로 다시 만든다. 옛 사본(`.prime/s2/ec2b/controlplane`)은 `public_key` 를 저장하지 않아 항목이 커지지 않는다
- 지금 서버는 TLS 만 받는다. `realtable.py` 의 `call` 은 평문 HTTP 라 `poll1.py` 와 함께 TLS 로 바꾼다. 사본은 인스턴스의 서버 키로 띄운다
- `poll1.py` 는 `public_key` 를 싣도록 고쳐 두었다. 바뀐 도구로 `poll1.py worst 2 9 0.5` 를 돌리기 전에, 사본이 등록한 피어의 `PEER#` 에 `public_key` 가 저장됐는지 `realtable.py` 의 `Query` 결과로 본다

**준비.** 실측 전에 `mere-galaxy` 의 Wi-Fi 절전을 끈다(`docs/kor/plan.md` 시험 기기 절). GUI 배포물은 그날 위 키트대로 만든다.

## 때가 되면 할 것

| 무엇 | 절차 | 언제 |
|------|------|------|
| 방화벽 인바운드 | 시험 4 | ADR 0002 를 다시 열 때만 |
