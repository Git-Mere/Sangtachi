#pragma once

// 시험용 루프백 TLS 서버. control/exchange.hpp, control/channel.hpp, telemetry/uploader.hpp 의 시험이 같이 쓴다.
//
// 연결 하나에 대본 하나를 순서대로 쓴다. 대본은 받은 요청 뒤에 무엇을 보내고 언제 닫는지를
// 정한다. 서버 인증서와 키는 제어 서버 시험의 것(control-server/tests/tls)이고 고정값은 그 폴더의 pin.txt 다.
// 시험 전용이라 OS 헤더와 OpenSSL 헤더를 직접 들인다 (platformgate 는 client/ 만 본다).

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>

#include <openssl/ssl.h>

#include "sangtachi/control/tls.hpp"

#include <atomic>
#include <cstddef>
#include <cstdint>
#include <fstream>
#include <mutex>
#include <optional>
#include <sstream>
#include <string>
#include <string_view>
#include <thread>
#include <utility>
#include <vector>

namespace sangtachi_test {

// 서버가 연결을 받은 뒤 TLS 를 어떻게 하나.
enum class TlsMode : std::uint8_t {
    kNormal,          // TLS 1.3 핸드셰이크 뒤 대본대로
    kTls12Only,       // TLS 1.2 까지만 협상한다. 클라이언트는 받지 않아야 한다 (control_plane.md 3.6)
    kStall,           // 받기만 하고 핸드셰이크 바이트를 보내지 않는다. 서버가 멈출 때까지 붙든다
    kCloseAtAccept,   // 받자마자 닫는다. 서버가 자리가 없을 때 하는 것이다 (control_plane.md 7.2)
    kPlain,           // TLS 없이 받자마자 reply 를 평문으로 보낸다. 요청은 읽지 않는다
};

struct Script {
    std::string reply;           // 요청을 다 받은 뒤 보낼 바이트
    bool silent = false;         // 참이면 아무것도 보내지 않고 서버가 멈출 때까지 붙든다
    std::uint32_t hold_ms = 0;   // 보낸 뒤 닫기 전에 붙드는 시간. EOF 를 늦춘다
    std::uint32_t drip_ms = 0;   // 0 이 아니면 reply 를 한 바이트씩 이 간격으로 보낸다
    TlsMode tls = TlsMode::kNormal;
};

// 응답 하나. 상태 줄과 Content-Length 를 맞춰 만든다.
inline std::string http_reply(std::string_view body) {
    std::string out = "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: ";
    out += std::to_string(body.size());
    out += "\r\nConnection: close\r\n\r\n";
    out += body;
    return out;
}

inline std::string tls_file(std::string_view name) {
    return std::string(SANGTACHI_TEST_TLS_DIR) + "/" + std::string(name);
}

// 시험 인증서의 고정값. 시험 장치가 클라이언트에 주는 것과 같은 파일이다.
inline sangtachi::control::tls::Pin test_pin() {
    std::ifstream in(tls_file("pin.txt"));
    std::string text;
    std::getline(in, text);
    while (!text.empty() && (text.back() == '\r' || text.back() == ' ')) {
        text.pop_back();
    }
    const auto pin = sangtachi::control::tls::parse_pin(text);
    return pin ? *pin : sangtachi::control::tls::Pin{};
}

class LoopbackServer {
public:
    explicit LoopbackServer(std::vector<Script> scripts) : scripts_(std::move(scripts)) {
        ctx_ = SSL_CTX_new(TLS_server_method());
        SSL_CTX_use_certificate_file(ctx_, tls_file("cert.pem").c_str(), SSL_FILETYPE_PEM);
        SSL_CTX_use_PrivateKey_file(ctx_, tls_file("key.pem").c_str(), SSL_FILETYPE_PEM);
        ctx12_ = SSL_CTX_new(TLS_server_method());
        SSL_CTX_use_certificate_file(ctx12_, tls_file("cert.pem").c_str(), SSL_FILETYPE_PEM);
        SSL_CTX_use_PrivateKey_file(ctx12_, tls_file("key.pem").c_str(), SSL_FILETYPE_PEM);
        SSL_CTX_set_max_proto_version(ctx12_, TLS1_2_VERSION);
        // 세션 티켓을 보내지 않는다. 보내면 SSL_accept 가 클라이언트 Finished 를 받은 뒤 티켓을 쓰다가, 이미 닫은
        // 클라이언트의 재설정에 실패해 handshakes() 가 Finished 를 받았는지를 말하지 못한다. 티켓을 받는 클라이언트
        // 경로는 진짜 제어 서버(Python ssl, 티켓 둘)를 띄우는 scripts/test.ps1 -Full 이 지난다.
        SSL_CTX_set_num_tickets(ctx_, 0);

        stop_ = ::CreateEventW(nullptr, TRUE, FALSE, nullptr);
        accepted_event_ = ::CreateEventW(nullptr, FALSE, FALSE, nullptr);
        listen_ = ::socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
        sockaddr_in addr{};
        addr.sin_family = AF_INET;
        addr.sin_addr.s_addr = ::htonl(INADDR_LOOPBACK);
        addr.sin_port = 0;
        ::bind(listen_, reinterpret_cast<const sockaddr*>(&addr), sizeof(addr));
        ::listen(listen_, 16);
        int len = sizeof(addr);
        ::getsockname(listen_, reinterpret_cast<sockaddr*>(&addr), &len);
        port_ = ::ntohs(addr.sin_port);
        thread_ = std::thread([this] { serve(); });
    }

