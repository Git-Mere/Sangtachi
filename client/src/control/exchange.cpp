#include "sangtachi/control/exchange.hpp"

#include "sangtachi/control/constants.hpp"
#include "sangtachi/control/http.hpp"
#include "sangtachi/control/tls.hpp"
#include "sangtachi/platform/tcp.hpp"
#include "sangtachi/platform/wait.hpp"

#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>
#include <optional>
#include <span>
#include <string>
#include <string_view>

namespace sangtachi::control {
namespace {

using platform::TcpStatus;

// 한 번에 받는 양의 상한. 응답 전체가 머리 2048 + 본문 8192 이하라 몇 번이면 끝난다.
constexpr std::size_t kChunkBytes = 2048;

ExchangeResult fail(ExchangeStatus status, std::uint32_t os_error = 0) {
    ExchangeResult r;
    r.status = status;
    r.os_error = os_error;
    return r;
}

}  // namespace

std::string_view to_token(ExchangeStatus status) noexcept {
    switch (status) {
        case ExchangeStatus::kComplete:       return "complete";
        case ExchangeStatus::kSocketError:    return "socket_error";
        case ExchangeStatus::kConnectFailed:  return "connect_failed";
        case ExchangeStatus::kConnectTimeout: return "connect_timeout";
        case ExchangeStatus::kSendFailed:     return "send_failed";
        case ExchangeStatus::kSendTimeout:    return "send_timeout";
        case ExchangeStatus::kRecvFailed:     return "recv_failed";
        case ExchangeStatus::kRecvTimeout:    return "recv_timeout";
        case ExchangeStatus::kClosedEarly:    return "closed_early";
        case ExchangeStatus::kBadResponse:    return "bad_response";
        case ExchangeStatus::kAborted:        return "aborted";
        case ExchangeStatus::kTlsFailed:      return "tls_failed";
        case ExchangeStatus::kTlsTimeout:     return "tls_timeout";
        case ExchangeStatus::kPinMismatch:    return "pin_mismatch";
    }
    return "unknown";
}

namespace {

// 받은 바이트를 TLS 에 넣는다. 받기 전에 마감과 중단을 본다. 실패면 값이 있다.
//
// deadline_ms 는 start 부터 센 단계 마감이다. timed_out 은 그 마감에 걸렸을 때 돌려줄 상태다.
std::optional<ExchangeResult> pump_incoming(platform::TcpStream& stream, tls::Client& tls,
                                            platform::WaitHandle abort, platform::WaitMillis start,
                                            std::uint32_t deadline_ms, ExchangeStatus timed_out,
                                            ExchangeStatus closed) {
    const platform::WaitMillis now = platform::monotonic_ms();
    const platform::WaitMillis elapsed = now >= start ? now - start : 0;
    if (elapsed >= deadline_ms) {
        return fail(timed_out);
    }
    const auto remaining = static_cast<std::uint32_t>(deadline_ms - elapsed);

    const auto ready = stream.wait_readable(remaining, abort);
    if (ready.status == TcpStatus::kAborted) {
        return fail(ExchangeStatus::kAborted);
    }
    if (ready.status == TcpStatus::kTimedOut) {
        return fail(timed_out);
    }
    if (ready.status != TcpStatus::kOk) {
        return fail(ExchangeStatus::kRecvFailed, ready.error);
    }

    std::array<std::byte, kChunkBytes> chunk{};
    const auto got = stream.recv_some(chunk);
    switch (got.status) {
        case TcpStatus::kOk:
            tls.put_incoming(std::string_view(reinterpret_cast<const char*>(chunk.data()), got.bytes));
            return std::nullopt;
        case TcpStatus::kClosed:
            return fail(closed);
        case TcpStatus::kTimedOut:
            return fail(timed_out);
        case TcpStatus::kAborted:
            return fail(ExchangeStatus::kAborted);
        case TcpStatus::kRefused:
        case TcpStatus::kError:
            break;
    }
    return fail(ExchangeStatus::kRecvFailed, got.error);
}

// TLS 가 내놓은 바이트를 보낸다. 실패면 값이 있다.
std::optional<ExchangeResult> flush_outgoing(platform::TcpStream& stream, tls::Client& tls) {
    const std::string out = tls.take_outgoing();
    if (out.empty()) {
        return std::nullopt;
    }
    const auto sent = stream.send_all(std::as_bytes(std::span(out.data(), out.size())));
    if (sent.status == TcpStatus::kTimedOut) {
        return fail(ExchangeStatus::kSendTimeout);
    }
    if (sent.status != TcpStatus::kOk) {
        return fail(ExchangeStatus::kSendFailed, sent.error);
    }
    return std::nullopt;
}

}  // namespace

ExchangeResult exchange(const network::Endpoint& server, const tls::Pin& pin, std::string_view request,
                        platform::WaitHandle abort, const ExchangeTimeouts& timeouts) {
    // 1. connect 와 핸드셰이크가 한 단계다. 마감은 connect 를 시작한 때부터 센다 (8.2).
    const platform::WaitMillis connect_start = platform::monotonic_ms();
    // 실패한 경로는 connect_tcp 가 소켓을 닫고 돌아온다.
    auto connected = platform::connect_tcp(server, timeouts.connect_ms, timeouts.io_ms, abort);
    if (!connected.stream) {
        switch (connected.result.status) {
            case TcpStatus::kRefused:  return fail(ExchangeStatus::kConnectFailed, connected.result.error);
            case TcpStatus::kTimedOut: return fail(ExchangeStatus::kConnectTimeout);
            case TcpStatus::kAborted:  return fail(ExchangeStatus::kAborted);
            case TcpStatus::kOk:
            case TcpStatus::kClosed:
            case TcpStatus::kError:
                break;
        }
        return fail(ExchangeStatus::kSocketError, connected.result.error);
    }
    // 5. 이 뒤의 모든 경로에서 stream 의 소멸자가 소켓을 닫는다.
    platform::TcpStream& stream = *connected.stream;

    auto created = tls::Client::create();
    if (!created) {
        return fail(ExchangeStatus::kTlsFailed);
    }
    tls::Client& tls = *created;

    // 2. 핸드셰이크와 고정값 확인.
    while (true) {
        const tls::Step step = tls.handshake();
        if (step == tls::Step::kFailed) {
            return fail(ExchangeStatus::kTlsFailed);
        }
        if (step == tls::Step::kDone) {
            // 고정값이 다르면 아무것도 더 보내지 않는다. 핸드셰이크의 마지막 바이트도 보내지 않는다 (3.6).
            if (!tls.peer_matches(pin)) {
                return fail(ExchangeStatus::kPinMismatch);
            }
            // 마감은 받기 전에만 보므로 마지막 바이트를 받아 처리하고 고정값을 확인하는 사이에 넘었을 수 있다.
            // 넘었으면 아무것도 더 보내지 않고 단계 실패다 (8.2).
            const platform::WaitMillis now = platform::monotonic_ms();
            if ((now >= connect_start ? now - connect_start : 0) >= timeouts.connect_ms) {
                return fail(ExchangeStatus::kTlsTimeout);
            }
            if (auto failed = flush_outgoing(stream, tls)) {
                return *failed;
            }
            break;
        }
        if (auto failed = flush_outgoing(stream, tls)) {
            return *failed;
        }
        if (auto failed = pump_incoming(stream, tls, abort, connect_start, timeouts.connect_ms,
                                        ExchangeStatus::kTlsTimeout, ExchangeStatus::kTlsFailed)) {
            return *failed;
        }
    }

    // 3. 송신.
    if (!tls.write(request)) {
        return fail(ExchangeStatus::kTlsFailed);
    }
    if (auto failed = flush_outgoing(stream, tls)) {
        return *failed;
    }

    // 4. 수신. 단계 전체가 io_ms 안이다.
    const platform::WaitMillis start = platform::monotonic_ms();
    std::string received;
    while (true) {
        const http::Frame frame = http::frame_response(received);
        if (frame.state == http::FrameState::kComplete) {
            // 경계 뒤의 바이트는 보지 않는다 (3.5).
            received.resize(frame.head_size + frame.body_size);
            ExchangeResult ok;
            ok.status = ExchangeStatus::kComplete;
            ok.response = std::move(received);
            return ok;
        }
        if (frame.state == http::FrameState::kInvalid) {
            ExchangeResult bad = fail(ExchangeStatus::kBadResponse);
            bad.frame_error = frame.error;
            return bad;
        }

        // 머리가 다 왔으면 남은 본문만큼, 아니면 머리 상한까지만 읽는다.
        const std::size_t want = frame.needed != 0
                                     ? frame.needed
                                     : (received.size() < kMaxHeaderBytes
                                            ? kMaxHeaderBytes - received.size()
                                            : 0);
        if (want == 0) {
            // frame_response 가 상한에 닿은 머리를 kInvalid 로 돌려주므로 오지 않는 자리다.
            // 와도 더 읽지 않는다.
            ExchangeResult bad = fail(ExchangeStatus::kBadResponse);
            bad.frame_error = http::ResponseError::kHeaderTooLarge;
            return bad;
        }

        // TLS 가 이미 풀어 둔 평문을 먼저 읽는다. 모자라면 소켓에서 더 받는다.
        switch (tls.read(received, std::min(want, kChunkBytes))) {
            case tls::ReadStatus::kData:
                continue;
            case tls::ReadStatus::kClosed:
                return fail(ExchangeStatus::kClosedEarly);
            case tls::ReadStatus::kFailed:
                return fail(ExchangeStatus::kTlsFailed);
            case tls::ReadStatus::kWantRead:
                break;
        }
        if (auto failed = pump_incoming(stream, tls, abort, start, timeouts.io_ms,
                                        ExchangeStatus::kRecvTimeout, ExchangeStatus::kClosedEarly)) {
            return *failed;
        }
    }
}

}  // namespace sangtachi::control
