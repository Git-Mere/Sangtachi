# 클라이언트 (spec.md C-1, C-2: Windows 10/11 x64 와 Ubuntu 24.04 이상 x64 콘솔, C++20. MSVC 와 g++)
#
# sangtachi_core  main() 을 뺀 전부. 시험 실행 파일이 이것을 링크한다.
# sangtachi_client  main() 과 프로세스 본체(src/client_process.cpp)를 얹은 실행 파일.
# sangtachi_gui     SANGTACHI_BUILD_GUI 일 때만. 같은 본체를 작업 스레드에서 돌리는 Qt 창 실행 파일.
#
# main() 을 라이브러리에 넣지 않는 이유는 Catch2 가 자기 main() 을 제공하기 때문이다.
# 두 개가 같이 링크되면 시험 실행 파일이 만들어지지 않는다.

# 대상은 Windows 와 Linux 콘솔이다 (spec.md C-1, C-2, ADR 0035). 다른 곳에서는 설정 단계에서 멈춘다.
#
# OS 헤더를 포함하는 원본은 src/platform/ 아래에 OS 마다 있다. 짝이 없는 OS 를 그대로 설정하면
# 원본 목록과 링크 목록이 없는 API 를 가리킨 채 빌드가 진행된다.
if(NOT WIN32 AND NOT CMAKE_SYSTEM_NAME STREQUAL "Linux")
    message(FATAL_ERROR
        "Sangtachi client targets Windows 10/11 x64 and the Linux console only (spec.md C-1, C-2). "
        "Platform sources live under client/src/platform/{win32,posix,linux}/. "
        "See docs/kor/decisions/0035-linux-콘솔-클라이언트.md")
endif()

add_library(sangtachi_core STATIC)

target_include_directories(sangtachi_core PUBLIC
    ${CMAKE_CURRENT_SOURCE_DIR}/include
)

# OpenSSL 3 (ADR 0050 결정 12). control/tls 만 쓴다. 헤더는 공개 헤더에 들이지 않는다. 찾는 것은 최상위 CMakeLists.txt 다.
target_link_libraries(sangtachi_core
    PRIVATE sangtachi_warnings
    PRIVATE OpenSSL::SSL OpenSSL::Crypto
)

# OS 라이브러리는 플랫폼 조건 아래 둔다. 링크 목록이 어느 플랫폼의 것인지를 파일에 드러내는 것이
# 이 조건의 일이다.
if(WIN32)
    target_link_libraries(sangtachi_core
        PUBLIC ws2_32   # Winsock2 (src/platform/win32/wsa.cpp, udp_socket.cpp)
        PUBLIC bcrypt   # CNG SHA-256 (src/platform/win32/hash.cpp)
        PUBLIC iphlpapi # IP Helper 인터페이스 열거와 경로 조회 (src/platform/win32/interfaces.cpp)
    )
else()
    # std::thread 와 신호 스레드(src/platform/posix/console_ctrl.cpp)가 pthread 를 쓴다.
    find_package(Threads REQUIRED)
    target_link_libraries(sangtachi_core PUBLIC Threads::Threads)
endif()

# Wintun 은 Windows 의 어댑터다. Linux 는 커널의 TUN 을 쓰므로 받을 것이 없다 (ADR 0035).
if(WIN32)
    # Wintun 배포물 (windows-prereq.md 4절). 설정할 때 받아서 판정한다. 판정을 지나지 못하면 설정이 멈춘다.
    include(Wintun)
    sangtachi_fetch_wintun()

    # 실행 시 확인의 기대값. 값의 출처는 cmake/Wintun.cmake 하나이고 여기서 헤더로 옮긴다.
    file(CONFIGURE OUTPUT "${CMAKE_CURRENT_BINARY_DIR}/generated/sangtachi/wintun_expected.hpp"
         CONTENT "#pragma once\n\n// cmake/Wintun.cmake 에서 만든다. 고치지 않는다.\n\n#include <string_view>\n\nnamespace sangtachi::platform {\ninline constexpr std::string_view kWintunDllSha256 = \"@SANGTACHI_WINTUN_DLL_SHA256@\";\n}  // namespace sangtachi::platform\n"
         @ONLY)
    target_include_directories(sangtachi_core PRIVATE
        "${CMAKE_CURRENT_BINARY_DIR}/generated"
        "${SANGTACHI_WINTUN_INCLUDE}"
    )
endif()

add_subdirectory(src)

add_executable(sangtachi_client
    src/main.cpp
    src/client_process.cpp
)

