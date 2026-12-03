# 0051. Stretch 5: Encrypt and authenticate the tunnel with X25519 and ChaCha20-Poly1305

- Status: Accepted
- Date: 2026-12-03
- Related: [`../spec.md`](../spec.md) FR-18, NFR-5, [`../roadmap.md`](../roadmap.md) Stretch goals, [`../protocol.md`](../protocol.md) chapter 2, chapter 3, chapter 4, 8.1, 9.5, chapter 12, chapter 14, [`../control_plane.md`](../control_plane.md) 1.2, 4.4, 4.5, 6.3, [`../architecture.md`](../architecture.md) 3.1, chapter 11, [ADR 0050](0050-stretch-4-tls-on-control-plane-and-telemetry-paths.md)

## Context

The tunnel is plaintext and has no authentication (v1 in `protocol.md` chapter 2). An on-path observer reads and changes game traffic. An off-path
attacker who knows only the peer's `peer_id` ends the session on both sides with one forged `HELLO` (10 seconds on our side, 50 seconds on the peer's side). Forged `CLOSE`
and forged `ROSTER` are accepted too.

Stretch 4 protected the control plane path with TLS and a server pin (ADR 0050). The instructor approved OpenSSL as a product dependency (`spec.md`
NFR-5). The client already links OpenSSL statically.

**An attempt and a join are the same.** The client does not retry on its own and there is no rejoin (`protocol.md` 9.6, `control_plane.md` 4.3). A new attempt
is a new join and gets a new `peer_id`. There is no path that opens a new attempt with a peer of the same `peer_id` (`protocol.md` 4.3).

## Decision

The repository owner decided the scope (including implementation) and items 2, 9, and 10 below. All three are the recommended options. This ADR decided the rest.

1. **Every tunnel packet is sealed with authenticated encryption.** `HELLO` and `HELLO_ACK` are sealed too. What it blocks is payload eavesdropping and tampering, header tampering,
   forged packets (especially `HELLO`, `CLOSE`, `ROSTER`), and replay. STUN is not covered
2. **No verification code.** That is a feature where people compare a hash of the two public keys by voice. Public keys travel over the control plane protected by TLS and
   the server pin. The remaining threat is the server itself swapping public keys, and the server is already trusted (`control_plane.md` 1.2). That limit is written in the 1.2 table
3. **One key pair per join.** Each `create_room` or `join_room` draws a fresh X25519 key pair (RFC 7748). The public key is uploaded as
   `public_key` (64 lowercase hex characters) of `register_candidate`. The peer receives it with the candidates in the ready element of `get_peers` and `host_report`.
   The host has one key pair per room, and the shared secret differs for each player. The private key never leaves the process
4. **The key is not carried in `HELLO`.** Carrying the key in `HELLO` leaves no key to authenticate the first `HELLO`. Carrying it over the control plane seals from `HELLO` on
5. **Pair keys.** The shared secret is X25519. It goes into HKDF-SHA256 (RFC 5869, no salt), and info is the label `sangtachi tunnel v2` followed by the two public keys
   in byte order, smaller first. It outputs 64 bytes: the first 32 bytes are the key for the direction sent by the side with the smaller public key, and the last 32 bytes are the key for the direction
   sent by the larger side. If the shared secret is 0 (a low-order point) or the two public keys are equal, no session can be made. It is the
   `CONTROL_PLANE_EXCHANGE_FAILED` row of `protocol.md` 9.6 ("could not build a session from the received peer information")
