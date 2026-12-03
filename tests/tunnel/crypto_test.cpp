// tunnel/crypto: 시험 벡터, 쌍 키, 봉인과 열기 (protocol.md 4.6, 8.1 8번).

#include "sangtachi/protocol_constants.hpp"
#include "sangtachi/tunnel/crypto.hpp"
#include "sangtachi/tunnel/packet.hpp"

#include <catch2/catch_test_macros.hpp>

#include <algorithm>
#include <array>
#include <cstdlib>
#include <cstddef>
#include <cstdint>
#include <string>
#include <string_view>
#include <vector>

using namespace sangtachi;
using namespace sangtachi::tunnel;

namespace {

std::vector<std::byte> hex(std::string_view text) {
    std::vector<std::byte> out;
    auto nibble = [](char c) { return c <= '9' ? c - '0' : c - 'a' + 10; };
    for (std::size_t i = 0; i + 1 < text.size(); i += 2) {
        out.push_back(static_cast<std::byte>(nibble(text[i]) * 16 + nibble(text[i + 1])));
    }
    return out;
}

template <std::size_t N>
std::array<std::byte, N> arr(std::string_view text) {
    // 파일 범위 상수도 이 함수로 만든다. 시험 밖이라 REQUIRE 를 쓰지 않는다.
    const auto v = hex(text);
    if (v.size() != N) {
        std::abort();
    }
    std::array<std::byte, N> out{};
    std::copy(v.begin(), v.end(), out.begin());
    return out;
}

std::vector<std::byte> text_bytes(std::string_view s) {
    std::vector<std::byte> out;
    for (const char c : s) {
        out.push_back(static_cast<std::byte>(c));
    }
    return out;
}

// RFC 7748 6.1
const SecretKey kAliceSecret = arr<32>("77076d0a7318a57d3c16c17251b26645df4c2f87ebc0992ab177fba51db92c2a");
const PublicKey kAlicePublic = arr<32>("8520f0098930a754748b7ddcb43ef75a0dbf3a0d26381af4eba4a98eaa9b4e6a");
const SecretKey kBobSecret = arr<32>("5dab087e624a8a4b79e17f8b83800ee66f3bb1292618b6fd1c2f8b27ff88e0eb");
const PublicKey kBobPublic = arr<32>("de9edb7d7b7dc1b4d35b61c2ece435373f8343c85b78674dadfc7e146f882b4f");

}  // namespace

TEST_CASE("crypto: X25519 matches RFC 7748 6.1", "[crypto]") {
    const auto alice = key_pair_from_secret(kAliceSecret);
    const auto bob = key_pair_from_secret(kBobSecret);
    REQUIRE(alice);
    REQUIRE(bob);
    CHECK(alice->public_key == kAlicePublic);
    CHECK(bob->public_key == kBobPublic);
    const auto expected = arr<32>("4a5d9d5ba4ce2de1728e3bf480350f25e07e21c947d19e3376f09b3c1e161742");
    CHECK(x25519(kAliceSecret, kBobPublic) == expected);
    CHECK(x25519(kBobSecret, kAlicePublic) == expected);
}

TEST_CASE("crypto: X25519 refuses a low-order public key (all-zero shared secret)", "[crypto]") {
    // 0 과 1 은 저차 점이다. 공유 비밀이 전부 0 이 된다 (RFC 7748 6.1 의 검사).
    CHECK_FALSE(x25519(kAliceSecret, PublicKey{}).has_value());
    PublicKey one{};
    one[0] = std::byte{1};
    CHECK_FALSE(x25519(kAliceSecret, one).has_value());
    const auto alice = key_pair_from_secret(kAliceSecret);
    REQUIRE(alice);
    CHECK_FALSE(derive_pair_keys(*alice, PublicKey{}).has_value());
}

