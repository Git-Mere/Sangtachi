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

**스트레치 실측은 모두 돌았다.** 마지막 둘(가정망 대 가정망 10회, Windows GUI 끼리의 수락 흐름)은 2026-12-03 에 끝났다. 남은 것은 봉인 뒤 RTT 와 손실의 텔레메트리 판정이고
사람이 잴 것이 아니다. 그 일은 [`docs/kor/plan.md`](../docs/kor/plan.md) 가 갖는다.

**준비.** 실측 전에 `mere-galaxy` 의 Wi-Fi 절전을 끈다(`docs/kor/plan.md` 시험 기기 절). GUI 배포물은 그날 위 키트대로 만든다.

## 때가 되면 할 것

| 무엇 | 절차 | 언제 |
|------|------|------|
| 방화벽 인바운드 | 시험 4 | ADR 0002 를 다시 열 때만 |