6. **Sealing is ChaCha20-Poly1305 (RFC 8439).** The nonce is the 12 bytes from header offset 8 (the sender's `peer_id`, `session_epoch`, `sequence`),
   used as on the wire. No extra bytes are spent. The AAD is the 20-byte header. The 16-byte tag follows the ciphertext, and `payload_length` is the
   sum of the two. Each direction has a different key, so the nonces of the two directions may overlap
7. **`sequence` does not wrap.** After a session has used `0xFFFFFFFF`, it sends nothing more and raises `tx_drop_seq_exhausted`. Wrapping
   would repeat a nonce under the same key. The peer ends that session by the idle timeout
8. **Receive order.** A tag check is added to 8.1 Common Checks. The new check 8 comes after check 7 (a peer that has a session), and its counter is `drop_bad_tag`. The retired list
   becomes check 9. Every check and side effect after check 8 uses the opened plaintext. The tag check needs the session's key, so it is after check 7. It is
   before the retired list, so `drop_retired_epoch` counts only late packets from the real peer
9. **9.5 Renegotiation stays.** A `HELLO` with another epoch must also pass 8.1 check 8 to become a trigger. Keys do not change within a join, so it is checked
   with the current pair keys. The two caps (`MAX_RENEGOTIATIONS`, `MIN_RENEG_INTERVAL_MS`) also stay
10. **The version goes to `0x02` and v1 compatibility is dropped.** The server rejects a `register_candidate` without `public_key` as `bad_request`. Old
    clients cannot register with the new server, and old packets are `drop_version` at 8.1 check 3
11. **Size.** `MAX_DATAGRAM` stays 1472. `MAX_INNER` shrinks from 1452 to 1436. Adapter MTU 1400 stays, and the headroom shrinks
    from 52 to 36 bytes. Even if the outer path MTU falls to 1464, nothing is fragmented
12. **Implementation.** The client uses X25519, HKDF, and ChaCha20-Poly1305 through OpenSSL EVP. It is a new shared module `tunnel/crypto` and brings in no OS
    headers. Sealing is in one place in the session's send path, opening in one place in the tunnel's receive path. The server checks only the format of the public key
13. **The test harness's fake peer implements the three algorithms with the Python standard library.** It is not product code. It is checked with RFC test vectors.
    The product uses only OpenSSL (the "developing our own cryptographic algorithm" of the `spec.md` exclusion list means designing a new algorithm)

## Alternatives

| Option | Content | Reason rejected |
|----|------|-----------|
| A | Carry the public key in `HELLO` | No key authenticates the first `HELLO`. A forged `HELLO` carrying a new epoch and the attacker's key triggers 9.5 Renegotiation as before |
| B | Add a verification code | Under the assumption of trusting the server it gains little. GUI and console screens and a human procedure are added |
| C | Remove 9.5 Renegotiation | There is no normal path that opens a new attempt with the same `peer_id`. Even so, removing it changes documents, code, and tests a lot. The owner chose to keep it |
| D | Check a `HELLO` with another epoch with a key newly received from the control plane | There is one key per join, so there is no new key within a join. Item 9 does the same with the current key |
| E | Bring in the WireGuard or Noise handshake | Round trips grow and it becomes a second copy of the current `HELLO` state machine. Key exchange is already done by the trusted control plane |
| F | AES-256-GCM | Slow on machines without hardware acceleration, and constant-time properties of software implementations are weaker. ChaCha20-Poly1305 has the same nonce and tag sizes without that concern |
| G | Carry the nonce separately in the packet | Bytes grow. The three header values are already unique within a direction |
| H | Put the tag check after the retired list | Forged packets get mixed into `drop_retired_epoch` |
| I | Bring a Python crypto library into the test harness | It is a test-only dependency and needs approval. With the standard library the three algorithms are short, and as a different implementation they check interoperability separately |
| J | The server filters low-order points in public keys | Under the assumption of trusting the server it gains nothing. The client filters them when building the pair keys |

## Consequences

**Gains.**

- An on-path observer cannot read game traffic or the roster
- A side without the pair keys cannot make a packet that will be accepted, even on the path. The forged `HELLO` that ended the session on both sides with only `peer_id`, forged `CLOSE`,
  and forged `ROSTER` are blocked
- Duplicate suppression runs on an authenticated `sequence`, so it becomes a real replay defense. The `HELLO_ACK` of 10.4 (c) path validation is sealed too, so path validation carries a
  MAC

**Costs.**

- 16 bytes are added to every packet and the maximum inner packet shrinks to 1436 bytes. MTU headroom shrinks
- Sealing and opening use CPU for every packet. The amount is measured with the Phase 9 tools (`roadmap.md` Stretch 5 verification)
- Server and client must be deployed together. Old clients cannot be used
- Each attempt costs one more X25519 and one more HKDF

**Remaining limits.**

- The server is trusted. The server, or whoever holds the server key, can swap public keys and become a man in the middle (`control_plane.md` 1.2)
- The header is plaintext. `peer_id`, `session_epoch`, `sequence`, length, timing, and addresses are visible
- An on-path attacker can drop or delay packets. It can send a real packet first from another source and pull the reply to that address, and that amount is bound by the shared budget for unverified
  destinations in 9.4
- A peer that holds the pair keys can still send anything. The caps on tables that grow with peer input (`protocol.md` chapter 3) stay
- Replaying an old epoch's `HELLO` under the same key after 2 minutes runs 9.5 again. Within one join there is no normal path where the peer changes its epoch, so such a
  `HELLO` does not arise

## What Was Checked

- **The three OpenSSL primitives.** With the development machine's vcpkg OpenSSL 3.5 (`x64-windows-static-md`), the test vectors of RFC 7748 6.1 X25519, RFC 5869 test case 3
  HKDF-SHA256, and RFC 8439 2.8.2 ChaCha20-Poly1305 matched
- **Low-order points.** With public keys 0 and 1, OpenSSL's X25519 derivation returned failure. OpenSSL filters an all-zero shared secret
