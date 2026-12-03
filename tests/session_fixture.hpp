#pragma once

// 세션과 터널 시험이 같이 쓰는 도구. 송신을 기록하는 가짜, 패킷 생성기, 합성 내부 IPv4 패킷.

#include "sangtachi/counters.hpp"
#include "sangtachi/network/endpoint.hpp"
#include "sangtachi/peer/epoch.hpp"
#include "sangtachi/peer/session.hpp"
#include "sangtachi/protocol_constants.hpp"
#include "sangtachi/tunnel/crypto.hpp"
#include "sangtachi/tunnel/packet.hpp"

#include <algorithm>
#include <cstdlib>
#include <initializer_list>
#include <array>
#include <cstddef>
#include <cstdint>
#include <optional>
#include <span>
#include <utility>
#include <vector>

namespace sangtachi::testing {

inline constexpr std::uint32_t kLocalPeerId = 0x11111111u;
inline constexpr std::uint32_t kPeerId = 0x22222222u;
inline constexpr std::uint32_t kLocalVip = 0x0A640002u;  // 10.100.0.2
inline constexpr std::uint32_t kPeerVip = 0x0A640001u;   // 10.100.0.1
inline constexpr std::uint32_t kLocalEpoch = 0xAAAA0001u;
inline constexpr std::uint32_t kPeerEpoch = 0xBBBB0001u;
inline constexpr std::uint32_t kPeerEpoch2 = 0xBBBB0002u;

inline const network::Endpoint kCandA{0x01020304u, 5000};   // 1.2.3.4:5000
inline const network::Endpoint kCandB{0x05060708u, 6000};   // 5.6.7.8:6000
inline const network::Endpoint kOutside{0x09090909u, 7000}; // 후보 집합 밖

inline peer::Nonce nonce_fill(std::uint8_t value) {
    peer::Nonce n;
    n.bytes.fill(static_cast<std::byte>(value));
    return n;
}

inline tunnel::Nonce wire_nonce(const peer::Nonce& n) {
    tunnel::Nonce out{};
    for (std::size_t i = 0; i < out.size(); ++i) {
        out[i] = n.bytes[i];
    }
    return out;
}

inline peer::Nonce peer_nonce(const tunnel::Nonce& n) {
    peer::Nonce out;
    for (std::size_t i = 0; i < out.bytes.size(); ++i) {
        out.bytes[i] = n[i];
    }
    return out;
}

inline const peer::Nonce kLocalNonce = nonce_fill(0x11);
inline const peer::Nonce kPeerNonce = nonce_fill(0x22);

// 4.6 키. 이쪽은 RFC 7748 6.1 의 Alice, 상대는 Bob 이다. 제어 평면 시험의 응답이 싣는 상대 공개키도 Bob 이다.
// 정적 초기화 순서에 기대지 않게 처음 부를 때 만든다.
inline tunnel::KeyPair key_from(std::initializer_list<unsigned> secret) {
    tunnel::SecretKey s{};
    std::size_t i = 0;
    for (const unsigned b : secret) {
        s[i++] = static_cast<std::byte>(b);
    }
    const auto pair = tunnel::key_pair_from_secret(s);
    if (!pair) {
        std::abort();
    }
    return *pair;
}
inline const tunnel::KeyPair& local_key() {
    static const tunnel::KeyPair k = key_from(
        {0x77, 0x07, 0x6d, 0x0a, 0x73, 0x18, 0xa5, 0x7d, 0x3c, 0x16, 0xc1, 0x72, 0x51, 0xb2, 0x66, 0x45,
         0xdf, 0x4c, 0x2f, 0x87, 0xeb, 0xc0, 0x99, 0x2a, 0xb1, 0x77, 0xfb, 0xa5, 0x1d, 0xb9, 0x2c, 0x2a});
    return k;
}
inline const tunnel::KeyPair& peer_key() {
    static const tunnel::KeyPair k = key_from(
        {0x5d, 0xab, 0x08, 0x7e, 0x62, 0x4a, 0x8a, 0x4b, 0x79, 0xe1, 0x7f, 0x8b, 0x83, 0x80, 0x0e, 0xe6,
         0x6f, 0x3b, 0xb1, 0x29, 0x26, 0x18, 0xb6, 0xfd, 0x1c, 0x2f, 0x8b, 0x27, 0xff, 0x88, 0xe0, 0xeb});
    return k;
}
// 이쪽 세션의 쌍 키. 상대가 보낸 것은 receive 로 열리고, 이쪽이 보낸 것은 send 로 열린다.
inline const tunnel::PairKeys& local_keys() {
    static const tunnel::PairKeys k = [] {
        const auto keys = tunnel::derive_pair_keys(local_key(), peer_key().public_key);
        if (!keys) {
            std::abort();
        }
        return *keys;
    }();
    return k;
}

// 보낸 데이터그램 하나를 헤더와 페이로드로 나눠 기록한다.
struct SentPacket {
    network::Endpoint to;
    tunnel::Header header;
    std::vector<std::byte> payload;  // 연 평문
    bool opened = false;             // 보낸 키로 열렸다