    ~LoopbackServer() { stop(); }

    LoopbackServer(const LoopbackServer&) = delete;
    LoopbackServer& operator=(const LoopbackServer&) = delete;

    void stop() {
        if (thread_.joinable()) {
            ::SetEvent(stop_);
            thread_.join();
        }
        if (listen_ != INVALID_SOCKET) {
            ::closesocket(listen_);
            listen_ = INVALID_SOCKET;
        }
        if (stop_ != nullptr) {
            ::CloseHandle(stop_);
            stop_ = nullptr;
        }
        if (accepted_event_ != nullptr) {
            ::CloseHandle(accepted_event_);
            accepted_event_ = nullptr;
        }
        SSL_CTX_free(ctx_);
        ctx_ = nullptr;
        SSL_CTX_free(ctx12_);
        ctx12_ = nullptr;
    }

    [[nodiscard]] std::uint16_t port() const noexcept { return port_; }

    // 다음 연결이 요청을 다 받을 때까지 기다린다 (자동 리셋). 받았으면 참이다.
    bool wait_request(DWORD timeout_ms) { return ::WaitForSingleObject(accepted_event_, timeout_ms) == WAIT_OBJECT_0; }

    // 받은 요청이 n 개가 될 때까지 기다린다. 자동 리셋 이벤트는 깨우기로만 쓴다. 신호가 겹치면
    // 하나로 합쳐지므로 그 횟수로 요청 수를 세지 않는다. 판정은 누적 수다.
    bool wait_requests(std::size_t n, DWORD timeout_ms) {
        const ULONGLONG deadline = ::GetTickCount64() + timeout_ms;
        while (true) {
            {
                std::lock_guard<std::mutex> lock(mutex_);
                if (requests_.size() >= n) {
                    return true;
                }
            }
            const ULONGLONG now = ::GetTickCount64();
            if (now >= deadline) {
                return false;
            }
            const ULONGLONG left = deadline - now;
            ::WaitForSingleObject(accepted_event_, static_cast<DWORD>(left < 50 ? left : 50));
        }
    }

    [[nodiscard]] std::size_t served() const noexcept { return served_.load(); }

    // 끝까지 간 TLS 핸드셰이크 수. 클라이언트가 Finished 를 보내야 오른다.
    [[nodiscard]] std::size_t handshakes() const noexcept { return handshakes_.load(); }

    // 평문으로 받은 요청들. 핸드셰이크가 끝나지 않은 연결은 빈 문자열이다.
    [[nodiscard]] std::vector<std::string> requests() {
        std::lock_guard<std::mutex> lock(mutex_);
        return requests_;
    }

private:
    bool stopped(DWORD wait_ms = 0) { return ::WaitForSingleObject(stop_, wait_ms) == WAIT_OBJECT_0; }

    // 연결 하나의 바이트 길. kPlain 이면 소켓 그대로, 아니면 TLS 다.
    struct Conn {
        SOCKET s = INVALID_SOCKET;
        SSL* ssl = nullptr;

        int recv(char* buf, int n) {
            if (ssl == nullptr) {
                return ::recv(s, buf, n, 0);
            }
            const int r = SSL_read(ssl, buf, n);
            return r > 0 ? r : -1;
        }
        int send(const char* buf, int n) {
            return ssl == nullptr ? ::send(s, buf, n, 0) : SSL_write(ssl, buf, n);
        }
    };

    // 요청 하나를 머리와 Content-Length 본문까지 읽는다. 상한 2초 (소켓의 SO_RCVTIMEO).
    std::string read_request(Conn& conn) {
        std::string got;
        const ULONGLONG deadline = ::GetTickCount64() + 2000;
        while (::GetTickCount64() < deadline && !stopped()) {
            const std::size_t end = got.find("\r\n\r\n");
            if (end != std::string::npos) {
                std::size_t length = 0;
                const std::size_t at = got.find("Content-Length: ");
                if (at != std::string::npos && at < end) {
                    length = std::stoul(got.substr(at + 16));
                }
                if (got.size() >= end + 4 + length) {
                    return got;
                }
            }
            char buf[1024];
            const int n = conn.recv(buf, sizeof(buf));
            if (n <= 0) {
                return got;
            }
            got.append(buf, static_cast<std::size_t>(n));
        }
        return got;
    }