# 시험 빌드 장치는 실행 파일에만 컴파일한다. core 에 넣지 않는다 (testbuild/instrument.hpp, ADR 0023).
if(SANGTACHI_TEST_BUILD)
    target_compile_definitions(sangtachi_client PRIVATE SANGTACHI_TEST_BUILD)
    target_sources(sangtachi_client PRIVATE src/testbuild/instrument.cpp)
endif()

target_link_libraries(sangtachi_client
    PRIVATE sangtachi_core
    PRIVATE sangtachi_warnings
)

# 생성 헤더의 문자열 리터럴에 그대로 들어가므로 이름, IPv4, 포트에 쓰는 글자만 받는다. 형식 검사 자체는 기동 시
# parse_args 가 한다. 여기서는 따옴표나 역슬래시가 C++ 원본을 깨뜨리는 것만 막는다.
if(NOT SANGTACHI_DEFAULT_SERVER MATCHES "^[A-Za-z0-9.:-]*$")
    message(FATAL_ERROR "SANGTACHI_DEFAULT_SERVER may only contain letters, digits, '.', '-' and ':' (got '${SANGTACHI_DEFAULT_SERVER}')")
endif()

# --server 의 기본값 (architecture.md 3.5). 값의 출처는 최상위 CMakeLists.txt 의 SANGTACHI_DEFAULT_SERVER
# 하나다. 실행 파일에만 넣는다. core 를 링크하는 시험 실행 파일은 이 값을 모른다. 형식 검사는 기동 시
# parse_args 가 --server 와 같은 규칙으로 한다.
file(CONFIGURE OUTPUT "${CMAKE_CURRENT_BINARY_DIR}/generated_client/sangtachi/default_server.hpp"
     CONTENT "#pragma once\n\n// client/CMakeLists.txt 에서 만든다. 고치지 않는다.\n\n#include <string_view>\n\nnamespace sangtachi {\ninline constexpr std::string_view kDefaultServer = \"@SANGTACHI_DEFAULT_SERVER@\";\n}  // namespace sangtachi\n"
     @ONLY)

if(NOT SANGTACHI_DEFAULT_TELEMETRY MATCHES "^[A-Za-z0-9.:-]*$")
    message(FATAL_ERROR "SANGTACHI_DEFAULT_TELEMETRY may only contain letters, digits, '.', '-' and ':' (got '${SANGTACHI_DEFAULT_TELEMETRY}')")
endif()

# --telemetry 의 기본값 (architecture.md 3.5). 규칙은 위 SANGTACHI_DEFAULT_SERVER 와 같다. 비우면 --telemetry 가 없을 때
# 텔레메트리를 끈다.
file(CONFIGURE OUTPUT "${CMAKE_CURRENT_BINARY_DIR}/generated_client/sangtachi/default_telemetry.hpp"
     CONTENT "#pragma once\n\n// client/CMakeLists.txt 에서 만든다. 고치지 않는다.\n\n#include <string_view>\n\nnamespace sangtachi {\ninline constexpr std::string_view kDefaultTelemetry = \"@SANGTACHI_DEFAULT_TELEMETRY@\";\n}  // namespace sangtachi\n"
     @ONLY)
# 서버 공개키 고정값의 기본값 (architecture.md 3.5, control_plane.md 3.6). 규칙은 위 SANGTACHI_DEFAULT_SERVER 와 같다.
# 비우면 --server-pin 이 필수다. 형식 검사는 기동 시 parse_args 가 --server-pin 과 같은 규칙으로 한다.
if(NOT SANGTACHI_SERVER_PIN MATCHES "^[A-Za-z0-9+/=]*$")
    message(FATAL_ERROR "SANGTACHI_SERVER_PIN may only contain letters, digits, '+', '/' and '=' (got '${SANGTACHI_SERVER_PIN}')")
endif()
file(CONFIGURE OUTPUT "${CMAKE_CURRENT_BINARY_DIR}/generated_client/sangtachi/default_server_pin.hpp"
     CONTENT "#pragma once\n\n// client/CMakeLists.txt 에서 만든다. 고치지 않는다.\n\n#include <string_view>\n\nnamespace sangtachi {\ninline constexpr std::string_view kDefaultServerPin = \"@SANGTACHI_SERVER_PIN@\";\n}  // namespace sangtachi\n"
     @ONLY)
target_include_directories(sangtachi_client PRIVATE "${CMAKE_CURRENT_BINARY_DIR}/generated_client")

