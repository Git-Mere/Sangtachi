# Plan

**이 파일은 다음 세션의 인수인계다.** 무엇이 남았고 무엇을 먼저 하는지만 적는다. 끝난 일의
경과는 [`commit_history/`](commit_history/README.md)가 갖는다.

## 남은 일이 어디에 있는가

| 축 | 출처 | 지금 |
|----|------|------|
| 구현 | [`roadmap.md`](roadmap.md) | Phase 1~9 와 스트레치 1~5 의 구현이 끝났다. 1 과 4 는 제어 서버 배포까지 끝났다. 2 와 3 은 끝났다(`M = 10`). 5 는 제어 서버 배포까지 끝났다. 홀펀칭 인원과 1, 4, 5 의 실측은 스트레치 실측 묶음에서 한다 |
| 실측 | [`field-test/required-test.md`](../../field-test/required-test.md) | 스트레치 1, 4, 5 의 실측을 한 번에 한다 |
| 대기 | 이 파일 "대기 중인 것" | 없음 |
| 문서 부채 | 이 파일 "문서 부채" 절 | 루트 README 의 GUI 스크린샷과 배포물 링크 |

## 다음에 할 일

| 무엇 | 누가 | 메모 |
|------|------|------|
| 스트레치 실측 묶음 | 소유자와 에이전트 | 두 기기의 Release 콘솔 빌드(`Release-p9`, `~/sangtachi-p9r`)는 `c9de2dc` 로 다시 지었다. 그 뒤 클라이언트 코드가 바뀌면 다시 짓는다. 절차는 `field-test/required-test.md` "다음에 할 것" 이다. 판정은 `roadmap.md` 스트레치 1 검증의 실측 두 항목, 스트레치 4 검증의 실측 두 항목, 스트레치 5 검증의 실제 테이블 항목과 실측 항목이다. 실제 테이블 측정은 시험 항목을 쓰고 지우므로 소유자 승인 뒤 한다. `public_key` 로 10명 방의 폴링 한 번이 2 RCU 가 될 것으로 추정한다(`control_plane.md` 7.6). 넘으면 RCU 를 올릴지 소유자가 정한다. 스트레치 5 는 봉인 전후 비교라 봉인 전 기준값은 Phase 9 결과를 쓴다. |
| 실측 전 측정 도구 준비 | 에이전트 | `field-test/required-test.md` "측정 도구 준비" 다. 실제 테이블 측정(7번)의 서버 사본과 부하 도구를 TLS 와 `public_key` 에 맞춘다 |
| `.prime/stretch-plan.md` 정리 | 소유자 | 4절 내용은 ADR 0051 과 살아 있는 문서로 옮겼다. git 이 무시하는 초안이라 지울지는 소유자가 정한다 |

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
