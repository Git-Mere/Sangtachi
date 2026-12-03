"""시험 하네스의 터널 암호. 가짜 피어(cp_harness.py)가 진짜 클라이언트와 프로토콜 v2 로 말하려고 쓴다.

시험 전용이다. 제품(클라이언트)은 OpenSSL 을 쓴다(architecture.md 11장). 여기의 세 알고리즘은 새로 만든 것이
아니라 표준을 그대로 옮긴 것이다(spec.md 제외 목록이 막는 것은 알고리즘을 지어내는 것이다). 제어 서버 venv 에는
boto3 와 pytest 만 둔다(NFR-5). 그래서 표준 라이브러리만 쓴다. 빠르지 않고 상수 시간도 아니다. 시험에만 쓴다.

| 무엇 | 표준 |
|------|------|
| 키 교환 | X25519 (RFC 7748) |
| 쌍 키 | HKDF-SHA256 (RFC 5869). 솔트 없음 |
| 봉인 | ChaCha20-Poly1305 (RFC 8439). nonce 12바이트, 태그 16바이트 |

각 알고리즘은 RFC 의 시험 벡터로 확인한다(tests/test_tunnel_crypto.py). 클라이언트의 tests/tunnel/crypto_test.cpp 와
같은 벡터다.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import struct

KEY_SIZE = 32
TAG_SIZE = 16
HEADER_SIZE = 20
PAIR_INFO = b"sangtachi tunnel v2"

# ---------------------------------------------------------------- X25519 (RFC 7748)

_P = 2**255 - 19
_A24 = 121665


def _clamp(k: bytes) -> int:
    b = bytearray(k)
    b[0] &= 248
    b[31] &= 127
    b[31] |= 64
    return int.from_bytes(b, "little")


def _ladder(k: int, u: int) -> int:
    """RFC 7748 5장의 Montgomery ladder."""
    x1, x2, z2, x3, z3 = u, 1, 0, u, 1
    swap = 0
    for t in reversed(range(255)):
        bit = (k >> t) & 1
        swap ^= bit
        if swap:
            x2, x3, z2, z3 = x3, x2, z3, z2
        swap = bit
        a, b = (x2 + z2) % _P, (x2 - z2) % _P
        aa, bb = a * a % _P, b * b % _P
        e = (aa - bb) % _P
        c, d = (x3 + z3) % _P, (x3 - z3) % _P
        da, cb = d * a % _P, c * b % _P
        x3 = (da + cb) ** 2 % _P
        z3 = x1 * (da - cb) ** 2 % _P
        x2 = aa * bb % _P
        z2 = e * (aa + _A24 * e) % _P
    if swap:
        x2, z2 = x3, z3
    return x2 * pow(z2, _P - 2, _P) % _P


def x25519_raw(scalar: bytes, u: bytes) -> bytes:
    """RFC 7748 의 X25519 함수 그대로. 공유 비밀이 전부 0 인지는 보지 않는다(5.2 반복 벡터가 이것을 쓴다)."""
    if len(scalar) != KEY_SIZE or len(u) != KEY_SIZE:
        raise ValueError("X25519 inputs are 32 bytes")
    u_int = int.from_bytes(u, "little") & ((1 << 255) - 1)  # decodeUCoordinate 가 맨 위 비트를 지운다
    return _ladder(_clamp(scalar), u_int % _P).to_bytes(KEY_SIZE, "little")


def x25519(secret: bytes, peer_public: bytes) -> bytes | None:
    """공유 비밀. 전부 0 이면(저차 점) None (RFC 7748 6.1 의 검사)."""
    shared = x25519_raw(secret, peer_public)
    return None if shared == bytes(KEY_SIZE) else shared


def public_key(secret: bytes) -> bytes:
    return x25519_raw(secret, (9).to_bytes(KEY_SIZE, "little"))


def generate_key_pair() -> tuple[bytes, bytes]:
    """(비밀키, 공개키). 참가 한 번에 하나다."""
    secret = secrets.token_bytes(KEY_SIZE)
    return secret, public_key(secret)


# ---------------------------------------------------------------- HKDF-SHA256 (RFC 5869)

def hkdf_sha256(ikm: bytes, info: bytes, length: int, salt: bytes = b"") -> bytes:
    """솔트가 비면 해시 길이의 0 바이트를 쓴다(RFC 5869 2.2)."""
    if not 0 < length <= 255 * 32:
        raise ValueError("bad HKDF length")
    prk = hmac.new(salt or bytes(32), ikm, hashlib.sha256).digest()
    okm, block = b"", b""
    for i in range(1, -(-length // 32) + 1):
        block = hmac.new(prk, block + info + bytes([i]), hashlib.sha256).digest()
        okm += block
    return okm[:length]


def pair_keys(own_secret: bytes, own_public: bytes, peer_public: bytes) -> tuple[bytes, bytes] | None:
    """(보내는 키, 받는 키). 공유 비밀이 전부 0 이거나 두 공개키가 같으면 None.

    info 는 표지와 두 공개키를 바이트 순서로 작은 것부터 붙인 것이다. OKM 64바이트의 앞 32는 공개키가 작은 쪽이
    보내는 키, 뒤 32는 큰 쪽이 보내는 키다."""
    if own_public == peer_public:
        return None
    shared = x25519(own_secret, peer_public)
    if shared is None:
        return None
    lo, hi = sorted((own_public, peer_public))
    okm = hkdf_sha256(shared, PAIR_INFO + lo + hi, 64)
    low_key, high_key = okm[:32], okm[32:]
    return (low_key, high_key) if own_public == lo else (high_key, low_key)


# ---------------------------------------------------------------- ChaCha20-Poly1305 (RFC 8439)

_M32 = 0xFFFFFFFF


def _rotl(v: int, n: int) -> int:
    return ((v << n) & _M32) | (v >> (32 - n))


def _quarter(s: list, a: int, b: int, c: int, d: int) -> None:
    s[a] = (s[a] + s[b]) & _M32; s[d] = _rotl(s[d] ^ s[a], 16)  # noqa: E702
    s[c] = (s[c] + s[d]) & _M32; s[b] = _rotl(s[b] ^ s[c], 12)  # noqa: E702
    s[a] = (s[a] + s[b]) & _M32; s[d] = _rotl(s[d] ^ s[a], 8)  # noqa: E702
    s[c] = (s[c] + s[d]) & _M32; s[b] = _rotl(s[b] ^ s[c], 7)  # noqa: E702


def _chacha_block(key: bytes, counter: int, nonce: bytes) -> bytes:
    """RFC 8439 2.3."""
    init = [0x61707865, 0x3320646E, 0x79622D32, 0x6B206574, *struct.unpack("<8I", key), counter & _M32,
            *struct.unpack("<3I", nonce)]
    s = list(init)
    for _ in range(10):
        _quarter(s, 0, 4, 8, 12); _quarter(s, 1, 5, 9, 13); _quarter(s, 2, 6, 10, 14); _quarter(s, 3, 7, 11, 15)  # noqa: E702
        _quarter(s, 0, 5, 10, 15); _quarter(s, 1, 6, 11, 12); _quarter(s, 2, 7, 8, 13); _quarter(s, 3, 4, 9, 14)  # noqa: E702
    return struct.pack("<16I", *((x + y) & _M32 for x, y in zip(s, init)))


def chacha20(key: bytes, counter: int, nonce: bytes, data: bytes) -> bytes:
    """RFC 8439 2.4."""
    out = bytearray()
    for i in range(0, len(data), 64):
        block = _chacha_block(key, counter + i // 64, nonce)
        out += bytes(x ^ y for x, y in zip(data[i:i + 64], block))
    return bytes(out)


def poly1305(key: bytes, msg: bytes) -> bytes:
    """RFC 8439 2.5."""
    r = int.from_bytes(key[:16], "little") & 0x0FFFFFFC0FFFFFFC0FFFFFFC0FFFFFFF
    s = int.from_bytes(key[16:32], "little")
    p = (1 << 130) - 5
    acc = 0
    for i in range(0, len(msg), 16):
        n = int.from_bytes(msg[i:i + 16] + b"\x01", "little")
        acc = (acc + n) * r % p
    return ((acc + s) & ((1 << 128) - 1)).to_bytes(16, "little")


def _pad16(n: int) -> bytes:
    return bytes(-n % 16)


def _tag(key: bytes, nonce: bytes, aad: bytes, ciphertext: bytes) -> bytes:
    otk = _chacha_block(key, 0, nonce)[:32]
    mac_data = (aad + _pad16(len(aad)) + ciphertext + _pad16(len(ciphertext))
                + struct.pack("<QQ", len(aad), len(ciphertext)))
    return poly1305(otk, mac_data)


def aead_seal(key: bytes, nonce: bytes, aad: bytes, plaintext: bytes) -> bytes:
    """RFC 8439 2.8. 암호문 || 태그."""
    ciphertext = chacha20(key, 1, nonce, plaintext)
    return ciphertext + _tag(key, nonce, aad, ciphertext)


def aead_open(key: bytes, nonce: bytes, aad: bytes, sealed: bytes) -> bytes | None:
    """평문. 태그가 맞지 않거나 태그보다 짧으면 None."""
    if len(sealed) < TAG_SIZE:
        return None
    ciphertext, tag = sealed[:-TAG_SIZE], sealed[-TAG_SIZE:]
    if not hmac.compare_digest(_tag(key, nonce, aad, ciphertext), tag):
        return None
    return chacha20(key, 1, nonce, ciphertext)


# ---------------------------------------------------------------- 터널 패킷

def seal_packet(key: bytes, header: bytes, plaintext: bytes) -> bytes:
    """헤더 || 암호문 || 태그. nonce 는 헤더의 [8:20](peer_id, session_epoch, sequence), AAD 는 헤더 20바이트 전체다.

    헤더의 payload_length 는 부르는 쪽이 평문 길이 + 16 으로 쓴다."""
    if len(header) != HEADER_SIZE:
        raise ValueError("header is 20 bytes")
    return header + aead_seal(key, header[8:20], header, plaintext)


def open_packet(key: bytes, datagram: bytes) -> bytes | None:
    """평문. 태그가 맞지 않으면 None. 헤더 검사(8.1 공통 검사)는 부르는 쪽이 먼저 한다."""
    if len(datagram) < HEADER_SIZE + TAG_SIZE:
        return None
    header = datagram[:HEADER_SIZE]
    return aead_open(key, header[8:20], header, datagram[HEADER_SIZE:])