# 배포 빌드의 관리자 권한 요구. 근거는 최상위 CMakeLists.txt 의 SANGTACHI_REQUIRE_ADMIN 에 있다.
if(SANGTACHI_REQUIRE_ADMIN)
    target_link_options(sangtachi_client PRIVATE "/MANIFESTUAC:level='requireAdministrator'")
endif()

# GUI 실행 파일 (architecture.md 3.5 GUI 실행 파일, ADR 0034). 콘솔 실행 파일과 같은 폴더에 생겨 아래의 세 파일을
# 같이 쓴다. Qt 는 이 대상에만 링크한다. core 와 시험 실행 파일은 Qt 를 모른다.
if(SANGTACHI_BUILD_GUI)
    # 창에 서버 칸이 없고 인자도 받지 않으므로 기본값이 없으면 늘 기동 실패다 (ADR 0034).
    if(SANGTACHI_DEFAULT_SERVER STREQUAL "")
        message(FATAL_ERROR "SANGTACHI_BUILD_GUI needs -DSANGTACHI_DEFAULT_SERVER=<name or IPv4>[:<port>]. The GUI has no server field (ADR 0034)")
    endif()
    if(SANGTACHI_SERVER_PIN STREQUAL "")
        message(FATAL_ERROR "SANGTACHI_BUILD_GUI needs -DSANGTACHI_SERVER_PIN=sha256//<base64>. The GUI takes no arguments (ADR 0034, ADR 0050)")
    endif()
    find_package(Qt6 REQUIRED COMPONENTS Widgets)

    add_executable(sangtachi_gui WIN32
        src/ui/gui_main.cpp
        src/ui/main_window.cpp
        src/client_process.cpp
        res/sangtachi_gui.rc
    )
    if(SANGTACHI_TEST_BUILD)
        target_compile_definitions(sangtachi_gui PRIVATE SANGTACHI_TEST_BUILD)
        target_sources(sangtachi_gui PRIVATE src/testbuild/instrument.cpp)
    endif()
    target_link_libraries(sangtachi_gui
        PRIVATE sangtachi_core
        PRIVATE sangtachi_warnings
        PRIVATE Qt6::Widgets
    )
    # 텔레메트리 레코드의 `ui` 가 `gui` 다 (architecture.md 6.3). client_process.cpp 가 본다.
    target_compile_definitions(sangtachi_gui PRIVATE SANGTACHI_GUI_BUILD)
    # Qt 의 emit, signals, slots 매크로를 끈다. log.hpp 의 sangtachi::emit 을 Qt 의 emit 매크로가 지운다.
    target_compile_definitions(sangtachi_gui PRIVATE QT_NO_KEYWORDS)
    target_include_directories(sangtachi_gui PRIVATE "${CMAKE_CURRENT_BINARY_DIR}/generated_client")
    if(SANGTACHI_REQUIRE_ADMIN)
        target_link_options(sangtachi_gui PRIVATE "/MANIFESTUAC:level='requireAdministrator'")
    endif()
endif()

# 실행 파일 옆에 두는 것 셋 (architecture.md 7장 어댑터 수명). 클라이언트는 wintun.dll 을 실행 파일의
# 폴더에서만 불러오고, 서브넷 충돌 검사와 방화벽 규칙은 같은 폴더의 스크립트를 부른다.
#
# configure_file 로 둔다. 원본이 바뀌면 CMake 가 다시 설정하면서 다시 복사한다. 링크 뒤에 복사하면
# 스크립트만 고친 빌드가 낡은 판정을 실행 파일 옆에 남긴다. 실행 파일은 Ninja 에서 이 폴더에 생긴다.
#
# Linux 는 옆에 둘 파일이 없다. TUN 은 커널에 있고, 서브넷 검사는 클라이언트가 직접 하고, 방화벽은 만지지 않는다 (ADR 0035).
if(WIN32)
    configure_file("${SANGTACHI_WINTUN_DLL}" "${CMAKE_CURRENT_BINARY_DIR}/wintun.dll" COPYONLY)
    configure_file("${PROJECT_SOURCE_DIR}/tools/winprereq/Test-SubnetOverlap.ps1"
                   "${CMAKE_CURRENT_BINARY_DIR}/Test-SubnetOverlap.ps1" COPYONLY)
    configure_file("${PROJECT_SOURCE_DIR}/tools/winprereq/Initialize-FirewallRules.ps1"
                   "${CMAKE_CURRENT_BINARY_DIR}/Initialize-FirewallRules.ps1" COPYONLY)
endif()
