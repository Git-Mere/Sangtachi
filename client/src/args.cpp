#include "sangtachi/args.hpp"

#include "sangtachi/network/endpoint.hpp"
#include "sangtachi/tunnel/packet.hpp"

#include <array>
#include <cstddef>
#include <cstdint>
#include <optional>
#include <span>
#include <string>
#include <string_view>

namespace sangtachi {
namespace {

using network::parse_ipv4;
using network::parse_port;

constexpr bool is_ascii_digit(char c) noexcept {
    return c >= '0' && c <= '9';
}

constexpr bool is_ascii_letter(char c) noexcept {
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z');
}

// control_plane.md 2.1 room_id 의 알파벳. I, O, 0, 1 이 없다.
constexpr std::string_view kRoomAlphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
constexpr std::size_t kRoomLength = 6;

// ASCII 소문자만 대문자로 바꾼다. ASCII 밖 바이트는 그대로 두고, 그러면 아래 알파벳
// 검사에서 걸린다. 로캘에 기대는 변환을 쓰지 않는다.
std::string to_ascii_upper(std::string_view text) {
    std::string out(text);
    for (char& c : out) {
        if (c >= 'a' && c <= 'z') {
            c = static_cast<char>(c - 'a' + 'A');
        }
    }
    return out;
}

// control_plane.md 2.1 room_id 의 정규화와 검사.
std::optional<std::string> normalize_room(std::string_view text) {
    if (text.size() != kRoomLength) {
        return std::nullopt;
    }
    std::string upper = to_ascii_upper(text);
    for (const char c : upper) {
        if (kRoomAlphabet.find(c) == std::string_view::npos) {
            return std::nullopt;
        }
    }
    return upper;
}

// 호스트. IPv4 리터럴이거나 이름이다.
//
// 이름 규칙은 라벨마다 1~63자, 전체 253자 이하, 글자·숫자·붙임표만이다. 거기에 더해
// **마지막 라벨이 전부 숫자면 거부한다.** 그런 값은 리터럴로도 실패하고 이름으로도 풀 수
// 없다. 이 검사가 없으면 999.999.999.999 가 이름으로 통과해 Phase 3 의 해석 실패로
// 미뤄진다.
bool is_valid_host(std::string_view text) {
    if (text.empty() || text.size() > 253) {
        return false;
    }
    if (parse_ipv4(text)) {
        return true;  // 리터럴이면 아래 이름 규칙을 보지 않는다
    }

    // 마지막 라벨. 점이 없으면 문자열 전체다.
    const std::size_t last_dot = text.rfind('.');
    const std::string_view last_label =
        (last_dot == std::string_view::npos) ? text : text.substr(last_dot + 1);
    if (!last_label.empty()) {
        bool all_digits = true;
        for (const char c : last_label) {
            if (!is_ascii_digit(c)) {
                all_digits = false;
                break;
            }
        }
        if (all_digits) {
            return false;
        }
    }
    std::size_t label_len = 0;
    char previous = 0;
    for (std::size_t i = 0; i < text.size(); ++i) {
        const char c = text[i];
        if (c == '.') {
            if (label_len == 0 || previous == '-') {
                return false;  // 빈 라벨이거나 붙임표로 끝났다
            }
            label_len = 0;
            previous = c;
            continue;
        }
        if (!is_ascii_letter(c) && !is_ascii_digit(c) && c != '-') {
            return false;
        }
        if (label_len == 0 && c == '-') {
            return false;  // 라벨이 붙임표로 시작했다
        }
        ++label_len;
        if (label_len > 63) {
            return false;
        }
        previous = c;
    }
    return label_len != 0 && previous != '-';
}

struct HostPortParse {
    std::optional<HostPort> value;
    ArgError error = ArgError::None;
};

// "<호스트>[:<포트>]" 를 읽는다. 포트가 없으면 default_port 를 쓰고, require_port 가
// 참이면 포트 없는 입력을 거부한다.
HostPortParse parse_host_port(std::string_view text, std::uint16_t default_port,
                              bool require_port) {
    const std::size_t colon = text.find(':');
    const std::string_view host = text.substr(0, colon);

    if (!is_valid_host(host)) {
        return {std::nullopt, ArgError::BadHost};
    }
    if (colon == std::string_view::npos) {
        if (require_port) {
            return {std::nullopt, ArgError::MissingPort};
        }
        return {HostPort{std::string(host), default_port}, ArgError::None};
    }

    const auto port = parse_port(text.substr(colon + 1));
    if (!port || *port == 0) {
        return {std::nullopt, ArgError::BadPort};  // 인자의 포트는 1~65535 다
    }
    return {HostPort{std::string(host), *port}, ArgError::None};
}

ParseResult fail(ArgError error, std::string_view offending) {
    ParseResult result;
    result.error = error;
    result.offending = std::string(offending);
    return result;
}

}  // namespace

std::string_view to_token(ArgError error) noexcept {
    switch (error) {
        case ArgError::None:            return "none";
        case ArgError::UnknownOption:   return "unknown_option";
        case ArgError::MissingValue:    return "missing_value";
        case ArgError::BadRole:         return "bad_role";
        case ArgError::ExtraPositional: return "extra_positional";
        case ArgError::BadRoom:         return "bad_room";
        case ArgError::RoomWithHost:    return "room_with_host";
        case ArgError::BadHost:         return "bad_host";
        case ArgError::BadPort:         return "bad_port";
        case ArgError::MissingPort:     return "missing_port";
        case ArgError::MissingServer:   return "missing_server";
        case ArgError::MissingRoom:     return "missing_room";
        case ArgError::RoomWithoutRole: return "room_without_role";
        case ArgError::BadName:         return "bad_name";
        case ArgError::BadPin:          return "bad_pin";
        case ArgError::MissingPin:      return "missing_pin";
    }
    return "unknown";
}

ParseResult parse_args(std::span<const std::string_view> argv, std::string_view default_server,
                       std::string_view default_telemetry, std::string_view default_pin) {
    Args args;
    bool saw_positional = false;

    for (std::size_t i = 0; i < argv.size(); ++i) {
        const std::string_view token = argv[i];

        if (token.rfind("--", 0) != 0) {
            if (saw_positional) {
                return fail(ArgError::ExtraPositional, token);
            }
            if (token == "host") {
                args.role = Role::Host;
            } else if (token == "player") {
                args.role = Role::Player;
            } else {
                return fail(ArgError::BadRole, token);
            }
            saw_positional = true;
            continue;
        }

        if (token == "--no-adapter") {
            args.no_adapter = true;
            continue;
        }

        const bool takes_value =
            token == "--server" || token == "--room" ||
            token == "--stun" || token == "--name" || token == "--telemetry" ||
            token == "--server-pin";
        if (!takes_value) {
            return fail(ArgError::UnknownOption, token);
        }
        if (i + 1 >= argv.size()) {
            return fail(ArgError::MissingValue, token);
        }

        const std::string_view value = argv[++i];

        if (token == "--server") {
            auto parsed = parse_host_port(value, kControlPort, false);
            if (!parsed.value) {
                return fail(parsed.error, value);
            }
            args.server = std::move(*parsed.value);
        } else if (token == "--telemetry") {
            // 형식과 검사는 --server 와 같다 (architecture.md 3.5).
            auto parsed = parse_host_port(value, kTelemetryPort, false);
            if (!parsed.value) {
                return fail(parsed.error, value);
            }
            args.telemetry = std::move(*parsed.value);
        } else if (token == "--server-pin") {
            auto pin = control::tls::parse_pin(value);
            if (!pin) {
                return fail(ArgError::BadPin, value);
            }
            args.server_pin = *pin;
        } else if (token == "--stun") {
            auto parsed = parse_host_port(value, 0, true);
            if (!parsed.value) {
                return fail(parsed.error, value);
            }
            args.stun.push_back(std::move(*parsed.value));
        } else if (token == "--room") {
            auto room = normalize_room(value);
            if (!room) {
                return fail(ArgError::BadRoom, value);
            }
            args.room = std::move(*room);
        } else if (token == "--name") {
            // control_plane.md 2.7. 판정은 ROSTER 의 이름과 같은 함수다. 규칙을 두 벌 두지 않는다.
            // 앞뒤 공백을 지워 주지 않고 대소문자를 바꾸지 않는다.
            if (!tunnel::is_valid_name(value)) {
                return fail(ArgError::BadName, value);
            }
            args.name = std::string(value);
        }
    }

    // architecture.md 3.5 기동 입력. 방 코드는 create_room 응답으로만 생기므로 호스트가
    // 미리 정할 수 없다. 조용히 무시하면 틀린 입력이 성공으로 보인다.
    if (args.role == Role::Host && args.room) {
        return fail(ArgError::RoomWithHost, "--room");
    }
    // 역할 없이 준 방 코드는 Phase 3 이후 기동 실패다 (architecture.md 3.5, roadmap.md Phase 3).
    // 역할이 없으면 로비에서 시작하므로 그 값을 쓸 자리가 없다. 조용히 버리면 사용자는 참가한
    // 줄 안다.
    if (args.role == Role::None && args.room) {
        return fail(ArgError::RoomWithoutRole, "--room");
    }
    // player 는 방 코드가 항상 필요하다 (architecture.md 3.5 의 "필수" 열).
    if (args.role == Role::Player && !args.room) {
        return fail(ArgError::MissingRoom, "--room");
    }
    // 제어 서버 주소는 Phase 3 이후 필수다. 역할이 없어도 그렇다. DNS 해석이 기동 시
    // 한 번이고 역할 인자가 없어도 한다 (control_plane.md 8.4 의 2번). 빌드에 넣은 기본 주소가
    // 있으면 그것이 --server 를 대신한다. 형식 검사는 --server 와 같다.
    if (!args.server && !default_server.empty()) {
        auto parsed = parse_host_port(default_server, kControlPort, false);
        if (!parsed.value) {
            return fail(parsed.error, default_server);
        }
        args.server = std::move(*parsed.value);
    }
    if (!args.server) {
        return fail(ArgError::MissingServer, "--server");
    }
    // 서버 공개키 고정값 (architecture.md 3.5, control_plane.md 3.6). 제어 서버 주소가 늘 있으므로 늘 필요하다.
    // 빌드에 넣은 값은 --server-pin 이 없을 때만 쓰고 같은 형식 검사를 한다.
    if (!args.server_pin && !default_pin.empty()) {
        auto pin = control::tls::parse_pin(default_pin);
        if (!pin) {
            return fail(ArgError::BadPin, default_pin);
        }
        args.server_pin = *pin;
    }
    if (!args.server_pin) {
        return fail(ArgError::MissingPin, "--server-pin");
    }
    if (!args.telemetry && !default_telemetry.empty()) {
        auto parsed = parse_host_port(default_telemetry, kTelemetryPort, false);
        if (!parsed.value) {
            return fail(parsed.error, default_telemetry);
        }
        args.telemetry = std::move(*parsed.value);
    }

    ParseResult result;
    result.args = std::move(args);
    return result;
}

std::optional<std::string> make_default_name(const NameRandomFn& random) {
    constexpr std::string_view kAlphabet = "abcdefghijklmnopqrstuvwxyz0123456789";
    constexpr unsigned kLimit = 252;  // 36 * 7. 이 값 이상은 버린다

    // 버리는 바이트는 4/256 이다. 채우기 16번이면 256바이트에서 8자를 못 얻을 일이 사실상 없다. 상한은
    // 난수원이 늘 같은 값을 주는 고장에서 멈추지 않으려는 것이다.
    constexpr int kMaxRefills = 16;

    std::string name(kDefaultNamePrefix);
    std::array<std::byte, 16> pool{};
    std::size_t used = pool.size();
    int refills = 0;
    while (name.size() < kDefaultNamePrefix.size() + kDefaultNameSuffixLength) {
        if (used == pool.size()) {
            if (refills++ == kMaxRefills || !random || !random(pool)) {
                return std::nullopt;
            }
            used = 0;
        }
        const auto value = std::to_integer<unsigned>(pool[used++]);
        if (value < kLimit) {
            name.push_back(kAlphabet[value % kAlphabet.size()]);
        }
    }
    return name;
}

}  // namespace sangtachi