    [[nodiscard]] tunnel::PacketType type() const noexcept {
        return static_cast<tunnel::PacketType>(header.type);
    }
};

struct FakeIo {
    explicit FakeIo(bool sink = false) : with_sink(sink) {}
    FakeIo(const FakeIo&) = delete;
    FakeIo& operator=(const FakeIo&) = delete;

    peer::RetiredEpochs retired;
    std::vector<SentPacket> sent;
    bool send_ok = true;
    std::uint64_t us = 0;
    std::vector<std::pair<peer::SessionState, peer::SessionState>> transitions;
    std::vector<std::vector<std::byte>> sunk;
    bool with_sink = false;
    bool random_ok = true;           // 거짓이면 난수원이 실패한다 (probe nonce)
    std::uint8_t next_random = 0x80; // 결정적인 난수원. 바이트마다 1 씩 오른다

    peer::SendFn send_fn() {
        return [this](const network::Endpoint& to, std::span<const std::byte> bytes) {
            // 이쪽 세션이 보낸 것이다. 보낸 키로 열어 평문을 기록한다 (4.6).
            const auto check = tunnel::check_common(bytes);
            std::array<std::byte, protocol::kMaxInner> plain{};
            const auto n = tunnel::open_packet(bytes, local_keys().send, plain);
            SentPacket p;
            p.to = to;
            p.header = check.header;
            p.opened = n.has_value();
            p.payload.assign(plain.begin(), plain.begin() + static_cast<std::ptrdiff_t>(n.value_or(0)));
            sent.push_back(std::move(p));
            return send_ok;
        };
    }

    peer::SessionIo io() {
        peer::SessionIo io;
        io.send = send_fn();
        io.retired = &retired;
        io.rtt_clock_us = [this] { return us; };
        io.random = [this](std::span<std::byte> out) {
            if (!random_ok) {
                return false;
            }
            for (auto& byte : out) {
                byte = static_cast<std::byte>(next_random++);
            }
            return true;
        };
        if (with_sink) {
            io.data_sink = [this](std::span<const std::byte> bytes) {
                sunk.emplace_back(bytes.begin(), bytes.end());
            };
        }
        io.on_transition = [this](const peer::Session&, peer::SessionState from,
                                  peer::SessionState to) { transitions.emplace_back(from, to); };
        return io;
    }

    [[nodiscard]] std::vector<SentPacket> of_type(tunnel::PacketType type) const {
        std::vector<SentPacket> out;
        for (const auto& p : sent) {
            if (p.type() == type) {
                out.push_back(p);
            }
        }
        return out;
    }
};

inline peer::SessionConfig session_config() {
    peer::SessionConfig c;
    c.local_peer_id = kLocalPeerId;
    c.local_virtual_ip = kLocalVip;
    c.peer_id = kPeerId;
    c.peer_virtual_ip = kPeerVip;
    c.candidates = {kCandA, kCandB};
    c.peer_is_host = true;
    c.local_epoch = kLocalEpoch;
    c.attempt_nonce = kLocalNonce;
    c.keys = local_keys();
    return c;
}

// 받은 패킷 하나. 페이로드를 들고 있다.
struct Rx {
    tunnel::Header header;
    std::vector<std::byte> payload;
    network::Endpoint from;

