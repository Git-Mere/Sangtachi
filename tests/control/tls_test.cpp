#include "sangtachi/control/tls.hpp"

#include <catch2/catch_test_macros.hpp>

#include <string>
#include <string_view>

// 시험 케이스 이름은 ASCII 로만 적는다. 이유는 network/wsa_test.cpp 머리에 있다.
//
// 고정값 형식 (control_plane.md 3.6, architecture.md 3.5). 핸드셰이크와 고정값 비교는 루프백 서버로
// control/exchange_test.cpp 가 본다.

using sangtachi::control::tls::parse_pin;
using sangtachi::control::tls::Pin;

TEST_CASE("tls: pin accept table", "[control][tls]") {
    Pin zeros{};
    Pin ones{};
    ones.fill(0xFF);
    Pin counting{};
    for (std::size_t i = 0; i < counting.size(); ++i) {
        counting[i] = static_cast<std::uint8_t>(i);
    }
    struct Case {
        std::string text;
        Pin value;
        std::string_view why;
    };
    const Case cases[] = {
        {"sha256//" + std::string(43, 'A') + "=", zeros, "all zero bytes"},
        {"sha256//" + std::string(42, '/') + "8=", ones, "all 0xFF bytes use / and the last spare bits are zero"},
        // python: base64.b64encode(bytes(range(32)))
        {"sha256//AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8=", counting, "bytes 0..31"},
    };
    for (const auto& c : cases) {
        INFO("why=" << c.why);
        const auto pin = parse_pin(c.text);
        REQUIRE(pin.has_value());
        REQUIRE(*pin == c.value);
    }
}

TEST_CASE("tls: pin reject table", "[control][tls]") {
    const std::string body43(43, 'A');
    struct Case {
        std::string text;
        std::string_view why;
    };
    const Case cases[] = {
        {"", "empty"},
        {"sha256//", "prefix only"},
        {body43 + "=", "no prefix"},
        {"SHA256//" + body43 + "=", "the prefix is lower case"},
        {"sha256/" + body43 + "=", "one slash"},
        {"sha1//" + body43 + "=", "another hash name"},
        {"sha256//" + body43, "no padding (43 characters)"},
        {"sha256//" + std::string(42, 'A') + "==", "two padding characters is 31 bytes"},
        {"sha256//" + body43 + "A=", "45 characters"},
        {"sha256//" + std::string(44, 'A') + "=", "48 bytes worth"},
        {"sha256//" + std::string(42, '/') + "9=", "spare bits are not zero"},
        {"sha256//" + std::string(42, '/') + "/=", "spare bits are not zero (last character /)"},
        {"sha256//-" + std::string(42, 'A') + "=", "URL alphabet minus"},
        {"sha256//_" + std::string(42, 'A') + "=", "URL alphabet underscore"},
        {" sha256//" + body43 + "=", "leading space"},
        {"sha256//" + body43 + "= ", "trailing space"},
        {"sha256//" + body43 + "=\n", "trailing newline"},
        {"sha256//" + std::string(21, 'A') + " " + std::string(21, 'A') + "=", "space inside"},
        {"sha256//" + std::string(42, 'A') + "=A", "padding in the middle"},
        {"sha256//" + std::string("A\0", 2) + std::string(41, 'A') + "=", "embedded NUL"},
    };
    for (const auto& c : cases) {
        INFO("why=" << c.why << " text=[" << c.text << "]");
        REQUIRE_FALSE(parse_pin(c.text).has_value());
    }
}
