# GUI 실행 파일 아이콘

## 무엇을 했나

- `client/res/sangtachi.ico` 와 `client/res/sangtachi_gui.rc` 를 더했다. `.rc` 는 아이콘을 `IDI_ICON1` 로 넣는다. Qt 는 Windows 에서 이 이름의 리소스를 창 아이콘으로도 쓴다
- `client/CMakeLists.txt` 의 `sangtachi_gui` 소스에 `.rc` 를 더했다. 콘솔 실행 파일에는 넣지 않았다
- `architecture.md` 3.5 GUI 실행 파일 아래에 아이콘 문단을 더했다

## 결정

- 소유자가 고른 그림은 소유자 블로그의 손글씨 서명 "Mere" 다(`C:\me\Blog\Blog\assets\images\profile_photo.png`, 400×400, 투명 배경). 상타치 전용 그림이 아니라는 점을 알고 골랐다
- 블로그의 `favicon.ico` 는 16×16 한 장뿐이라 쓰지 않았다. PNG 에서 16, 24, 32, 48, 64, 256 px 를 새로 만들었다
- 검은 글씨에 투명 배경이라 어두운 작업 표시줄에서 안 보인다. 흰 둥근 사각형을 깔았다
- 32 px 이하에서는 획이 사라져 획을 굵게 했다. 16 px 에서는 글자가 읽히지 않는다. 받아들였다
- 창 안에는 그림을 두지 않는다. Qt 그림 플러그인(`imageformats`, `iconengines`)이 필요 없어 `package-gui.ps1` 과 배포물 구성은 그대로다
- 아이콘은 Pillow 로 한 번 만들었다. 생성 스크립트는 레포에 두지 않는다

## 검증

- 레포 밖 임시 폴더에 GUI Release 빌드를 했다(Qt 6.12.0 msvc2022_64). RC 단계가 돌았고, 실행 파일에서 꺼낸 연결 아이콘이 이 그림이었다
- GUI 창을 띄워 창 아이콘을 눈으로 본 것은 아니다
- `scripts/test.ps1` 기본 실행이 모두 통과했다
- 문서 게이트 `VERDICT: pass`

## 리뷰

- 크로스 모델 리뷰(GPT-6.1 Sol, staged diff): `LGTM - no blockers`. 렌즈는 정확성, 보안, 견고성, 빌드 연결(CMake, `.rc` 경로, Qt 창 아이콘, Linux 빌드), 문서와 코드의 일치다