    [[nodiscard]] peer::RxPacket view() const {
        return peer::RxPacket{header, std::span<const std::byte>(payload), from};
    }
    // 와이어 바이트 (터널 시험이 on_datagram 에 넣는다). 상대가 보낸 것이므로 이쪽의 receive 키로 봉인한다.
    // 타입과 길이를 보지 않는다. 시험이 틀린 길이의 패킷도 봉인해 넣는다.
    [[nodiscard]] std::vector<std::byte> wire() const { return wire(local_keys().receive); }
    [[nodiscard]] std::vector<std::byte> wire(const tunnel::AeadKey& key) const {
        std::vector<std::byte> out(protocol::kHeaderSize + payload.size() + protocol::kTagSize);
        tunnel::Header h = header;
        h.payload_length = static_cast<std::uint16_t>(payload.size() + protocol::kTagSize);
        const auto head = tunnel::serialize_header(h);
        std::copy(head.begin(), head.end(), out.begin());
        const std::span<const std::byte> aad(out.data(), protocol::kHeaderSize);
        const std::span<const std::byte, tunnel::kAeadNonceSize> nonce(out.data() + 8, tunnel::kAeadNonceSize);
        const bool sealed = tunnel::aead_seal(key, nonce, aad, payload,
                                              std::span<std::byte>(out).subspan(protocol::kHeaderSize));
        if (!sealed) {
            out.clear();
        }
        return out;
    }
};

inline Rx make_rx(tunnel::PacketType type, std::vector<std::byte> payload, std::uint32_t epoch,
                  std::uint32_t seq, network::Endpoint from = kCandA,
                  std::uint32_t peer_id = kPeerId) {
    Rx rx;
    rx.header.type = static_cast<std::uint8_t>(type);
    rx.header.payload_length = static_cast<std::uint16_t>(payload.size());
    rx.header.peer_id = peer_id;
    rx.header.session_epoch = epoch;
    rx.header.sequence = seq;
    rx.payload = std::move(payload);
    rx.from = from;
    return rx;
}

inline std::vector<std::byte> hello_bytes(const peer::Nonce& nonce, std::uint32_t vip) {
    const auto b = tunnel::encode_hello(tunnel::HelloPayload{wire_nonce(nonce), vip});
    return {b.begin(), b.end()};
}

inline Rx hello(std::uint32_t epoch, std::uint32_t seq, network::Endpoint from = kCandA,
                std::uint32_t vip = kPeerVip, const peer::Nonce& nonce = kPeerNonce) {
    return make_rx(tunnel::PacketType::kHello, hello_bytes(nonce, vip), epoch, seq, from);
}

inline Rx hello_ack(std::uint32_t epoch, std::uint32_t seq, network::Endpoint from = kCandA,
                    std::uint32_t vip = kPeerVip, const peer::Nonce& echo = kLocalNonce) {
    return make_rx(tunnel::PacketType::kHelloAck, hello_bytes(echo, vip), epoch, seq, from);
}

inline Rx keepalive(std::uint32_t epoch, std::uint32_t seq, network::Endpoint from = kCandA) {
    return make_rx(tunnel::PacketType::kKeepalive, {}, epoch, seq, from);
}

inline Rx ping(std::uint32_t epoch, std::uint32_t seq, std::uint64_t id,
               network::Endpoint from = kCandA) {
    const auto b = tunnel::encode_ping(id);
    return make_rx(tunnel::PacketType::kPing, {b.begin(), b.end()}, epoch, seq, from);
}

inline Rx pong(std::uint32_t epoch, std::uint32_t seq, std::uint64_t id,
               network::Endpoint from = kCandA) {
    const auto b = tunnel::encode_ping(id);
    return make_rx(tunnel::PacketType::kPong, {b.begin(), b.end()}, epoch, seq, from);
}

inline Rx close_rx(std::uint32_t epoch, std::uint32_t seq, std::uint8_t reason,
                   network::Endpoint from = kCandA) {
    return make_rx(tunnel::PacketType::kClose, {static_cast<std::byte>(reason)}, epoch, seq, from);
}

// roadmap.md Phase 4 시험 장치의 100바이트 내부 패킷 (체크섬을 채운다).
inline std::vector<std::byte> inner_ipv4(std::uint32_t src, std::uint32_t dst,
                                         std::size_t size = 100) {
    std::vector<std::byte> p(size, std::byte{0xA5});
    auto put16 = [&](std::size_t at, std::uint16_t v) {
        p[at] = static_cast<std::byte>(v >> 8);
        p[at + 1] = static_cast<std::byte>(v & 0xFF);
    };
    auto put32 = [&](std::size_t at, std::uint32_t v) {
        put16(at, static_cast<std::uint16_t>(v >> 16));
        put16(at + 2, static_cast<std::uint16_t>(v & 0xFFFF));
    };
    p[0] = std::byte{0x45};
    p[1] = std::byte{0x00};
    put16(2, static_cast<std::uint16_t>(size));
    put16(4, 0);
    put16(6, 0);
    p[8] = std::byte{64};
    p[9] = std::byte{17};
    put16(10, 0);
    put32(12, src);
    put32(16, dst);
    std::uint32_t sum = 0;
    for (std::size_t i = 0; i < 20; i += 2) {
        sum += (std::to_integer<std::uint32_t>(p[i]) << 8) | std::to_integer<std::uint32_t>(p[i + 1]);
    }
    while (sum >> 16) {
        sum = (sum & 0xFFFF) + (sum >> 16);
    }
    put16(10, static_cast<std::uint16_t>(~sum & 0xFFFF));
    return p;
}

inline Rx data_rx(std::uint32_t epoch, std::uint32_t seq, std::vector<std::byte> inner,
                  network::Endpoint from = kCandA) {
    return make_rx(tunnel::PacketType::kData, std::move(inner), epoch, seq, from);
}

}  // namespace sangtachi::testing
