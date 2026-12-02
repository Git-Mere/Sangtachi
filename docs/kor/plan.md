# Plan

**이 파일은 다음 세션의 인수인계다.** 무엇이 남았고 무엇을 먼저 하는지만 적는다. 끝난 일의
경과는 [`commit_history/`](commit_history/README.md)가 갖는다.

## 남은 일이 어디에 있는가

| 축 | 출처 | 지금 |
|----|------|------|
| 구현 | [`roadmap.md`](roadmap.md) | Phase 1~9 는 끝났다. 스트레치 1 방 참가 통제는 제어 서버 배포까지 끝났다. 실측이 남았다. 스트레치 2 는 끝났다(`M = 10`). 홀펀칭 인원은 스트레치 실측 묶음에서 잰다. 스트레치 3 GUI 정돈은 끝났다. 스트레치 4 제어 평면 TLS 는 구현까지 끝났고 배포가 남았다. 남은 스트레치는 5 암호화 및 피어 인증이다. 암호 라이브러리는 OpenSSL 로 승인됐다 |
| 실측 | [`field-test/required-test.md`](../../field-test/required-test.md) | 스트레치 1 실측 한 번. 스트레치 2~5 실측과 모아 한 번에 한다 |
| 대기 | 이 파일 "대기 중인 것" | 없음 |
| 문서 부채 | 이 파일 "문서 부채" 절 | 루트 README 의 GUI 스크린샷과 배포물 링크, `windows-prereq.md` 4절 배포물 표 |

## 다음에 할 일

| 무엇 | 누가 | 메모 |
|------|------|------|
| 스트레치 1 실측 | 소유자와 에이전트 | 스트레치 2~5 중 할 수 있는 것을 마친 뒤 그 실측과 같이 한다. 절차는 `field-test/required-test.md` "다음에 할 것", 판정은 `roadmap.md` "스트레치 1" 검증의 실측 두 항목이다. 두 기기의 Release 빌드(`Release-p9`)는 `MAX_PEERS` 5 때의 것이라 `3fbc409` 이후로 다시 짓는다 |
| 스트레치 4 의 두 가지 확인 | 소유자 | 인증서·키 경로 변수 넷(`SANGTACHI_{CP,TM}_TLS_{CERT,KEY}`)의 이름과, 핸드셰이크 중·요청 읽기 중의 재설정을 카운터 없는 닫기로 둔 것. 바꾸면 서버와 문서를 고친다 |
| 스트레치 4 배포 | 소유자와 에이전트 | 먼저 `tools/cp-deploy` 를 넓힌다. 인스턴스에서 키를 만들고 고정값을 가져오는 것, 두 서비스 설정에 인증서·키 경로 변수를 넣는 것이 아직 없다. 서버 키를 처음 만드는 것과 두 서비스 배포는 소유자 승인 뒤. 배포한 서버에 `curl --pinnedpubkey` 확인(`roadmap.md` 스트레치 4 검증). 배포 뒤 실측 기기의 빌드를 새 고정값으로 다시 짓는다 |
| 스트레치 5 의 설계 ADR | 소유자와 에이전트 | 스트레치 4 뒤. 설계안 초안은 git 이 무시하는 `.prime/stretch-plan.md` 4절에 있다. 라이브러리는 libsodium 이 아니라 OpenSSL 로 바뀌었다. 스트레치 4 가 있으면 확인 코드는 서버를 믿지 않는 경우의 선택 기능이 된다. 그 항목을 문서에 옮기면 초안을 버린다 |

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
| `windows-prereq.md` 4절 "배포물" 표 | 파일 수와 바이트는 OpenSSL 전의 배포물이다. 실행 파일이 커지고 `NOTICE.txt` 에 라이선스 전문이 붙었다. 스트레치 4 배포 뒤 새 고정값으로 `package-gui.ps1` 을 돌릴 때 다시 재서 두 언어를 고친다 |
| 루트 `README.md`, `README.ko.md` | GUI 스크린샷과 배포물 내려받기 링크가 없다. 배포물을 올리면 두 파일의 맨 위 링크 줄에, GUI 화면을 찍으면 두 파일의 Results(실측 결과) 절 앞에 더한다 |

## 세션을 시작할 때

읽는 순서, 문서 역할, 재발 방지 규칙은 저장소 루트 `CLAUDE.md`에 있다. **여기에 옮겨 적지
않는다.**
