"""시험용 TLS 자료. 자체 서명 인증서와 키는 tls/ 에 있다 (roadmap.md 스트레치 4, control_plane.md 3.6).

키는 시험 전용이다. 배포 서버의 키는 인스턴스에서 만들고 밖으로 내보내지 않는다 (3.6).
tls/pin.txt 는 이 인증서의 고정값이고 시험 장치가 클라이언트에 준다. test_tls_files 가 인증서와 맞는지 본다.
"""

from __future__ import annotations

import base64
import hashlib
import ssl
from pathlib import Path

TLS_DIR = Path(__file__).resolve().parent / "tls"
CERT = TLS_DIR / "cert.pem"
KEY = TLS_DIR / "key.pem"
PIN_FILE = TLS_DIR / "pin.txt"


def server_context() -> ssl.SSLContext:
    from controlplane.server import tls_context

    return tls_context(str(CERT), str(KEY))


def client_context(max_version: ssl.TLSVersion | None = None) -> ssl.SSLContext:
    """서버 인증서를 확인하지 않는 시험 클라이언트. max_version 을 주면 그 버전까지만 협상한다."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    if max_version is not None:
        ctx.maximum_version = max_version
    return ctx


def _der_item(data: bytes, at: int) -> tuple[int, int, int]:
    """DER 원소 하나. (태그, 내용 시작, 내용 끝)."""
    tag = data[at]
    n = data[at + 1]
    at += 2
    if n & 0x80:
        size = int.from_bytes(data[at:at + (n & 0x7F)], "big")
        at += n & 0x7F
    else:
        size = n
    return tag, at, at + size


def spki_pin(cert_pem: str) -> str:
    """인증서의 SubjectPublicKeyInfo DER 의 SHA-256 을 sha256//<base64> 로 (3.6 고정값)."""
    der = ssl.PEM_cert_to_DER_cert(cert_pem)
    _, cert_at, _ = _der_item(der, 0)          # Certificate
    _, at, _ = _der_item(der, cert_at)         # tbsCertificate
    tag, _, end = _der_item(der, at)
    if tag == 0xA0:                            # [0] version 은 있을 수도 없을 수도 있다
        at = end
    for _ in range(5):                         # serialNumber, signature, issuer, validity, subject
        at = _der_item(der, at)[2]
    spki_end = _der_item(der, at)[2]
    return "sha256//" + base64.b64encode(hashlib.sha256(der[at:spki_end]).digest()).decode("ascii")
