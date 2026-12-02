#pragma once

// TLS 1.3 클라이언트 한 연결과 서버 공개키 고정값 (control_plane.md 3.6 TLS, ADR 0050 결정 4, 7).
//
// **소켓을 모른다.** OpenSSL 메모리 BIO 로 바이트만 바꾼다. 소켓 호출, 시간 제한, 중단 이벤트 확인은
// platform/tcp 가 갖고, 둘을 잇는 순서는 control/exchange 가 갖는다. 이 헤더는 OpenSSL 헤더도 들이지 않는다.
//
// 서버 인증서는 고정값 하나로만 확인한다. CA 체인, 이름, 유효 기간은 보지 않는다(3.6). 그래서 OpenSSL 의
// 인증서 확인은 끄고, 핸드셰이크가 끝난 뒤 peer_matches 로 고정값을 본다. 부르는 쪽은 그 확인 전에
// 요청 바이트를 write 하지 않는다(3.6 "요청 바이트는 고정값을 확인한 뒤에만 나간다").

#include <array>
#include <cstddef>
#include <cstdint>
#include <memory>
#include <optional>
#include <string>
#include <string_view>

namespace sangtachi::control::tls {

// 서버 인증서의 공개키 정보(SPKI) DER 의 SHA-256.
inline constexpr std::size_t kPinBytes = 32;
using Pin = std::array<std::uint8_t, kPinBytes>;

// `sha256//` 뒤에 SHA-256 의 base64 (3.6 고정값, `curl --pinnedpubkey` 와 같은 꼴).
//
// 받는 꼴은 하나다. 접두사는 소문자 그대로, base64 는 표준 알파벳(`+`, `/`)의 44자이고 끝이 `=` 하나다.
// 32바이트의 base64 는 늘 이 꼴이다. 앞뒤 공백, 줄바꿈, URL 알파벳(`-`, `_`), 채움 없는 43자는 받지 않는다.
// 마지막 글자의 쓰지 않는 아래 두 비트가 0 이 아니면 받지 않는다. 같은 고정값을 두 가지로 적을 수 없게 한다.
[[nodiscard]] std::optional<Pin> parse_pin(std::string_view text);

enum class Step : std::uint8_t {
    kDone,      // 핸드셰이크가 끝났다
    kWantRead,  // take_outgoing 을 보내고 상대 바이트를 put_incoming 으로 더 넣어야 한다
    kFailed,    // 핸드셰이크가 실패했다. 상대가 TLS 1.3 을 하지 않는 것도 여기다
};

enum class ReadStatus : std::uint8_t {
    kData,      // out 에 평문을 덧붙였다
    kWantRead,  // 상대 바이트가 더 있어야 한다
    kClosed,    // 상대가 TLS 종료(close_notify)를 보냈다
    kFailed,
};

// TLS 1.3 클라이언트 연결 하나. 연결 하나에 요청 하나이므로(control_plane.md 3.3) 다시 쓰지 않는다.
class Client {
public:
    // 만들지 못하면 값이 없다. OpenSSL 의 메모리 할당 실패 같은 것이다.
    [[nodiscard]] static std::optional<Client> create();

    ~Client();
    Client(Client&&) noexcept;
    Client& operator=(Client&&) = delete;
    Client(const Client&) = delete;
    Client& operator=(const Client&) = delete;

    // 핸드셰이크를 한 걸음 진행한다. kWantRead 이면 take_outgoing 을 보내고 상대 바이트를 기다린다.
    [[nodiscard]] Step handshake();

    // 상대에게 보낼 바이트를 꺼낸다. 없으면 빈 문자열이다.
    [[nodiscard]] std::string take_outgoing();

    // 상대에게서 받은 바이트를 넣는다.
    void put_incoming(std::string_view bytes);

    // 핸드셰이크가 끝난 뒤 서버 인증서의 SPKI SHA-256 이 pin 과 같은가. 인증서가 없거나 셈하지 못하면 거짓이다.
    [[nodiscard]] bool peer_matches(const Pin& pin) const;

    // 평문을 TLS 레코드로 바꾼다. 결과는 take_outgoing 으로 꺼낸다. 실패하면 거짓이다.
    [[nodiscard]] bool write(std::string_view plaintext);

    // 평문을 최대 max_bytes 까지 out 뒤에 덧붙인다. 0 바이트는 묻지 않는다.
    [[nodiscard]] ReadStatus read(std::string& out, std::size_t max_bytes);

private:
    struct State;
    explicit Client(std::unique_ptr<State> state) noexcept;
    std::unique_ptr<State> state_;
};

}  // namespace sangtachi::control::tls
