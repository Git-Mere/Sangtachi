cmake_minimum_required(VERSION 3.20)

# OpenSSL (ADR 0050 결정 12). Windows 는 저장소 루트의 vcpkg.json 으로 받아 정적 링크한다. 개발 셸(scripts/vsdevshell.ps1)이
# VCPKG_ROOT 를 Visual Studio 에 들어 있는 vcpkg 로 둔다. 그 툴체인 파일은 project() 전에 정해야 한다.
# Linux 는 배포판의 OpenSSL 3 을 쓴다(빌드에 libssl-dev).
if(CMAKE_HOST_WIN32 AND NOT DEFINED CMAKE_TOOLCHAIN_FILE)
    if(NOT DEFINED ENV{VCPKG_ROOT})
        message(FATAL_ERROR "VCPKG_ROOT is not set. Configure from the Visual Studio developer shell (scripts/vsdevshell.ps1). OpenSSL comes from vcpkg.json (ADR 0050)")
    endif()
    # 툴체인 파일은 첫 설정에서만 읽힌다. vcpkg 전에 설정한 빌드 폴더는 OpenSSL 을 찾지 못하므로 그 이유를 말하고 멈춘다.
    if(DEFINED CACHE{CMAKE_CXX_COMPILER})
        message(FATAL_ERROR "This build folder was configured before OpenSSL came from vcpkg (ADR 0050). Configure it again from scratch: scripts/build.ps1 -Fresh, or cmake --fresh")
    endif()
    set(CMAKE_TOOLCHAIN_FILE "$ENV{VCPKG_ROOT}/scripts/buildsystems/vcpkg.cmake")
    set(VCPKG_TARGET_TRIPLET "x64-windows-static-md" CACHE STRING "")
endif()

project(Sangtachi LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

list(APPEND CMAKE_MODULE_PATH "${CMAKE_CURRENT_SOURCE_DIR}/cmake")

# 클라이언트(control/tls)와 시험의 루프백 TLS 서버가 쓴다. 가져온 대상은 찾은 디렉터리 아래에서만 보여 여기서 찾는다.
find_package(OpenSSL 3.0 REQUIRED)
include(SangtachiWarnings)

option(SANGTACHI_BUILD_TESTS "Build the Catch2 test suite" ON)

# 시험 빌드. probe200 타이머 같은 검증 전용 장치를 켠다 (architecture.md 9장).
# 켜진 빌드는 기동 시 WARN 한 줄을 남긴다.
option(SANGTACHI_TEST_BUILD "Enable verification-only instrumentation" OFF)

# ASan 시험 빌드 (roadmap.md Phase 5). 퍼즈 시험이 이 빌드에서 메모리 오류를 판정한다.
# 이 줄 아래의 모든 대상(Catch2 포함)에 같이 건다. 한 실행 파일 안에서 계측한 목적 파일과
# 계측하지 않은 목적 파일을 섞지 않는다.
option(SANGTACHI_ASAN "Build every target with AddressSanitizer (MSVC /fsanitize=address)" OFF)
if(SANGTACHI_ASAN)
    if(NOT MSVC)
        message(FATAL_ERROR "SANGTACHI_ASAN is wired for MSVC only (spec.md C-1, C-2)")
    endif()
    add_compile_options(/fsanitize=address)
    # /fsanitize=address 는 /RTC 와 같이 쓸 수 없다. CMake 의 Debug 기본 플래그가 /RTC1 을 넣는다.
    string(REGEX REPLACE "/RTC[^ ]*" "" CMAKE_CXX_FLAGS_DEBUG "${CMAKE_CXX_FLAGS_DEBUG}")
    # 증분 링크도 ASan 과 맞지 않는다. 링커가 경고하고 끈다. 경고 없이 처음부터 끈다.
    add_link_options(/INCREMENTAL:NO)
endif()

# 제어 서버 주소의 기본값 (architecture.md 3.5 기동 입력). 실행 파일에 넣는다. `--server` 가 덮어쓴다.
# 비워 두면 `--server` 가 필수다. 레포는 공개라 실제 주소를 여기에 적지 않는다. 배포용 빌드를 만드는
# 사람이 설정할 때 준다: -DSANGTACHI_DEFAULT_SERVER=<이름 또는 IPv4>[:<포트>]
# 시험 빌드(scripts/build.ps1)는 주지 않는다. 시험이 --server 없는 기동을 기동 실패로 본다.
set(SANGTACHI_DEFAULT_SERVER "" CACHE STRING "Control server compiled in as the --server default. Empty means --server is required")

# 텔레메트리 서비스 주소의 기본값 (architecture.md 3.5 기동 입력). `--telemetry` 가 덮어쓴다. 이 값도 `--telemetry` 도
# 없으면 텔레메트리를 끈다. 위 SANGTACHI_DEFAULT_SERVER 와 같이 레포에 실제 주소를 적지 않고 시험 빌드는 비워 둔다.
set(SANGTACHI_DEFAULT_TELEMETRY "" CACHE STRING "Telemetry service compiled in as the --telemetry default. Empty means telemetry is off unless --telemetry is given")

# 서버 공개키 고정값의 기본값 (architecture.md 3.5 기동 입력, control_plane.md 3.6 TLS). `--server-pin` 이 덮어쓴다. 비워 두면
# `--server-pin` 이 필수다. 위 두 주소와 같이 레포에 실제 값을 적지 않고 시험 빌드는 비워 둔다. 시험 장치가 시험 인증서의
# 고정값을 인자로 준다.
set(SANGTACHI_SERVER_PIN "" CACHE STRING "Server public key pin (sha256//<base64>) compiled in as the --server-pin default. Empty means --server-pin is required")

# 배포 빌드의 관리자 권한 요구 (architecture.md 3.5 기동 입력, windows-prereq.md 1절). 켜면 실행 파일에
# requireAdministrator 매니페스트를 넣는다. 탐색기에서 더블클릭하면 UAC 창이 뜬다. 관리자가 아닌 셸에서 띄우면
# Windows 가 프로세스를 만들지 않는다. 시험 빌드는 켜지 않는다. 시험이 관리자가 아닌 셸에서 --no-adapter 로 띄운다.
option(SANGTACHI_REQUIRE_ADMIN "Embed a requireAdministrator manifest (distribution builds only)" OFF)

# GUI 실행 파일 sangtachi_gui (architecture.md 3.5 GUI 실행 파일, ADR 0034). 켤 때만 Qt 6 Widgets 를 찾는다. 기본
# 빌드와 시험 빌드는 Qt 없이 돈다. Qt 의 자리는 설정할 때 CMAKE_PREFIX_PATH 로 준다. 켜면 SANGTACHI_DEFAULT_SERVER 가
# 필요하다.
option(SANGTACHI_BUILD_GUI "Build the Qt Widgets GUI executable sangtachi_gui (needs Qt 6 and SANGTACHI_DEFAULT_SERVER)" OFF)

add_subdirectory(client)

if(SANGTACHI_BUILD_TESTS)
    enable_testing()
    add_subdirectory(tests)
endif()
