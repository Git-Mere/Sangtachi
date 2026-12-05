# host-cost

인원 확대 측정의 호스트 CPU 를 기록하고, N 마다 판정해 새 `MAX_PEERS` 후보를 고른다. 같은 장치로 호스트 업로드도 잰다. 표준 라이브러리만 쓴다.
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

## 호스트 업로드

규칙은 [ADR 0053](../../docs/kor/decisions/0053-호스트-업로드를-플레이어-쪽-인터페이스에서-1초마다-잰다.md) 이 갖는다. 판정하지 않고 값만 낸다.

기기 `G` 에서 다리 쪽 veth(`hcv<i>`)의 송신 카운터 합을 1초마다 적는다. 줄마다 `epoch초,바이트,패킷` 이다.
`measure.py` 가 N 마다 띄우고 거두므로 `txsample.py` 를 `players.sh` 와 같은 `G` 의 작업 폴더에 둔다. 샘플러가 15초 안에 표본 둘을 적지 못하면
그 N 은 실패로 적힌다. 끝난 뒤 거둔 파일에 표본이 둘 미만이면 `windows.txt` 에 `# N=<n> upload not collected` 를 적는다. `measure.py` 의 기본 N 목록은 ADR 0044 의 것이라 업로드 측정에는 `--n 2 4 6 8 10` 을 준다.

```text
python3 txsample.py --out upload.csv
```

N 과 구간마다 평균, 1초 값의 95번째 백분위수, 1초 값의 최댓값을 Mbps 로 낸다. 바이트에서 패킷마다 이더넷 머리 14바이트를 뺀다.

```text
python tools/host-cost/hostupload.py --windows windows.txt --upload upload.csv
```

구간 양끝에서 2초 안에 표본이 없거나, 이웃한 표본의 간격이 0 이하이거나 2초를 넘거나, 카운터가 줄면 그 구간은 `-` 다.

## 시험

```text
python -m pytest -q -p no:cacheprovider tools/host-cost
```