TEST_CASE("crypto: HKDF-SHA256 matches RFC 5869 test case 3 (no salt, no info)", "[crypto]") {
    const auto ikm = hex("0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b");
    std::array<std::byte, 42> okm{};
    REQUIRE(hkdf_sha256(ikm, {}, okm));
    CHECK(okm == arr<42>("8da4e775a563c18f715f802a063c5a31b8a11f5c5ee1879ec3454e5f3c738d2d"
                         "9d201395faa4b61a96c8"));
}

TEST_CASE("crypto: ChaCha20-Poly1305 matches RFC 8439 2.8.2", "[crypto]") {
    const AeadKey key = arr<32>("808182838485868788898a8b8c8d8e8f909192939495969798999a9b9c9d9e9f");
    const auto nonce = arr<12>("070000004041424344454647");
    const auto aad = hex("50515253c0c1c2c3c4c5c6c7");
    const auto plain = text_bytes(
        "Ladies and Gentlemen of the class of '99: If I could offer you only one tip for the "
        "future, sunscreen would be it.");
    const auto expected = hex(
        "d31a8d34648e60db7b86afbc53ef7ec2a4aded51296e08fea9e2b5a736ee62d63dbea45e8ca9671282fafb69"
        "da92728b1a71de0a9e060b2905d6a5b67ecd3b3692ddbd7f2d778b8c9803aee328091b58fab324e4fad675945"
        "585808b4831d7bc3ff4def08e4b7a9de576d26586cec64b6116"
        "1ae10b594f09e26a7e902ecbd0600691");
    std::vector<std::byte> sealed(plain.size() + protocol::kTagSize);
    REQUIRE(aead_seal(key, nonce, aad, plain, sealed));
    CHECK(sealed == expected);
    std::vector<std::byte> opened(plain.size());
    REQUIRE(aead_open(key, nonce, aad, sealed, opened));
    CHECK(opened == plain);
}

TEST_CASE("crypto: the two sides derive mirrored pair keys", "[crypto]") {
    const auto alice = key_pair_from_secret(kAliceSecret);
    const auto bob = key_pair_from_secret(kBobSecret);
    REQUIRE(alice);
    REQUIRE(bob);
    const auto a = derive_pair_keys(*alice, bob->public_key);
    const auto b = derive_pair_keys(*bob, alice->public_key);
    REQUIRE(a);
    REQUIRE(b);
    CHECK(a->send == b->receive);
    CHECK(a->receive == b->send);
    CHECK(a->send != a->receive);
    // 같은 공개키 둘은 쌍이 아니다 (4.6 키).
    CHECK_FALSE(derive_pair_keys(*alice, alice->public_key).has_value());
}

TEST_CASE("crypto: generated key pairs differ and agree", "[crypto]") {
    const auto x = generate_key_pair();
    const auto y = generate_key_pair();
    REQUIRE(x);
    REQUIRE(y);
    CHECK(x->public_key != y->public_key);
    CHECK(key_pair_from_secret(x->secret)->public_key == x->public_key);
    const auto kx = derive_pair_keys(*x, y->public_key);
    const auto ky = derive_pair_keys(*y, x->public_key);
    REQUIRE(kx);
    REQUIRE(ky);
    CHECK(kx->send == ky->receive);
}

namespace {

struct Pair {
    PairKeys a;
    PairKeys b;
};

Pair pair_keys() {
    const auto alice = key_pair_from_secret(kAliceSecret);
    const auto bob = key_pair_from_secret(kBobSecret);
    return Pair{*derive_pair_keys(*alice, bob->public_key), *derive_pair_keys(*bob, alice->public_key)};
}

std::vector<std::byte> sealed_ping(const AeadKey& key, std::uint32_t seq = 7) {
    const auto payload = encode_ping(0x0102030405060708ull);
    std::array<std::byte, protocol::kMaxDatagram> out{};
    const std::size_t n =
        seal_packet(PacketType::kPing, HeaderFields{0x11111111u, 0xAAAA0001u, seq}, payload, key, out);
    REQUIRE(n == protocol::kHeaderSize + payload.size() + protocol::kTagSize);
    return {out.begin(), out.begin() + static_cast<std::ptrdiff_t>(n)};
}

}  // namespace

