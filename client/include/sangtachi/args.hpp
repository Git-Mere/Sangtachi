#pragma once

// 기동 인자 파싱 (architecture.md 3.5 기동 입력).
//
// 이 파일은 형식과 필수 여부를 판정한다. 필수 판정은 architecture.md 3.5 표의 "필수" 열이
// 정한다. 이 코드는 Phase 4 이후의 열을 따른다.
//
// | 입력 | 필수 | 없거나 어긋나면 |
// |------|------|-----------------|
// | `--server` | 빌드에 넣은 기본 주소가 없으면 예 | MissingServer |
// | `--server-pin` | 빌드에 넣은 기본 고정값이 없으면 예. 제어 서버 주소가 늘 있으므로 늘 필요하다 | MissingPin |
// | `--room` | `player` 는 항상 | MissingRoom |
// | `--room` 을 `host` 에 | 주면 기동 실패 | RoomWithHost |
// | `--room` 을 역할 없이 | 주면 기동 실패 | RoomWithoutRole |
//
// 필수 판정의 순서는 위 표의 순서다. 문서는 순서를 정하지 않는다.
//
// `--name` 은 필수가 아니다. 없으면 부르는 쪽이 make_default_name 으로 기본 이름을 만든다.
//
// 역할은 어느 구간에서나 없어도 기동하고, 그때는 로비에서 시작한다.
//
// 형식 검사는 그 구간에서 값을 쓰지 않아도 한다. 미루면 Phase 1 에서 통과한 입력이
// Phase 3 에서야 거부되고, 그 사이 시험이 어느 형식으로 돌았는지 기록에서 읽을 수 없다.
//
// 옵션은 `--이름 값` 꼴만 받는다. `--이름=값` 은 알 수 없는 인자다. 값이 없는 스위치는 `--no-adapter`
// 하나다. 뒤에 값을 주면 그 값은 역할 자리의 위치 인자로 읽힌다. 한 가지 꼴만 받으면
// 시험이 볼 경우의 수가 반으로 준다.

#include "sangtachi/control/tls.hpp"

#include <cstddef>
#include <cstdint>
#include <functional>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <vector>

namespace sangtachi {

// 제어 평면 기본 포트. control_plane.md 2.6 상수의 CONTROL_PORT 다.
inline constexpr std::uint16_t kControlPort = 8000;

// 텔레메트리 서비스 기본 포트. architecture.md 3.4 텔레메트리 서비스의 8001 이다.
inline constexpr std::uint16_t kTelemetryPort = 8001;

enum class Role {
    None,    // 주지 않았다. 로비에서 시작한다 (architecture.md 3.5)
    Host,
    Player,
};

// 이름 또는 IPv4 리터럴과 포트. 해석하지 않은 값이다.
//
// 이름 해석은 [control] 스레드와 기동 시 STUN 해석이 맡는다 (concurrency.md 8장,
// architecture.md 3.5). 여기서는 적은 그대로 들고 있는다.
struct HostPort {
    std::string host;
    std::uint16_t port = 0;
};

struct Args {
    Role role = Role::None;
    std::optional<HostPort> server;
    std::optional<std::string> room;   // control_plane.md 2.1 대로 대문자로 정규화한 값
    std::vector<HostPort> stun;        // 비어 있으면 architecture.md 3.5 의 기본 목록
    // 표시 이름. control_plane.md 2.7 의 형식을 지난 값이고 대소문자는 받은 그대로다.
    // 이 프로세스의 모든 방 만들기와 참가가 이 이름으로 시작한다. 로비 명령 name 이 바꾼다.
    std::optional<std::string> name;
    // `--no-adapter`. 가상 어댑터를 만들지 않는다 (architecture.md 3.5, 7장 어댑터 수명).
    bool no_adapter = false;
    // 텔레메트리 서비스 주소 (architecture.md 3.5). 이 인자도 빌드 기본값도 없으면 비어 있고 텔레메트리를 끈다.
    std::optional<HostPort> telemetry;
    // 서버 공개키 고정값 (architecture.md 3.5, control_plane.md 3.6). 제어 서버와 텔레메트리 서비스가 같이 쓴다.
    // 성공한 결과에는 늘 있다.
    std::optional<control::tls::Pin> server_pin;
};

// 실패 이유. 로그에 싣는 값이라 토큰이 바뀌면 시험도 같이 낡는다.
//
// 포트 관련 둘은 뜻이 다르다. MissingPort 는 포트 자리가 아예 없는 것이고
// (`--stun a.example`), BadPort 는 자리는 있는데 값이 틀린 것이다 (`--stun a.example:`,
// `a.example:0`, `a.example:65536`). 한 토큰에 둘을 담으면 로그만 보고 어느 쪽인지
// 알 수 없다.
enum class ArgError {
    None,
    UnknownOption,
    MissingValue,
    BadRole,
    ExtraPositional,
    BadRoom,
    RoomWithHost,
    BadHost,
    BadPort,
    MissingPort,
    MissingServer,    // --server 도 빌드에 넣은 기본 주소도 없다
    MissingRoom,      // player 인데 --room 이 없다
    RoomWithoutRole,  // 역할 없이 --room 을 줬다. Phase 3 이후 기동 실패다
    BadName,          // --name 이 control_plane.md 2.7 의 형식이 아니다
    BadPin,           // --server-pin 이나 빌드에 넣은 고정값이 control_plane.md 3.6 의 형식이 아니다
    MissingPin,       // --server-pin 도 빌드에 넣은 기본 고정값도 없다
};

// 로그와 시험이 쓰는 고정 토큰.
[[nodiscard]] std::string_view to_token(ArgError error) noexcept;

struct ParseResult {
    std::optional<Args> args;          // 성공일 때만 값이 있다
    ArgError error = ArgError::None;
    std::string offending;             // 문제가 된 인자 원문. 성공이면 비어 있다

