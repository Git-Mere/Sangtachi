"""tests/harness/tunnel_crypto.py 의 시험. RFC 시험 벡터와 쌍 키, 봉인과 열기.

벡터는 클라이언트의 tests/tunnel/crypto_test.cpp 와 같다. 끝의 상호 운용 벡터는 같은 입력으로 클라이언트가 만든
바이트와 비교하려는 고정값이다.
"""

from __future__ import annotations

import struct

import pytest

from harness import tunnel_crypto as C

# RFC 7748 6.1
ALICE_SECRET = bytes.fromhex("77076d0a7318a57d3c16c17251b26645df4c2f87ebc0992ab177fba51db92c2a")
ALICE_PUBLIC = bytes.fromhex("8520f0098930a754748b7ddcb43ef75a0dbf3a0d26381af4eba4a98eaa9b4e6a")
BOB_SECRET = bytes.fromhex("5dab087e624a8a4b79e17f8b83800ee66f3bb1292618b6fd1c2f8b27ff88e0eb")
BOB_PUBLIC = bytes.fromhex("de9edb7d7b7dc1b4d35b61c2ece435373f8343c85b78674dadfc7e146f882b4f")
SHARED = bytes.fromhex("4a5d9d5ba4ce2de1728e3bf480350f25e07e21c947d19e3376f09b3c1e161742")


def test_x25519_matches_rfc7748_6_1():
    assert C.public_key(ALICE_SECRET) == ALICE_PUBLIC
    assert C.public_key(BOB_SECRET) == BOB_PUBLIC
    assert C.x25519(ALICE_SECRET, BOB_PUBLIC) == SHARED
    assert C.x25519(BOB_SECRET, ALICE_PUBLIC) == SHARED


@pytest.mark.parametrize("scalar,u,out", [
    # RFC 7748 5.2. 둘째 행의 u 는 맨 위 비트가 켜져 있다(decodeUCoordinate 가 지운다).
    ("a546e36bf0527c9d3b16154b82465edd62144c0ac1fc5a18506a2244ba449ac4",
     "e6db6867583030db3594c1a424b15f7c726624ec26b3353b10a903a6d0ab1c4c",
     "c3da55379de9c6908e94ea4df28d084f32eccf03491c71f754b4075577a28552"),
    ("4b66e9d4d1b4673c5ad22691957d6af5c11b6421e0ea01d42ca4169e7918ba0d",
     "e5210f12786811d3f4b7959d0538ae2c31dbe7106fc03c3efc4cd549c715a493",
     "95cbde9476e8907d7aade45cb4b873f88b595a68799fa152e6f8f7647aac7957"),
])
def test_x25519_matches_rfc7748_5_2(scalar, u, out):
    assert C.x25519_raw(bytes.fromhex(scalar), bytes.fromhex(u)).hex() == out


@pytest.mark.parametrize("rounds,out", [
    (1, "422c8e7a6227d7bca1350b3e2bb7279f7897b87bb6854b783c60e80311ae3079"),
    (1000, "684cf59ba83309552800ef566f2f4d3c1c3887c49360e3875f2eb94d99532c51"),
])
def test_x25519_iteration_vector(rounds, out):
    """RFC 7748 5.2 의 반복. k = u = 9 에서 시작해 k, u = X25519(k, u), k."""
    k = u = (9).to_bytes(32, "little")
    for _ in range(rounds):
        k, u = C.x25519_raw(k, u), k
    assert k.hex() == out


@pytest.mark.parametrize("point", [bytes(32), (1).to_bytes(32, "little")])
def test_a_low_order_point_gives_no_shared_secret(point):
    assert C.x25519_raw(ALICE_SECRET, point) == bytes(32)
    assert C.x25519(ALICE_SECRET, point) is None
    assert C.pair_keys(ALICE_SECRET, ALICE_PUBLIC, point) is None


def test_hkdf_sha256_matches_rfc5869_case_3():
    okm = C.hkdf_sha256(bytes([0x0B]) * 22, b"", 42)
    assert okm.hex() == ("8da4e775a563c18f715f802a063c5a31b8a11f5c5ee1879ec3454e5f3c738d2d"
                         "9d201395faa4b61a96c8")


AEAD_KEY = bytes(range(0x80, 0xA0))
AEAD_NONCE = bytes.fromhex("070000004041424344454647")
AEAD_AAD = bytes.fromhex("50515253c0c1c2c3c4c5c6c7")
AEAD_PLAIN = (b"Ladies and Gentlemen of the class of '99: If I could offer you only one tip for the future, "
              b"sunscreen would be it.")
AEAD_SEALED = bytes.fromhex(
    "d31a8d34648e60db7b86afbc53ef7ec2a4aded51296e08fea9e2b5a736ee62d63dbea45e8ca9671282fafb69"
    "da92728b1a71de0a9e060b2905d6a5b67ecd3b3692ddbd7f2d778b8c9803aee328091b58fab324e4fad675945"
    "585808b4831d7bc3ff4def08e4b7a9de576d26586cec64b6116"
    "1ae10b594f09e26a7e902ecbd0600691")


