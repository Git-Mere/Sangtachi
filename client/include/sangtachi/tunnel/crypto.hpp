#pragma once

// 터널 암호 (protocol.md 2장 보안 모델, 4.6 봉인, 8.1 공통 검사 8번).
//
// 암호 기본 요소는 전부 OpenSSL 이다. 알고리즘을 직접 구현하지 않는다 (spec.md 제외 목록,
// architecture.md 11장). OS 헤더를 들이지 않는다.
//
// | 무엇 | 알고리즘 | 절 |
// |------|----------|-----|
// | 키 쌍 | X25519 (RFC 7748). 참가마다 하나 | 4.6 키 |
// | 쌍 키 | HKDF-SHA256 (RFC 5869). 솔트 없음, info 는 표지와 두 공개키 | 4.6 키 |
// | 봉인 | ChaCha20-Poly1305 (RFC 8439). nonce 는 헤더 오프셋 8~20, AAD 는 헤더 20바이트 | 4.6 봉인 |
//
// **비밀 키는 로그, 표준 출력, 파일에 쓰지 않는다.** 이 모듈은 로그를 내지 않는다.

#include "sangtachi/protocol_constants.hpp"
#include "sangtachi/tunnel/packet.hpp"

#include <array>
#include <cstddef>
#include <optional>
#include <span>

namespace sangtachi::tunnel {

inline constexpr std::size_t kKeySize = 32;
inline constexpr std::size_t kAeadNonceSize = 12;

using PublicKey = std::array<std::byte, kKeySize>;
using SecretKey = std::array<std::byte, kKeySize>;
using AeadKey = std::array<std::byte, kKeySize>;

struct KeyPair {
    SecretKey secret{};
    PublicKey public_key{};
};

// 새 키 쌍. OpenSSL 의 CSPRNG 를 쓴다. 실패하면 비어 있다.
[[nodiscard]] std::optional<KeyPair> generate_key_pair();
// 비밀 키에서 공개키를 다시 만든다. 시험과 시험 벡터가 쓴다.
[[nodiscard]] std::optional<KeyPair> key_pair_from_secret(const SecretKey& secret);

// X25519 공유 비밀. 결과가 전부 0 이면(저차 점) OpenSSL 이 실패를 돌려주고 여기도 비어 있다.
[[nodiscard]] std::optional<std::array<std::byte, kKeySize>> x25519(const SecretKey& secret,
                                                                    const PublicKey& peer);
// HKDF-SHA256. 솔트 없음. out 의 길이만큼 낸다.
[[nodiscard]] bool hkdf_sha256(std::span<const std::byte> ikm, std::span<const std::byte> info,
                               std::span<std::byte> out);

// 한 쌍의 두 방향 키 (protocol.md 4.6 키).
struct PairKeys {
    AeadKey send{};
    AeadKey receive{};
};

// 두 공개키가 같거나 공유 비밀을 만들지 못하면 비어 있다.
[[nodiscard]] std::optional<PairKeys> derive_pair_keys(const KeyPair& local, const PublicKey& peer);

// ChaCha20-Poly1305. 봉인은 plaintext.size() + kTagSize 바이트를 out 에 쓴다. out 이 모자라면 거짓.
[[nodiscard]] bool aead_seal(const AeadKey& key, std::span<const std::byte, kAeadNonceSize> nonce,
                             std::span<const std::byte> aad, std::span<const std::byte> plaintext,
                             std::span<std::byte> out);
// sealed 는 암호문 뒤에 태그다. 태그가 맞으면 평문을 out 에 쓰고 참. 틀리면 거짓이고 out 은 뜻이 없다.
[[nodiscard]] bool aead_open(const AeadKey& key, std::span<const std::byte, kAeadNonceSize> nonce,
                             std::span<const std::byte> aad, std::span<const std::byte> sealed,
                             std::span<std::byte> out);

// 4.6 봉인. 헤더를 쓰고 평문을 봉인해 잇는다. 쓴 바이트 수이고, 평문 길이가 8.1 6번에 어긋나거나
// out 이 모자라거나 봉인이 실패하면 0 이다.
[[nodiscard]] std::size_t seal_packet(PacketType type, const HeaderFields& fields,
                                      std::span<const std::byte> plaintext, const AeadKey& key,
                                      std::span<std::byte> out);

// 8.1 8번. check_common 을 지난 데이터그램을 연다. 평문 길이이고, 태그가 틀리면 비어 있다.
// out 은 kMaxInner 바이트 이상이어야 한다.
[[nodiscard]] std::optional<std::size_t> open_packet(std::span<const std::byte> datagram,
                                                     const AeadKey& key, std::span<std::byte> out);

}  // namespace sangtachi::tunnel
