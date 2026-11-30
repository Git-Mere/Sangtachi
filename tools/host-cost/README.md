# host-cost

인원 확대 측정의 호스트 CPU 를 기록하고, N 마다 판정해 새 `MAX_PEERS` 후보를 고른다. 표준 라이브러리만 쓴다.
측정 장치, 판정 기준, 후보를 고르는 규칙은 [ADR 0044](../../docs/kor/decisions/0044-인원-확대의-호스트-비용-측정과-판정-기준.md) 가 갖는다.
이 도구는 CPU 와 RTT 만 판정한다. 동시 참가는 실제 테이블에서 따로 판정한다.

## CPU 기록

기기 `A`(Windows)에서 호스트 프로세스에 붙인다. 줄마다 `epoch초,누적CPU초` 이고, 프로세스가 끝나면 멈춘다.

```text
python tools/host-cost/cpusample.py --pid <호스트 PID> --out cpu.csv
```

## 판정

```text
python tools/host-cost/hostcost.py --windows windows.txt --log host.log --cpu cpu.csv
```

| 입력 | 모양 |
|------|------|
| `--windows` | 한 줄에 `N 종류 시작 끝`. 종류는 `gather`(모인 구간) 또는 `roam`(흩어진 구간), 시각은 epoch 초. `#` 뒤는 주석 |
| `--log` | 호스트의 표준 오류. 줄마다 앞에 epoch 초와 공백 하나를 붙인 것이다. 클라이언트 로그에는 시각이 없어서 실행 스크립트가 붙인다 |
| `--cpu` | 위 CPU 기록 |

N 과 구간마다 CPU 비율, RTT 중앙값, N = 2 대비 RTT 차이와 판정을 표로 내고, 끝에 N 마다의 판정과 후보 값을 낸다.
판정할 수 없는 경우는 셋이다. CPU 표본이 구간 양끝에서 2초 안에 없거나, 누적 CPU 가 줄거나 시각이 오르지 않는다. RTT 를 낸 세션이 N − 1 개가 아니거나 표본이 30개 미만인
세션이 있다. 같은 종류의 N = 2 구간이 없거나 판정할 수 없다.

## 시험

```text
python -m pytest -q -p no:cacheprovider tools/host-cost
```
