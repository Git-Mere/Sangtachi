# Plan

**이 파일은 다음 세션의 인수인계다.** 무엇이 남았고 무엇을 먼저 하는지만 적는다. 끝난 일의
경과는 `commit_history/` 가 갖는다.

## 남은 일이 어디에 있는가

| 축 | 출처 | 지금 |
|----|------|------|
| 구현 | [`roadmap.md`](roadmap.md) | Phase 1~9 와 스트레치 1~5 의 구현이 끝났다. 1~4 는 실측까지 끝났다(`M = 10`). 5 는 봉인 뒤 RTT 와 손실의 텔레메트리 판정이 남았다. 6(호스트 업로드 측정)은 측정까지 끝났다 |
| 실측 | [`field-test/required-test.md`](../../field-test/required-test.md) | 남은 실측 없음 |
| 대기 | 이 파일 "대기 중인 것" | 업로드를 좁힌 측정의 진행 결정, 호스트 송신 실패의 처리 결정 |
| 문서 부채 | 이 파일 "문서 부채" 절 | 루트 README 의 GUI 스크린샷과 배포물 링크 |

## 다음에 할 일

순서대로 한다.

| # | 무엇 | 누가 | 메모 |
|---|------|------|------|
| 1 | 봉인 뒤 RTT 와 손실의 텔레메트리 판정 | 소유자, 그다음 에이전트 | 세 환경(동일 LAN, 가정망 대 핫스팟, 가정망 대 가정망) 10회씩은 모두 돌았다. 묶음 줄 셋(`lan`, `home-hotspot`, `home-home`)은 git 이 무시하는 `tools/tm-analysis/local/batches-s5.txt` 에 있다. 소유자가 CloudShell 에서 그 파일을 `~/tm/local/` 에 올리고 `python3 tmanalysis.py --table <텔레메트리 테이블> --region <리전> --batches local/batches-s5.txt --save local/records-s5.json > local/report-s5.md` 를 돈 뒤 두 파일을 넘긴다. 에이전트가 `--batches tools/tm-analysis/local/batches-s5.txt --load tools/tm-analysis/local/records-s5.json` 으로 표를 내 `roadmap.md` 스트레치 5 검증의 실측 항목대로 [`experiments.md`](experiments.md) 6.2 와 견준다. 가정망 대 가정망은 친구의 수락 대기가 들어가 수립 시간은 견주지 않는다. 로그로 본 예비 값과 원본은 git 이 무시하는 `field-test/2026-12-03/` 에 있다 |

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

| 무엇 | 기다리는 것 |
|------|-------------|
| 업로드를 좁힌 측정. "내 프롬프트" 의 `tc` 단계와 계산 모델 검증 | 소유자의 진행 결정. 하면 호스트에서 플레이어로 가는 트래픽 전체를 한 곳에서 함께 좁힌다. 호스트 `A` 는 Windows 라 `G` 쪽에 건다. veth 마다 걸면 합이 (N − 1) 배가 되므로 쓰지 않는다(예: `G` 의 `wlo1` 들어오는 쪽을 ifb 로 돌려 거기에 `tc`). 단계(예: 2, 5, 10 Mbps)와 "튄다" 의 기준(권고: RTT 가 같은 단계 N = 2 대비 +10 ms. 손실은 제한 없는 같은 N, 같은 구간의 실행과 견주고, 호스트의 송신 실패는 같은 실행에서 따로 적는다)을 먼저 정하고 새 ADR 로 남긴다. 한 명당 값은 [`experiments.md`](experiments.md) 7장에 있다 |
| 호스트의 송신 실패. 업로드 측정에서 호스트 `sendto` 가 `WSAEWOULDBLOCK` 으로 실패해 데이터그램을 버렸다(N = 16 에서 1.7%, [`experiments.md`](experiments.md) 7.3) | 소유자의 결정. 조사해 이슈로 남길지, 소켓 송신 버퍼(`SO_SNDBUF`)를 키우는 것 같은 대책을 볼지. 지금 사양은 그 실패를 `tx_err_send` 로 세고 버린다(`protocol.md` 6장) |

## 문서 부채

| 자리 | 무엇 |
|------|------|
| 루트 `README.md`, `README.ko.md` | GUI 스크린샷과 배포물 내려받기 링크가 없다. 배포물을 올리면 두 파일의 맨 위 링크 줄에, GUI 화면을 찍으면 두 파일의 Results(실측 결과) 절 앞에 더한다 |

## 세션을 시작할 때

읽는 순서, 문서 역할, 재발 방지 규칙은 저장소 루트 `CLAUDE.md`에 있다. **여기에 옮겨 적지
않는다.**
