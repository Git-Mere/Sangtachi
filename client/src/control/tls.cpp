#include "sangtachi/control/tls.hpp"

#include <openssl/bio.h>
#include <openssl/crypto.h>
#include <openssl/err.h>
#include <openssl/evp.h>
#include <openssl/ssl.h>
#include <openssl/x509.h>

#include <cstddef>
#include <cstdint>
#include <memory>
#include <optional>
#include <string>
#include <string_view>
#include <utility>

namespace sangtachi::control::tls {
namespace {

constexpr std::string_view kPinPrefix = "sha256//";
// 32바이트의 base64 는 4글자 묶음 열하나이고 마지막 묶음이 `xxx=` 다.
constexpr std::size_t kPinBase64Chars = 44;

// 표준 알파벳의 값. 알파벳 밖이면 -1.
int base64_value(char c) noexcept {
    if (c >= 'A' && c <= 'Z') return c - 'A';
    if (c >= 'a' && c <= 'z') return c - 'a' + 26;
    if (c >= '0' && c <= '9') return c - '0' + 52;
    if (c == '+') return 62;
    if (c == '/') return 63;
    return -1;
}

}  // namespace

std::optional<Pin> parse_pin(std::string_view text) {
    if (!text.starts_with(kPinPrefix)) {
        return std::nullopt;
    }
    const std::string_view b64 = text.substr(kPinPrefix.size());
    if (b64.size() != kPinBase64Chars || b64.back() != '=') {
        return std::nullopt;
    }
    // 43자가 264비트를 싣고 앞 256비트가 값이다.
    Pin pin{};
    std::uint32_t bits = 0;
    int held = 0;
    std::size_t out = 0;
    for (std::size_t i = 0; i + 1 < b64.size(); ++i) {
        const int v = base64_value(b64[i]);
        if (v < 0) {
            return std::nullopt;
        }
        bits = (bits << 6) | static_cast<std::uint32_t>(v);
        held += 6;
        if (held >= 8) {
            held -= 8;
            pin[out++] = static_cast<std::uint8_t>((bits >> held) & 0xFF);
        }
    }
    // 남은 두 비트는 채움이다. 0 이 아니면 같은 값을 다르게 적은 것이다.
    if ((bits & ((1u << held) - 1)) != 0) {
        return std::nullopt;
    }
    return pin;
}

struct Client::State {
    SSL_CTX* ctx = nullptr;
    SSL* ssl = nullptr;
    BIO* incoming = nullptr;  // ssl 이 소유한다
    BIO* outgoing = nullptr;  // ssl 이 소유한다

    State() = default;
    State(const State&) = delete;
    State& operator=(const State&) = delete;
    ~State() {
        SSL_free(ssl);  // 두 BIO 도 같이 풀린다
        SSL_CTX_free(ctx);
    }
};

std::optional<Client> Client::create() {
    auto state = std::make_unique<State>();
    state->ctx = SSL_CTX_new(TLS_client_method());
    if (state->ctx == nullptr) {
        return std::nullopt;
    }
    // TLS 1.3 만 (3.6 버전). 인증서 확인은 고정값이 한다 (3.6 클라이언트의 확인).
    if (SSL_CTX_set_min_proto_version(state->ctx, TLS1_3_VERSION) != 1 ||
        SSL_CTX_set_max_proto_version(state->ctx, TLS1_3_VERSION) != 1) {
        return std::nullopt;
    }
    SSL_CTX_set_verify(state->ctx, SSL_VERIFY_NONE, nullptr);
    // 세션 재개를 하지 않는다 (ADR 0050 치르는 것). 받은 티켓은 버린다.
    SSL_CTX_set_session_cache_mode(state->ctx, SSL_SESS_CACHE_OFF);

    state->ssl = SSL_new(state->ctx);
    if (state->ssl == nullptr) {
        return std::nullopt;
    }
    BIO* incoming = BIO_new(BIO_s_mem());
    BIO* outgoing = BIO_new(BIO_s_mem());
    if (incoming == nullptr || outgoing == nullptr) {
        BIO_free(incoming);
        BIO_free(outgoing);
        return std::nullopt;
    }
    // 빈 입력은 "더 기다린다" 다. 끝(EOF)이 아니다. 끝은 소켓이 알려 주고 exchange 가 다룬다.
    BIO_set_mem_eof_return(incoming, -1);
    SSL_set_bio(state->ssl, incoming, outgoing);
    state->incoming = incoming;
    state->outgoing = outgoing;
    SSL_set_connect_state(state->ssl);
    return Client(std::move(state));
}

Client::Client(std::unique_ptr<State> state) noexcept : state_(std::move(state)) {}
Client::Client(Client&&) noexcept = default;
Client::~Client() = default;

Step Client::handshake() {
    ERR_clear_error();
    const int r = SSL_do_handshake(state_->ssl);
    if (r == 1) {
        return Step::kDone;
    }
    return SSL_get_error(state_->ssl, r) == SSL_ERROR_WANT_READ ? Step::kWantRead : Step::kFailed;
}

std::string Client::take_outgoing() {
    std::string out(BIO_ctrl_pending(state_->outgoing), '\0');
    if (!out.empty()) {
        const int n = BIO_read(state_->outgoing, out.data(), static_cast<int>(out.size()));
        out.resize(n > 0 ? static_cast<std::size_t>(n) : 0);
    }
    return out;
}

void Client::put_incoming(std::string_view bytes) {
    if (!bytes.empty()) {
        // 메모리 BIO 는 늘어나므로 전부 들어간다.
        (void)BIO_write(state_->incoming, bytes.data(), static_cast<int>(bytes.size()));
    }
}

bool Client::peer_matches(const Pin& pin) const {
    X509* cert = SSL_get0_peer_certificate(state_->ssl);
    if (cert == nullptr) {
        return false;
    }
    unsigned char* der = nullptr;
    const int length = i2d_X509_PUBKEY(X509_get_X509_PUBKEY(cert), &der);
    if (length <= 0) {
        return false;
    }
    Pin digest{};
    unsigned int digest_length = 0;
    const int ok = EVP_Digest(der, static_cast<std::size_t>(length), digest.data(), &digest_length,
                              EVP_sha256(), nullptr);
    OPENSSL_free(der);
    return ok == 1 && digest_length == digest.size() &&
           CRYPTO_memcmp(digest.data(), pin.data(), pin.size()) == 0;
}

bool Client::write(std::string_view plaintext) {
    ERR_clear_error();
    std::size_t written = 0;
    return SSL_write_ex(state_->ssl, plaintext.data(), plaintext.size(), &written) == 1 &&
           written == plaintext.size();
}

ReadStatus Client::read(std::string& out, std::size_t max_bytes) {
    ERR_clear_error();
    const std::size_t at = out.size();
    out.resize(at + max_bytes);
    std::size_t got = 0;
    const int r = SSL_read_ex(state_->ssl, out.data() + at, max_bytes, &got);
    out.resize(at + (r == 1 ? got : 0));
    if (r == 1) {
        return ReadStatus::kData;
    }
    switch (SSL_get_error(state_->ssl, r)) {
        case SSL_ERROR_WANT_READ:   return ReadStatus::kWantRead;
        case SSL_ERROR_ZERO_RETURN: return ReadStatus::kClosed;
        default:                    return ReadStatus::kFailed;
    }
}

}  // namespace sangtachi::control::tls
