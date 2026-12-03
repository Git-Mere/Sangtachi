# 스트레치 실측 묶음: N = 10 호스트 CPU, 동일 LAN 10회, MTU

## 무엇을 했나

- 상한 10 을 봉인 뒤에 직접 잰 값이 없어 09 기록과 같은 장치로 N = 2, 10 을 쟀다. 출력은 git 이 무시하는 `.prime/s5/`(`hostcost10.out`,
  `hostcost10-verdict.txt`, `hostcost10/`)에 있다. `.prime/s5/hostcost.cmd` 의 `--g` 는 Tailscale 이 돌아와 `mere@mere-galaxy` 로 되돌렸다
- `required-test.md` 4번의 동일 LAN 10회를 `.prime/s5/field_run.py` 로 돌았다. 호스트 `mere-galaxy`, 플레이어 이 PC, 둘 다 같은 Wi-Fi
  공유기 아래다. 출력은 `.prime/s5/field-lan/` 에 있고 묶음 줄은 `tools/tm-analysis/local/batches-s5.txt` 에 적었다
- `required-test.md` 5번 MTU 최대 크기를 같은 두 기기로 양방향 확인했다. 어댑터를 열고 `mere-galaxy` 의 `wlo1` 을 tcpdump 로 잡았다.
  결과를 `experiments.md` 2장에 더했다. `required-test.md` 에서 그 항목을 지웠다
- Windows GUI 배포물을 `scripts/package-gui.ps1` 로 지었다(HEAD `35a1da5`, 서버 고정값은 `deploy/aws.local.md`)

## 결과

**N = 10 호스트 CPU (2026-12-03 21:16~21:39 UTC).** CPU 는 한 코어의 비율이다.

| N | CPU 모임 | CPU 흩어짐 | RTT 차이 모임 (ms) | RTT 차이 흩어짐 (ms) |
|---|---|---|---|---|
| 2 | 0.004 | 0.007 | 0 (19.21) | 0 (17.28) |
| 10 | 0.017 | 0.024 | −8.15 | −2.86 |

- 네 구간 모두 ADR 0044 기준을 통과했다. 스트레치 2 는 N = 10 을 재지 않아 견줄 봉인 전 값이 없다
- N = 10 흩어짐(0.024)이 09 의 N = 8 흩어짐(0.032)보다 낮다. 이번 N = 2 RTT 중앙값도 09 보다 높다. 같은 장치의 실행 사이 차이로 보고
  원인은 가르지 않았다

**동일 LAN 10회 (2026-12-03 21:39~21:57 UTC).**

- 10/10 `CONNECTED`. 상대 끝점은 모두 사설 주소다. 호스트의 `approve` 는 요청 뒤 5.2~6.9초에 들어갔다. 텔레메트리 업로드 실패는 양쪽 0 이다
- 판정 값은 텔레메트리 레코드로 낸다. 이 PC 는 그 테이블을 읽지 못해 아직이다. 플레이어 로그만 보면 RTT 중앙값 23.4 ms(사분위
  12.5~64.2, n = 59), 손실 0 이다

**MTU (2026-12-03 21:57~21:59 UTC).**

| 무엇 | 이 PC → `mere-galaxy` | `mere-galaxy` → 이 PC |
|------|------|------|
| 내부 1372바이트 `ping`, DF | 4/4 (`ping -f -l 1372`) | 4/4 (`ping -M do -s 1372`) |
| 내부 1373바이트 | DF 로 거절 | `Message too long` |
| 콘솔 `send 1 1436` | 바깥 IPv4 1500바이트 한 개 | 바깥 IPv4 1500바이트 한 개 |

- 캡처 259개 가운데 IP 조각은 0 이다. 1372바이트 `ping` 의 바깥 패킷은 IPv4 1464바이트로 양방향 8개씩이다
- 캡처에 길이 1740 인 UDP 한 개가 있었다. 포트 41641 의 Tailscale 패킷이고 상타치 것이 아니다

## 리뷰

- 크로스 모델 리뷰(GPT-6.1 Sol, 수치와 원본 출력의 대조, `experiments.md` 수정, 미러): 1회차 LGTM
