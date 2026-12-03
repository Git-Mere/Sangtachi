# Required tests

**이 파일은 사람이 직접 하는 실측의 인수인계다.** 아직 무엇을 재야 하고 무엇을 먼저 하는지만 적는다. 실측 데이터를 받을 때마다
고친다. 시험 절차는 [`README.md`](README.md), 보고서와 원본은 날짜 폴더(로컬), 끝난 실측의 경과는
[`docs/kor/commit_history/`](../docs/kor/commit_history/README.md) 가 갖는다. 같은 기기에서 되는 확인은 여기 적지 않는다.

## 키트

| 항목 | 값 |
|------|-----|
| 키트 | 스트레치 실측 묶음은 커밋 `3f17618`(`get_peers` 폴링 1초, ADR 0052)의 원본이다. Windows 는 GUI 배포물(`scripts/package-gui.ps1 -ServerPin <고정값>`, [`windows-prereq.md`](../docs/kor/windows-prereq.md) 4절), Linux 는 Release 콘솔([`linux-prereq.md`](../docs/kor/linux-prereq.md) 1절, `mere-galaxy` 의 `~/sangtachi-p9r` 은 이 커밋으로 지었다)이다. 서버 고정값은 `deploy/aws.local.md` 에 있다. 이전 키트 `field-kit-p8`(커밋 `3b92ced`)은 v1 터널이라 지금 서버에 붙지 못한다. 이전 태그 `field-kit-p5`, `field-kit-p7`, `field-kit-p7b` 는 남겨 둔다 |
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
| 4 | 봉인 뒤 RTT, 손실, 호스트 CPU | RTT 와 손실은 Phase 9 의 세 환경(동일 LAN, 가정망 대 가정망, 가정망 대 핫스팟)을 10회씩 돌려 [`experiments.md`](../docs/kor/experiments.md) 6.2 와 견준다. 실행기는 git 이 무시하는 `.prime/s5/field_run.py`(Phase 9 실행기에 호스트 `approve` 를 더한 것)이고 호스트가 `mere-galaxy` 인 환경에 쓴다. 가정망 대 가정망은 친구 기기 `F` 가 호스트라 친구가 매번 수락한다. 수락 대기가 들어가므로 수립 시간은 견주지 않는다. 호스트 CPU 는 스트레치 2 의 호스트 비용 측정 장치([ADR 0044](../docs/kor/decisions/0044-인원-확대의-호스트-비용-측정과-판정-기준.md))로 N = 2, 4, 6, 8 을 다시 재 스트레치 2 때의 값과 견준다. 소유자가 관리자 셸에서 `.prime/s5/hostcost.cmd` 를 돌린다(그 전에 일반 셸에서 `cpserve.py`) | 스트레치 5 검증 |
| 5 | MTU 최대 크기 | 태그로 어댑터 여유가 36바이트로 줄었다. [`experiments.md`](../docs/kor/experiments.md) 2장과 같게 `ping -f -l 1372` 와 콘솔 `send 1 1436` 을 보내고 캡처에 IP 조각이 없는지 본다 | 스트레치 5 검증 |
| 6 | 홀펀칭 인원 | 플레이어 한 명으로 한다. 1번의 Linux 호스트와 Windows 플레이어가 그 한 명이다. 주장하는 인원은 호스트와 플레이어 한 명이다. 더 필요해지면 소유자가 기기를 더 구한다 | 스트레치 2 검증 |
| 7 | Windows GUI 끼리의 수락 흐름 | Windows GUI 호스트와 Windows GUI 플레이어로 참가 요청 줄, 남은 초, `Accept`, 수락 뒤 `CONNECTED` 와 명부를 사람이 본다. Windows 기기가 둘 있어야 하고 소유자가 두 번째 기기를 구한다. 2026-12-02 에는 Linux 콘솔 호스트와 GUI 플레이어, GUI 호스트와 Linux 콘솔 플레이어만 봤다 | 스트레치 3 검증 |

**준비.** 실측 전에 `mere-galaxy` 의 Wi-Fi 절전을 끈다(`docs/kor/plan.md` 시험 기기 절). GUI 배포물은 그날 위 키트대로 만든다.

## 때가 되면 할 것

| 무엇 | 절차 | 언제 |
|------|------|------|
| 방화벽 인바운드 | 시험 4 | ADR 0002 를 다시 열 때만 |
