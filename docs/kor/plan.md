# Plan

**이 파일은 다음 세션의 인수인계다.** 무엇이 남았고 무엇을 먼저 하는지만 적는다. 끝난 일의
경과는 [`commit_history/`](commit_history/README.md)가 갖는다.

## 남은 일이 어디에 있는가

| 축 | 출처 | 지금 |
|----|------|------|
| 구현 | [`roadmap.md`](roadmap.md) | Phase 1~9 와 스트레치 1~5 의 구현이 끝났다. 1 과 4 는 제어 서버 배포까지 끝났다. 2 와 3 은 끝났다(`M = 10`). 5 는 제어 서버 배포까지 끝났다. 홀펀칭 인원과 1, 4, 5 의 실측은 스트레치 실측 묶음에서 한다 |
| 실측 | [`field-test/required-test.md`](../../field-test/required-test.md) | 스트레치 1~5 의 실측을 한 번에 한다. 10명 방 읽기 용량은 폴링 간격을 바꾼 뒤 다시 잰다(아래 2번) |
| 대기 | 이 파일 "대기 중인 것" | 없음 |
| 문서 부채 | 이 파일 "문서 부채" 절 | 루트 README 의 GUI 스크린샷과 배포물 링크 |

## 다음에 할 일

순서대로 한다. 1 이 클라이언트를 바꾸므로 실측 빌드는 1 뒤에 짓는다.

| # | 무엇 | 누가 | 메모 |
|---|------|------|------|
| 1 | `get_peers` 폴링 간격 500ms → 1초 | 에이전트 | 소유자 승인(2026-12-03). 근거: `public_key` 로 10명 방 폴링 한 번이 2 RCU 가 되어 최악의 1분 읽기가 2,197~2,200 RCU(초당 약 36.7)로 테이블 RCU 20 을 넘었다(스로틀 0). ADR 0047 의 용량 기준에 떨어진다. RCU 를 올리는 안(프리 티어 초과), 상한을 줄이는 안은 버렸다. 할 일: ADR 0046 대안 C 를 다시 여는 새 ADR. `protocol.md` 10.2(펀치 시작 차이의 상한 "폴링 간격(500ms)")와 11장 타이머 표, `concurrency.md`("응답 수신 후 500ms"), `control_plane.md` 7.6 용량 서술의 값을 고친다. 클라이언트 `kGetPeersPollMs`(`client/include/sangtachi/control/constants.hpp`)와 그 값에 기대는 시험을 고치고 `scripts/test.ps1 -Full`. 한영 미러와 문서 게이트 |
| 2 | 실제 테이블 재측정 | 에이전트 | 소유자 승인(2026-12-03). 1 을 커밋한 뒤 `.prime/s5/run.sh` 로 한다(인스턴스 루프백 사본, `poll1.py worst 2 9 1.0 <고정값>` 으로 폴링 인자를 1.0 으로 바꾼다). 판정은 최악의 1분 읽기가 테이블 RCU 20 안이고 스로틀 0 이다. 계산값은 초당 약 18.3 이다. 넘으면 소유자와 다시 정한다. 끝나면 `/tmp/s5-rt` 를 지운다 |
| 3 | 실측 빌드 다시 짓기 | 에이전트 | 1 의 커밋으로 `Release-p9`(이 PC)와 `mere-galaxy` 의 `~/sangtachi-p9r` 을 다시 짓는다(`.prime/p9-field/build-*.{sh,ps1}`). 고정값이 `deploy/aws.local.md` 와 같은지 본다. `required-test.md` 키트 행의 커밋을 바꾼다. Windows GUI 배포물(`gui-dist`)은 스트레치 5 전에 만든 것이라 실측 날 그 커밋으로 다시 만든다 |
| 4 | 호스트 CPU 측정 (봉인 뒤) | 소유자 | 3 뒤. 이 PC 의 관리자 권한이 필요하다. 일반 셸에서 `control-server\.venv\Scripts\python tools\host-cost\cpserve.py --src control-server --port 47000` 을 띄우고 관리자 셸에서 `.prime\s5\hostcost.cmd` 를 돌린다(라우트 `192.168.88.0/24 → mere-galaxy` 를 넣었다 뺀다, N = 2, 4, 6, 8). 기준값은 스트레치 2 의 호스트 비용 측정이다. 결과 판정과 기록은 에이전트 |
| 5 | 스트레치 실측 묶음 | 소유자와 에이전트 | 3 뒤. 절차는 `field-test/required-test.md` "다음에 할 것" 이다. 판정은 `roadmap.md` 스트레치 1 검증의 실측 두 항목, 스트레치 4 검증의 실측 두 항목, 스트레치 5 검증의 실측 항목이다. 봉인 전 기준값은 RTT 와 손실이 Phase 9 결과다. Phase 9 실행기는 호스트 `approve` 를 더한 `.prime/s5/field_run.py` 다(동일 LAN 1회 확인). 가정망 대 가정망은 친구 기기 `F` 가 호스트라 친구가 매번 수락하고 그 기기용 키트를 만든다. GUI 끼리 수락 흐름은 소유자가 두 번째 Windows 기기를 구한다 |
| 6 | `.prime/stretch-plan.md` 정리 | 소유자 | 4절 내용은 ADR 0051 과 살아 있는 문서로 옮겼다. git 이 무시하는 초안이라 지울지는 소유자가 정한다 |

