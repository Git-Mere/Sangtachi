# 스트레치 실측 묶음: 가정망 대 가정망 10회, Windows GUI 끼리 수락 흐름

## 무엇을 했나

- `required-test.md` 의 남은 둘을 친구와 한 세션으로 했다. 친구 PC `F`(친구 집 가정망)가 호스트, 이 PC(내 집 Wi-Fi)가 플레이어다
- 친구 키트는 `Release-p9`(`3f17618`) 콘솔 실행 파일에 `host.cmd`(서버와 텔레메트리 주소를 넘긴다), 로그를 묶는 `collect.cmd`, VC++ 런타임 DLL
  다섯을 더한 것과 GUI 배포물이다. 콘솔 빌드에는 서버 고정값만 들어 있고 VC++ 런타임은 동적이다. 키트는 레포 밖 `C:\me\build\s5-field-temp\` 다
- 가정망 대 가정망 10회는 git 이 무시하는 `.prime/p9-field/field_pc_join.py` 로 돌았다. 친구가 호스트를 한 번 띄워 두고 요청마다 `approve` 했다.
  묶음 줄 `home-home` 을 `tools/tm-analysis/local/batches-s5.txt` 에 더했다
- 보고서와 원본은 git 이 무시하는 `field-test/2026-12-03/`(`home-home-s5.md`, `gui-accept.md`)에 있다
- `required-test.md` 에서 끝난 항목을 지우고, `plan.md` 를 텔레메트리 판정만 남도록 고쳤다

## 결과

**가정망 대 가정망 10회 (2026-12-04 04:56~05:14 UTC).** 10/10 `CONNECTED`, 끝점은 모두 상대의 공인 주소다. 텔레메트리 업로드 실패는
양쪽 0 이다. 판정 값은 텔레메트리로 낸다. 로그로 본 예비 값은 아래와 같다.

| 쪽 | RTT 중앙값 (사분위) | 손실 |
|----|---------------------|------|
| 이 PC (플레이어) | 65.5 ms (37.8~94.5), n = 57 | 0/348 |
| 친구 (호스트) | 45.7 ms (34.1~83.9), n = 58 | 0/163 |

- 이 PC 쪽 RTT 는 2026-11-23 같은 환경의 이 PC 로그 값 25.3 ms 보다 높다. 원인은 보지 않았다
- 연결까지의 시간(10.6~36.0초)은 친구의 수락 대기가 들어 있어 견주지 않는다
- 친구가 처음에 실행 파일을 바로 눌러 `args.invalid reason=missing_server` 로 멈췄다. `host.cmd` 로 다시 띄웠다

**Windows GUI 끼리 수락 흐름 (05:17~05:20 UTC).** 통과. 친구 GUI 가 호스트, 이 PC GUI 가 플레이어다. 친구가 참가 요청 줄의 남은 초가
줄어드는 것을 보고 `Accept` 를 눌렀고, 소유자가 멤버 목록에 자기 줄을 봤다. 플레이어 로그는 `CONNECTED` 와 두 멤버의 `roster` 줄이고,
로컬 기록은 `establish` `OK`, `end` `CLOSED` 다. 화면 캡처는 없다. 플레이어의 수락 대기 상태 줄은 보고받지 않았다

## 리뷰

- 크로스 모델 리뷰(GPT-6.1 Sol, 수치와 원본 로그의 대조, 한영 일치, `plan.md`·`required-test.md`·`roadmap.md`·분석 도구 README 와의 일치, 공개 레포 노출)
  - 1회차 warn: `plan.md` 의 `--load` 에 `--batches` 가 없어 기본 묶음 파일로 배정된다. 반영했다
  - 2회차: LGTM