def test_aead_matches_rfc8439_2_8_2():
    assert C.aead_seal(AEAD_KEY, AEAD_NONCE, AEAD_AAD, AEAD_PLAIN) == AEAD_SEALED
    assert C.aead_open(AEAD_KEY, AEAD_NONCE, AEAD_AAD, AEAD_SEALED) == AEAD_PLAIN


def test_aead_refuses_a_changed_aad_and_a_short_input():
    assert C.aead_open(AEAD_KEY, AEAD_NONCE, AEAD_AAD[:-1] + b"\x00", AEAD_SEALED) is None
    assert C.aead_open(AEAD_KEY, AEAD_NONCE, AEAD_AAD, AEAD_SEALED[:15]) is None


def test_the_two_sides_derive_mirrored_pair_keys():
    a = C.pair_keys(ALICE_SECRET, ALICE_PUBLIC, BOB_PUBLIC)
    b = C.pair_keys(BOB_SECRET, BOB_PUBLIC, ALICE_PUBLIC)
    assert a[0] == b[1] and a[1] == b[0] and a[0] != a[1]
    # 같은 공개키 둘은 쌍이 아니다.
    assert C.pair_keys(ALICE_SECRET, ALICE_PUBLIC, ALICE_PUBLIC) is None


def test_generated_key_pairs_differ_and_agree():
    xs, xp = C.generate_key_pair()
    ys, yp = C.generate_key_pair()
    assert xp != yp and C.public_key(xs) == xp
    assert C.pair_keys(xs, xp, yp)[0] == C.pair_keys(ys, yp, xp)[1]


def _ping_header(seq=7):
    # magic, version 2, PING, payload_length 8 + 16, peer_id, session_epoch, sequence
    return struct.pack(">IBBHIII", 0x53414E47, 0x02, 0x05, 24, 0x11111111, 0xAAAA0001, seq)


PING_ID = (0x0102030405060708).to_bytes(8, "big")


def test_a_sealed_packet_opens_with_the_peer_receive_key_and_nothing_else():
    a = C.pair_keys(ALICE_SECRET, ALICE_PUBLIC, BOB_PUBLIC)
    b = C.pair_keys(BOB_SECRET, BOB_PUBLIC, ALICE_PUBLIC)
    wire = C.seal_packet(a[0], _ping_header(), PING_ID)
    assert len(wire) == 20 + 8 + 16 and wire[:20] == _ping_header()
    assert C.open_packet(b[1], wire) == PING_ID
    # 헤더(AAD 와 nonce), 암호문, 태그의 비트 하나씩.
    for i in range(len(wire)):
        bad = bytearray(wire)
        bad[i] ^= 0x01
        assert C.open_packet(b[1], bytes(bad)) is None, i
    assert C.open_packet(b[0], wire) is None and C.open_packet(a[1], wire) is None
    assert C.open_packet(b[1], wire[:35]) is None


def test_each_sequence_gives_a_different_ciphertext():
    key = C.pair_keys(ALICE_SECRET, ALICE_PUBLIC, BOB_PUBLIC)[0]
    assert C.seal_packet(key, _ping_header(1), PING_ID)[20:] != C.seal_packet(key, _ping_header(2), PING_ID)[20:]


# 상호 운용 벡터. RFC 7748 의 Alice 와 Bob 의 쌍 키, Alice 의 보내는 키로 봉인한 PING(peer_id 0x11111111,
# epoch 0xAAAA0001, sequence 7, ping_id 0x0102030405060708). 이 파일의 구현이 만든 값이다. 쌍 키 64바이트는
# openssl kdf HKDF 의 출력과 같았다. 클라이언트(OpenSSL)가 같은 입력으로 같은 바이트를 내야 한다.
INTEROP_ALICE_SEND = "ac70d44be58661524f88a4e3bb15bf4da8b09a701ac6032b90b3f33bc51c0ae8"
INTEROP_BOB_SEND = "3076b10c28e7ac6d5f28a25a4617af3b559a12309e2926e00a1daaa9d3b0b487"
INTEROP_PING = "53414e470205001811111111aaaa00010000000752c5b67cbf3007d555d9aa6bc115690860d0452031ee2c50"


def test_the_interop_vector():
    a = C.pair_keys(ALICE_SECRET, ALICE_PUBLIC, BOB_PUBLIC)
    assert (a[0].hex(), a[1].hex()) == (INTEROP_ALICE_SEND, INTEROP_BOB_SEND)   # Alice 의 공개키가 작다
    assert C.seal_packet(a[0], _ping_header(), PING_ID).hex() == INTEROP_PING
