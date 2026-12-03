#include "sangtachi/tunnel/crypto.hpp"

#include <openssl/core_names.h>
#include <openssl/crypto.h>
#include <openssl/evp.h>
#include <openssl/kdf.h>
#include <openssl/params.h>

#include <algorithm>
#include <array>
#include <cstddef>
#include <cstring>
#include <memory>
#include <optional>
#include <span>
#include <string_view>

namespace sangtachi::tunnel {
namespace {

// protocol.md 4.6 키의 info 표지.
constexpr std::string_view kInfoLabel = "sangtachi tunnel v2";
// 4.1 헤더에서 nonce 가 되는 자리. peer_id, session_epoch, sequence 의 와이어 바이트 그대로다.
constexpr std::size_t kNonceOffset = 8;

struct PkeyFree {
    void operator()(EVP_PKEY* p) const noexcept { EVP_PKEY_free(p); }
};
struct PkeyCtxFree {
    void operator()(EVP_PKEY_CTX* p) const noexcept { EVP_PKEY_CTX_free(p); }
};
struct CipherCtxFree {
    void operator()(EVP_CIPHER_CTX* p) const noexcept { EVP_CIPHER_CTX_free(p); }
};
using Pkey = std::unique_ptr<EVP_PKEY, PkeyFree>;
using PkeyCtx = std::unique_ptr<EVP_PKEY_CTX, PkeyCtxFree>;
using CipherCtx = std::unique_ptr<EVP_CIPHER_CTX, CipherCtxFree>;

const unsigned char* u8(const std::byte* p) noexcept {
    return reinterpret_cast<const unsigned char*>(p);
}
unsigned char* u8(std::byte* p) noexcept {
    return reinterpret_cast<unsigned char*>(p);
}

std::optional<PublicKey> public_of(EVP_PKEY* pkey) {
    PublicKey out{};
    std::size_t len = out.size();
    if (EVP_PKEY_get_raw_public_key(pkey, u8(out.data()), &len) != 1 || len != out.size()) {
        return std::nullopt;
    }
    return out;
}

}  // namespace

std::optional<KeyPair> generate_key_pair() {
    PkeyCtx ctx(EVP_PKEY_CTX_new_id(EVP_PKEY_X25519, nullptr));
    EVP_PKEY* raw = nullptr;
    if (!ctx || EVP_PKEY_keygen_init(ctx.get()) != 1 || EVP_PKEY_keygen(ctx.get(), &raw) != 1) {
        return std::nullopt;
    }
    const Pkey pkey(raw);
    KeyPair pair;
    std::size_t len = pair.secret.size();
    if (EVP_PKEY_get_raw_private_key(pkey.get(), u8(pair.secret.data()), &len) != 1 ||
        len != pair.secret.size()) {
        return std::nullopt;
    }
    const auto pub = public_of(pkey.get());
    if (!pub) {
        return std::nullopt;
    }
    pair.public_key = *pub;
    return pair;
}

std::optional<KeyPair> key_pair_from_secret(const SecretKey& secret) {
    const Pkey pkey(EVP_PKEY_new_raw_private_key(EVP_PKEY_X25519, nullptr, u8(secret.data()),
                                                 secret.size()));
    if (!pkey) {
        return std::nullopt;
    }
    const auto pub = public_of(pkey.get());
    if (!pub) {
        return std::nullopt;
    }
    return KeyPair{secret, *pub};
}

std::optional<std::array<std::byte, kKeySize>> x25519(const SecretKey& secret,
                                                       const PublicKey& peer) {
    const Pkey own(EVP_PKEY_new_raw_private_key(EVP_PKEY_X25519, nullptr, u8(secret.data()),
                                                secret.size()));
    const Pkey other(
        EVP_PKEY_new_raw_public_key(EVP_PKEY_X25519, nullptr, u8(peer.data()), peer.size()));
    if (!own || !other) {
        return std::nullopt;
    }
    const PkeyCtx ctx(EVP_PKEY_CTX_new(own.get(), nullptr));
    std::array<std::byte, kKeySize> shared{};
    std::size_t len = shared.size();
    if (!ctx || EVP_PKEY_derive_init(ctx.get()) != 1 ||
        EVP_PKEY_derive_set_peer(ctx.get(), other.get()) != 1 ||
        EVP_PKEY_derive(ctx.get(), u8(shared.data()), &len) != 1 || len != shared.size()) {
        return std::nullopt;
    }
    return shared;
}

bool hkdf_sha256(std::span<const std::byte> ikm, std::span<const std::byte> info,
                 std::span<std::byte> out) {
    EVP_KDF* kdf = EVP_KDF_fetch(nullptr, "HKDF", nullptr);
    if (kdf == nullptr) {
        return false;
    }
    EVP_KDF_CTX* ctx = EVP_KDF_CTX_new(kdf);
    EVP_KDF_free(kdf);
    if (ctx == nullptr) {
        return false;
    }
    char digest[] = "SHA256";
    const OSSL_PARAM params[] = {
        OSSL_PARAM_construct_utf8_string(OSSL_KDF_PARAM_DIGEST, digest, 0),
        OSSL_PARAM_construct_octet_string(OSSL_KDF_PARAM_KEY,
                                          const_cast<std::byte*>(ikm.data()), ikm.size()),
        OSSL_PARAM_construct_octet_string(OSSL_KDF_PARAM_INFO,
                                          const_cast<std::byte*>(info.data()), info.size()),
        OSSL_PARAM_construct_end(),
    };
    const bool ok = EVP_KDF_derive(ctx, u8(out.data()), out.size(), params) == 1;
    EVP_KDF_CTX_free(ctx);
    return ok;
}

std::optional<PairKeys> derive_pair_keys(const KeyPair& local, const PublicKey& peer) {
    const int order = std::memcmp(local.public_key.data(), peer.data(), kKeySize);
    if (order == 0) {
        return std::nullopt;  // 4.6 키: 두 공개키가 같으면 두 방향 키가 같아진다
    }
    auto shared = x25519(local.secret, peer);
    if (!shared) {
        return std::nullopt;
    }
    const PublicKey& lo = order < 0 ? local.public_key : peer;
    const PublicKey& hi = order < 0 ? peer : local.public_key;
    std::array<std::byte, kInfoLabel.size() + 2 * kKeySize> info{};
    std::memcpy(info.data(), kInfoLabel.data(), kInfoLabel.size());
    std::memcpy(info.data() + kInfoLabel.size(), lo.data(), kKeySize);
    std::memcpy(info.data() + kInfoLabel.size() + kKeySize, hi.data(), kKeySize);

    std::array<std::byte, 2 * kKeySize> okm{};
    const bool ok = hkdf_sha256(*shared, info, okm);
    OPENSSL_cleanse(shared->data(), shared->size());
    if (!ok) {
        return std::nullopt;
    }
    // 앞 32바이트는 공개키가 작은 쪽이 보내는 방향, 뒤 32바이트는 큰 쪽이 보내는 방향이다.
    PairKeys keys;
    const auto first = std::span<const std::byte>(okm).first(kKeySize);
    const auto second = std::span<const std::byte>(okm).last(kKeySize);
    std::copy(first.begin(), first.end(), (order < 0 ? keys.send : keys.receive).begin());
    std::copy(second.begin(), second.end(), (order < 0 ? keys.receive : keys.send).begin());
    OPENSSL_cleanse(okm.data(), okm.size());
    return keys;
}

bool aead_seal(const AeadKey& key, std::span<const std::byte, kAeadNonceSize> nonce,
               std::span<const std::byte> aad, std::span<const std::byte> plaintext,
               std::span<std::byte> out) {
    if (out.size() < plaintext.size() + protocol::kTagSize) {
        return false;
    }
    const CipherCtx ctx(EVP_CIPHER_CTX_new());
    int len = 0;
    if (!ctx ||
        EVP_EncryptInit_ex(ctx.get(), EVP_chacha20_poly1305(), nullptr, u8(key.data()),
                           u8(nonce.data())) != 1 ||
        EVP_EncryptUpdate(ctx.get(), nullptr, &len, u8(aad.data()), static_cast<int>(aad.size())) != 1) {
        return false;
    }
    if (!plaintext.empty() &&
        EVP_EncryptUpdate(ctx.get(), u8(out.data()), &len, u8(plaintext.data()),
                          static_cast<int>(plaintext.size())) != 1) {
        return false;
    }
    if (EVP_EncryptFinal_ex(ctx.get(), u8(out.data() + plaintext.size()), &len) != 1) {
        return false;
    }
    return EVP_CIPHER_CTX_ctrl(ctx.get(), EVP_CTRL_AEAD_GET_TAG, static_cast<int>(protocol::kTagSize),
                               out.data() + plaintext.size()) == 1;
}

bool aead_open(const AeadKey& key, std::span<const std::byte, kAeadNonceSize> nonce,
               std::span<const std::byte> aad, std::span<const std::byte> sealed,
               std::span<std::byte> out) {
    if (sealed.size() < protocol::kTagSize) {
        return false;
    }
    const std::size_t text = sealed.size() - protocol::kTagSize;
    if (out.size() < text) {
        return false;
    }
    std::array<std::byte, protocol::kTagSize> tag{};
    std::copy(sealed.begin() + static_cast<std::ptrdiff_t>(text), sealed.end(), tag.begin());
    const CipherCtx ctx(EVP_CIPHER_CTX_new());
    int len = 0;
    if (!ctx ||
        EVP_DecryptInit_ex(ctx.get(), EVP_chacha20_poly1305(), nullptr, u8(key.data()),
                           u8(nonce.data())) != 1 ||
        EVP_DecryptUpdate(ctx.get(), nullptr, &len, u8(aad.data()), static_cast<int>(aad.size())) != 1) {
        return false;
    }
    if (text > 0 && EVP_DecryptUpdate(ctx.get(), u8(out.data()), &len, u8(sealed.data()),
                                      static_cast<int>(text)) != 1) {
        return false;
    }
    if (EVP_CIPHER_CTX_ctrl(ctx.get(), EVP_CTRL_AEAD_SET_TAG, static_cast<int>(tag.size()),
                            tag.data()) != 1) {
        return false;
    }
    // 태그는 여기서 판정한다. 틀리면 이미 쓴 평문은 버린다.
    return EVP_DecryptFinal_ex(ctx.get(), u8(out.data() + text), &len) == 1;
}

std::size_t seal_packet(PacketType type, const HeaderFields& fields,
                        std::span<const std::byte> plaintext, const AeadKey& key,
                        std::span<std::byte> out) {
    if (!payload_length_ok(type, plaintext.size())) {
        return 0;
    }
    const std::size_t total = protocol::kHeaderSize + plaintext.size() + protocol::kTagSize;
    if (out.size() < total) {
        return 0;
    }
    Header header;
    header.type = static_cast<std::uint8_t>(type);
    // payload_length_ok 가 평문을 kMaxInner 로 묶었으므로 16비트에 들어간다.
    header.payload_length = static_cast<std::uint16_t>(plaintext.size() + protocol::kTagSize);
    header.peer_id = fields.peer_id;
    header.session_epoch = fields.session_epoch;
    header.sequence = fields.sequence;
    const auto head = serialize_header(header);
    std::copy(head.begin(), head.end(), out.begin());

    const std::span<const std::byte> aad(out.data(), protocol::kHeaderSize);
    const std::span<const std::byte, kAeadNonceSize> nonce(out.data() + kNonceOffset, kAeadNonceSize);
    if (!aead_seal(key, nonce, aad, plaintext,
                   out.subspan(protocol::kHeaderSize, plaintext.size() + protocol::kTagSize))) {
        return 0;
    }
    return total;
}

std::optional<std::size_t> open_packet(std::span<const std::byte> datagram, const AeadKey& key,
                                       std::span<std::byte> out) {
    if (datagram.size() < protocol::kHeaderSize + protocol::kTagSize) {
        return std::nullopt;
    }
    const std::span<const std::byte> aad = datagram.first(protocol::kHeaderSize);
    const std::span<const std::byte, kAeadNonceSize> nonce(datagram.data() + kNonceOffset,
                                                           kAeadNonceSize);
    const auto sealed = datagram.subspan(protocol::kHeaderSize);
    if (!aead_open(key, nonce, aad, sealed, out)) {
        return std::nullopt;
    }
    return sealed.size() - protocol::kTagSize;
}

}  // namespace sangtachi::tunnel