    [[nodiscard]] bool ok() const noexcept { return args.has_value(); }
};

// 프로그램 이름을 뺀 인자열을 읽는다.
//
// 같은 인자를 두 번 주면 --stun 은 목록에 쌓이고 나머지는 마지막 값이 이긴다.
//
// default_server 는 빌드에 넣은 제어 서버 주소다 (CMake 의 SANGTACHI_DEFAULT_SERVER). --server 가
// 없을 때만 쓰고 --server 와 같은 형식 검사를 한다. 비어 있으면 --server 가 필수다.
// default_telemetry 는 빌드에 넣은 텔레메트리 서비스 주소다 (CMake 의 SANGTACHI_DEFAULT_TELEMETRY). --telemetry
// 가 없을 때만 쓰고 같은 형식 검사를 한다. 틀리면 기동 실패다. 둘 다 없으면 Args::telemetry 가 비어 있다.
// default_pin 은 빌드에 넣은 서버 공개키 고정값이다 (CMake 의 SANGTACHI_SERVER_PIN). --server-pin 이 없을 때만 쓰고
// 같은 형식 검사(control::tls::parse_pin)를 한다. 비어 있으면 --server-pin 이 필수다.
[[nodiscard]] ParseResult parse_args(std::span<const std::string_view> argv,
                                     std::string_view default_server = {},
                                     std::string_view default_telemetry = {},
                                     std::string_view default_pin = {});

// 기본 표시 이름의 꼴. `user_` 뒤에 ASCII 소문자와 숫자 8자다. 붙임표는 control_plane.md 2.7 의
// 문자 집합에 없어서 밑줄을 쓴다.
inline constexpr std::string_view kDefaultNamePrefix = "user_";
inline constexpr std::size_t kDefaultNameSuffixLength = 8;

// 난수 바이트를 채운다. 다 채웠으면 참이다. 제품 경로는 platform::random_bytes 다.
using NameRandomFn = std::function<bool(std::span<std::byte>)>;

// `--name` 이 없을 때의 표시 이름을 만든다. 난수원이 실패하면 값이 없다.
//
// 글자마다 바이트 하나를 쓰고, 36 의 배수(252) 이상인 바이트는 버리고 다시 뽑는다. 그래야 36 글자가
// 같은 확률로 나온다.
[[nodiscard]] std::optional<std::string> make_default_name(const NameRandomFn& random);

}  // namespace sangtachi