Phase 9 그래프를 다시 그리는 법은 `tools/tm-plot` README 다. 입력인 레코드와 CloudWatch 1분 해상도 값은 git 이 무시하는 `tools/tm-analysis/local/` 에 있다.

## 시험 기기 `mere-galaxy`

Linux 시험 기기는 `mere-galaxy`(Ubuntu 26.04, `ssh mere@mere-galaxy`)다([ADR 0035](decisions/0035-linux-콘솔-클라이언트.md)).

- `/etc/sudoers.d/90-sangtachi`(암호 없는 `sudo`)를 스트레치 목표에 쓰려고 남겨 둔다(소유자 결정). 이 기기를 시험에서 뺄 때 지운다
- Wi-Fi 절전은 재부팅하거나 다른 망에 붙으면 다시 켜진다([이슈 0001](issue_history/0001-linux-wifi-절전으로-느린-터널-ping.md)). 실측 전에 `sudo iw dev wlo1 set power_save off` 로 끈다
- Release 콘솔 빌드는 `~/sangtachi-p9r/build/client/` 다. 이 PC 쪽은 `C:\me\build\test\Release-p9\client\` 다
- `linux_tun` 의 어댑터 시험은 `sudo ctest` 로 돌린다. 호스트가 떠 있으면 `TUNSETIFF` 가 EBUSY(16)로 실패한다
- 실측과 호스트를 띄우는 스크립트는 git 이 무시하는 `.prime/p9-field/`, `.prime/linux-port/` 에 있다
- 학교 유선 LAN 에서는 Tailscale 이 막힐 때가 있다. 그때는 핫스팟 Wi-Fi 에 같이 붙는다
- 학교 유선 LAN 에서 인스턴스로 바로 SSH 하면 다른 호스트 키가 온다([이슈 0008](issue_history/0008-학교-유선-lan-에서-ssh-호스트-키가-달랐다.md)). `ssh -J mere@mere-galaxy` 로 거친다

## 대기 중인 것

없음.

## 문서 부채

| 자리 | 무엇 |
|------|------|
| 루트 `README.md`, `README.ko.md` | GUI 스크린샷과 배포물 내려받기 링크가 없다. 배포물을 올리면 두 파일의 맨 위 링크 줄에, GUI 화면을 찍으면 두 파일의 Results(실측 결과) 절 앞에 더한다 |

## 세션을 시작할 때

읽는 순서, 문서 역할, 재발 방지 규칙은 저장소 루트 `CLAUDE.md`에 있다. **여기에 옮겨 적지
않는다.**