TEST_CASE("crypto: the sealed PING matches the harness Python implementation byte for byte", "[crypto]") {
    // 상호 운용 벡터. control-server/tests/harness/tunnel_crypto.py 가 같은 입력으로 낸 값이다 (ADR 0051 결정 13).
    const Pair keys = pair_keys();
    CHECK(keys.a.send == arr<32>("ac70d44be58661524f88a4e3bb15bf4da8b09a701ac6032b90b3f33bc51c0ae8"));
    CHECK(keys.b.send == arr<32>("3076b10c28e7ac6d5f28a25a4617af3b559a12309e2926e00a1daaa9d3b0b487"));
    CHECK(sealed_ping(keys.a.send) ==
          hex("53414e470205001811111111aaaa00010000000752c5b67cbf3007d555d9aa6bc115690860d0452031ee2c50"));
}

TEST_CASE("crypto: a sealed packet passes check_common and opens with the peer's receive key", "[crypto]") {
    const Pair keys = pair_keys();
    const auto wire = sealed_ping(keys.a.send);
    const auto common = check_common(wire);
    REQUIRE(common.ok());
    CHECK(common.header.payload_length == 8 + protocol::kTagSize);
    std::array<std::byte, protocol::kMaxInner> plain{};
    const auto n = open_packet(wire, keys.b.receive, plain);
    REQUIRE(n == 8u);
    const auto ping = decode_ping(std::span<const std::byte>(plain.data(), *n));
    REQUIRE(ping.ok());
    CHECK(ping.ping_id == 0x0102030405060708ull);
}

TEST_CASE("crypto: a tampered packet does not open", "[crypto]") {
    const Pair keys = pair_keys();
    const auto wire = sealed_ping(keys.a.send);
    std::array<std::byte, protocol::kMaxInner> plain{};
    // 헤더(AAD 와 nonce), 암호문, 태그의 비트 하나씩.
    for (std::size_t i = 0; i < wire.size(); ++i) {
        auto bad = wire;
        bad[i] ^= std::byte{0x01};
        INFO("byte " << i);
        CHECK_FALSE(open_packet(bad, keys.b.receive, plain).has_value());
    }
    // 다른 방향의 키 둘.
    CHECK_FALSE(open_packet(wire, keys.b.send, plain).has_value());
    CHECK_FALSE(open_packet(wire, keys.a.receive, plain).has_value());
    // 짧은 데이터그램.
    CHECK_FALSE(open_packet(std::span<const std::byte>(wire).first(protocol::kHeaderSize + 15),
                            keys.b.receive, plain).has_value());
}

TEST_CASE("crypto: each sequence gives a different ciphertext", "[crypto]") {
    const Pair keys = pair_keys();
    const auto x = sealed_ping(keys.a.send, 1);
    const auto y = sealed_ping(keys.a.send, 2);
    CHECK(std::vector<std::byte>(x.begin() + protocol::kHeaderSize, x.end()) !=
          std::vector<std::byte>(y.begin() + protocol::kHeaderSize, y.end()));
}

TEST_CASE("crypto: seal_packet refuses a plaintext the type does not allow", "[crypto]") {
    const Pair keys = pair_keys();
    std::array<std::byte, protocol::kMaxDatagram> out{};
    std::vector<std::byte> big(protocol::kMaxInner + 1);
    CHECK(seal_packet(PacketType::kData, HeaderFields{}, big, keys.a.send, out) == 0);
    big.resize(protocol::kMaxInner);
    CHECK(seal_packet(PacketType::kData, HeaderFields{}, big, keys.a.send, out) == protocol::kMaxDatagram);
    CHECK(seal_packet(PacketType::kKeepalive, HeaderFields{}, {}, keys.a.send, out) ==
          protocol::kHeaderSize + protocol::kTagSize);
    std::array<std::byte, protocol::kHeaderSize + protocol::kTagSize - 1> small{};
    CHECK(seal_packet(PacketType::kKeepalive, HeaderFields{}, {}, keys.a.send, small) == 0);
}