    SOCKET accept_one() {
        while (true) {
            if (stopped()) {
                return INVALID_SOCKET;
            }
            fd_set r;
            FD_ZERO(&r);
            FD_SET(listen_, &r);
            timeval tv{0, 20000};
            if (::select(0, &r, nullptr, nullptr, &tv) > 0) {
                return ::accept(listen_, nullptr, nullptr);
            }
        }
    }

    void record(std::string request) {
        {
            std::lock_guard<std::mutex> lock(mutex_);
            requests_.push_back(std::move(request));
        }
        ::SetEvent(accepted_event_);
    }

    void serve_one(const Script& script, Conn& conn) {
        if (script.tls == TlsMode::kStall) {
            stopped(INFINITE);
            return;
        }
        if (script.tls == TlsMode::kCloseAtAccept) {
            // FIN 을 먼저 보내고 상대가 닫을 때까지 읽어 버린다. 읽지 않은 ClientHello 를 남긴 채 닫으면 RST 가 가서
            // 클라이언트가 EOF 대신 재설정을 본다. 그 경로는 kRecvFailed 이고 여기서 보려는 것이 아니다.
            ::shutdown(conn.s, SD_SEND);
            char buf[1024];
            while (::recv(conn.s, buf, sizeof(buf), 0) > 0) {
            }
            return;
        }
        if (script.tls == TlsMode::kPlain) {
            (void)conn.send(script.reply.data(), static_cast<int>(script.reply.size()));
            stopped(script.hold_ms);
            return;
        }
        {
            conn.ssl = SSL_new(script.tls == TlsMode::kTls12Only ? ctx12_ : ctx_);
            SSL_set_fd(conn.ssl, static_cast<int>(conn.s));
            if (SSL_accept(conn.ssl) != 1) {
                record({});
                return;
            }
            ++handshakes_;
        }
        record(read_request(conn));

        if (script.silent) {
            stopped(INFINITE);
            return;
        }
        if (script.drip_ms != 0) {
            for (const char c : script.reply) {
                if (conn.send(&c, 1) != 1 || stopped(script.drip_ms)) {
                    break;
                }
            }
        } else {
            std::size_t sent = 0;
            while (sent < script.reply.size()) {
                const int n = conn.send(script.reply.data() + sent, static_cast<int>(script.reply.size() - sent));
                if (n <= 0) {
                    break;
                }
                sent += static_cast<std::size_t>(n);
            }
        }
        stopped(script.hold_ms);
        SSL_shutdown(conn.ssl);  // close_notify 를 보낸다. 상대의 것은 기다리지 않는다
    }

    void serve() {
        for (const Script& script : scripts_) {
            Conn conn;
            conn.s = accept_one();
            if (conn.s == INVALID_SOCKET) {
                return;
            }
            // 핸드셰이크와 요청 읽기가 상대를 영영 기다리지 않게 한다.
            const DWORD timeout = 2000;
            ::setsockopt(conn.s, SOL_SOCKET, SO_RCVTIMEO, reinterpret_cast<const char*>(&timeout), sizeof(timeout));
            serve_one(script, conn);
            ++served_;
            SSL_free(conn.ssl);
            // 상대가 보낸 것을 다 읽은 뒤 닫는다. 남긴 채 닫으면 RST 가 응답을 앞지를 수 있다.
            ::shutdown(conn.s, SD_SEND);
            ::closesocket(conn.s);
        }
        stopped(INFINITE);
    }

    std::vector<Script> scripts_;
    SSL_CTX* ctx_ = nullptr;
    SSL_CTX* ctx12_ = nullptr;
    SOCKET listen_ = INVALID_SOCKET;
    HANDLE stop_ = nullptr;
    HANDLE accepted_event_ = nullptr;
    std::uint16_t port_ = 0;
    std::atomic<std::size_t> served_{0};
    std::atomic<std::size_t> handshakes_{0};
    std::mutex mutex_;
    std::vector<std::string> requests_;
    std::thread thread_;
};

// 지금 아무도 듣지 않는 루프백 포트. bind 해 보고 번호를 읽은 뒤 닫는다.
inline std::uint16_t closed_port() {
    SOCKET s = ::socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    sockaddr_in addr{};
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = ::htonl(INADDR_LOOPBACK);
    ::bind(s, reinterpret_cast<const sockaddr*>(&addr), sizeof(addr));
    int len = sizeof(addr);
    ::getsockname(s, reinterpret_cast<sockaddr*>(&addr), &len);
    ::closesocket(s);
    return ::ntohs(addr.sin_port);
}

}  // namespace sangtachi_test
