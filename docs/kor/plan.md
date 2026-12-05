# Plan

**이 파일은 다음 세션의 인수인계다.** 무엇이 남았고 무엇을 먼저 하는지만 적는다. 끝난 일의
경과는 [`commit_history/`](commit_history/README.md)가 갖는다.

## 남은 일이 어디에 있는가

| 축 | 출처 | 지금 |
|----|------|------|
| 구현 | [`roadmap.md`](roadmap.md) | Phase 1~9 와 스트레치 1~5 의 구현이 끝났다. 1~4 는 실측까지 끝났다(`M = 10`). 5 는 봉인 뒤 RTT 와 손실의 텔레메트리 판정이 남았다. 6(호스트 업로드 측정)은 도구가 있고 측정이 남았다 |
| 실측 | [`field-test/required-test.md`](../../field-test/required-test.md) | 남은 실측 없음 |
| 대기 | 이 파일 "대기 중인 것" | 없음 |
| 문서 부채 | 이 파일 "문서 부채" 절 | 루트 README 의 GUI 스크린샷과 배포물 링크 |

## 다음에 할 일

순서대로 한다.

| # | 무엇 | 누가 | 메모 |
|---|------|------|------|
| 1 | 봉인 뒤 RTT 와 손실의 텔레메트리 판정 | 소유자, 그다음 에이전트 | 세 환경(동일 LAN, 가정망 대 핫스팟, 가정망 대 가정망) 10회씩은 모두 돌았다. 묶음 줄 셋(`lan`, `home-hotspot`, `home-home`)은 git 이 무시하는 `tools/tm-analysis/local/batches-s5.txt` 에 있다. 소유자가 CloudShell 에서 그 파일을 `~/tm/local/` 에 올리고 `python3 tmanalysis.py --table <텔레메트리 테이블> --region <리전> --batches local/batches-s5.txt --save local/records-s5.json > local/report-s5.md` 를 돈 뒤 두 파일을 넘긴다. 에이전트가 `--batches tools/tm-analysis/local/batches-s5.txt --load tools/tm-analysis/local/records-s5.json` 으로 표를 내 `roadmap.md` 스트레치 5 검증의 실측 항목대로 [`experiments.md`](experiments.md) 6.2 와 견준다. 가정망 대 가정망은 친구의 수락 대기가 들어가 수립 시간은 견주지 않는다. 로그로 본 예비 값과 원본은 git 이 무시하는 `field-test/2026-12-03/` 에 있다 |
| 2 | 스트레치 6 호스트 업로드 측정 | 소유자와 에이전트 | 도구는 `tools/host-cost` 의 `txsample.py`, `hostupload.py`, `measure.py` 다. 측정 날 할 일: `mere-galaxy` 에 닿는지 확인(지금 SSH 이름이 풀리지 않는다), 두 기기의 빌드와 측정용 제어 서버(`cpserve.py`)를 지금 코드로 맞춤, `txsample.py` 를 `G` 의 작업 폴더에 복사, `netns.sh up 9 ...`, `measure.py --n 2 --window-s 30` 으로 짧은 시험 실행 한 번, 그다음 `--n 2 4 6 8 10`. 결과를 `hostupload.py` 와 `hostcost.py`, `G` 의 플레이어 로그의 `session.loss` 로 내 [`experiments.md`](experiments.md) 에 새 절로 적는다 |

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
