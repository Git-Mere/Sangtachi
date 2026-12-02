# 0050. Stretch 4: TLS on the control plane and telemetry paths

- Status: Accepted
- Date: 2026-12-02
- Related: [`../spec.md`](../spec.md) NFR-4, NFR-5, NFR-10, [`../roadmap.md`](../roadmap.md) Stretch goals, [`../control_plane.md`](../control_plane.md) 1.2, chapter 3, 7.2, 8.2, 8.3, [`../architecture.md`](../architecture.md) 3.4, 3.5, chapter 11, [ADR 0039](0039-decisions-before-phase-9.md)

## Context

The control plane path is plaintext TCP and has no caller authentication (`control_plane.md` 1.2 Trust Assumptions). An on-path observer reads
`room_id`, `peer_token`, and both sides' endpoints. Reading the host's `peer_token` lets it impersonate the host and accept its own join. The
private addresses of local candidates leak too. Stretch 5 plans to carry the public keys of tunnel encryption over this path, so if this path
is plaintext, those public keys can be swapped.

The telemetry service uses the same plaintext path. Its records contain `room_id` (`architecture.md` 3.4 Telemetry Service). The telemetry
server imports and uses the control server's HTTP parsing and accept loop.

The instructor approved OpenSSL as a product dependency (`spec.md` NFR-5).

## Decision

The repository owner decided.

1. **TLS goes on both the control plane path and the telemetry path.** Leaving telemetry plaintext leaks `room_id` over that path. The two
   servers share the accept loop, so changing them together is smaller
2. **Caller authentication is not extended.** Requests after a join are checked with `peer_token` as now. That anyone can create a room, and
   `create_room` abuse, stay as accepted limits (`control_plane.md` 1.2)
3. **Only TLS 1.3 is used.** The ports stay as they are (control plane 8000, telemetry 8001). No plaintext listener is left, and there is no
   path that falls back to plaintext
4. **The server certificate is self-signed, and the client checks it only by public key pinning.** The pin is the SHA-256 of the
   certificate's public key info (SPKI), in the format `sha256//<base64>`. It is the same format as `curl --pinnedpubkey`, so the check
   procedure uses it as is. The client does not check the CA chain, the name, or the validity period. The two services use the same key on the
   same instance, so there is one pin
5. **The pin is built in like the server address and overridden by a startup argument.** The CMake value `SANGTACHI_SERVER_PIN`, the argument
   `--server-pin`. If a control server or telemetry service address exists but there is no pin, it is a startup failure. Test builds leave it
   empty and the test harness gives it as an argument
6. **The server private key is created on the instance and never leaves it.** The deployment tool creates the key and fetches only the pin.
   Changing the key changes the pin and the release build is made again. Creating the key for the first time is creating a credential, so it
   is done after the repository owner approves
7. **The client TLS layer sits on the current TCP seam with OpenSSL memory BIOs.** Socket calls, time limits, and the abort event check stay
   with `platform/{win32,posix}/tcp`. The TLS layer is shared code that brings in no OS headers (`control/`)
8. **The TCP connection and the TLS handshake are bound into one connect stage and finish within `CLIENT_CONNECT_TIMEOUT_S` (3).** The
   9-second cap on one request stays. The calculations that rely on that cap (such as the 90-second orphan reclaim in `control_plane.md`) do
   not have to be redone
9. **A TLS failure is a transport error.** Both a handshake failure and a pin mismatch are classified as a transient error of
   `control_plane.md` 8.3, and the cause is left in the log's `control.transport`
10. **The server accepts in plaintext, takes an in-progress request slot, and starts TLS inside it.** The handshake time falls within that
    connection's `SERVER_READ_TIMEOUT_S` (5). A connection in the middle of the handshake also counts toward `MAX_INFLIGHT`. With no slot, the
    connection is dropped without a handshake and without a response. The current plaintext `503` response goes away; for the client both are
    transient errors, so the retry rule is the same. `MAX_REJECTING`, used only for that `503` rejection, goes away too
11. **The wait after answering a request not read in full (linger) does not close the write side over TLS.** asyncio's TLS transport does not
    support closing only the write side (see "What Was Checked" below). After sending the response, the remaining input is read and discarded
    up to the current caps, and then the connection is closed.
    The TLS shutdown on close ends within 1 second (`TLS_SHUTDOWN_TIMEOUT_S`), and past that the connection is aborted. The in-progress
    request slot is released only after the connection is closed. Leaving asyncio's default wait of 30 seconds would let connections that
    never answer the shutdown pile up outside the slots
12. **How the dependency comes in.** Windows gets OpenSSL 3 through a vcpkg manifest at the repository root and links it statically (triplet
    `x64-windows-static-md`). No DLL is added to the distribution. Linux links the distribution's OpenSSL 3 dynamically (`libssl-dev` to build).
    The server uses the Python standard library `ssl`. It is not a new dependency

## Alternatives

| Option | Content | Reason rejected |
|----|------|-----------|
| A | A domain and a public CA (Let's Encrypt) certificate | Buying a domain, DNS, and certificate renewal operations come with it. The pinning approach is narrower as a check |
| B | Caller authentication with an app-wide secret (API key, client certificate) | It can be extracted from the distribution, so it blocks little. It only adds a secret to manage |
| C | User accounts | Needs sign-up, login, token renewal, and server validation. Far from the project goal |
| D | TLS on the control plane only, telemetry plaintext | `room_id` leaks through telemetry records |
| E | Open a new TLS port and keep the plaintext port | A security group change follows, and while a plaintext path remains, a fallback path exists |
| F | SChannel on Windows, OpenSSL on Linux | Two implementations doing the same work. OpenSSL is approved, so there is no benefit |
| G | The client hands the socket to OpenSSL (`SSL_set_fd`) | Time limits and abort event handling would have to be rewritten on the TLS side. The Windows socket handle type would also have to be matched |
| H | A separate time stage for the handshake | The cap on one request changes, so every calculation relying on that value would have to be redone. The server is one or two round trips away, so it fits in 3 seconds |
| I | Also accept TLS 1.2 | Both sides are our code, so there is no reason to accept an old version |

## Consequences

**What is gained.**

- An on-path observer cannot read `peer_token`, `room_id`, or endpoints. The path of hijacking a room by reading a token is closed
- The pin blocks a man in the middle impersonating the server. The path that carries the Stretch 5 public keys is protected

**What is paid.**

- A new connection is opened per request (`control_plane.md` 3.3), so each request has one more handshake round trip. `get_peers` polling
  latency and server CPU grow. Session resumption is not added. Session resumption only reduces server computation, not the number of round
  trips
- One connection holds a server in-progress request slot (`MAX_INFLIGHT`) longer by that round trip. Assuming the server is in us-west-2 and
  the round trip from Korea is 130~150ms, it grows from about 0.1 seconds to about 0.25 seconds per request (an unmeasured estimate). Still,
  DynamoDB capacity is what blocks first, so `MAX_INFLIGHT` stays at 32 ([ADR 0047](0047-room-limit-raised-to-10.md)). Measured after
  implementation with `ms` of `http.request`
- Changing the server key requires making the release build again
- Old clients cannot connect to the new server. The builds on the field-test machines are rebuilt
- A private key file appears on the instance. Its permission lets only the service user read it
- vcpkg and an OpenSSL source build enter the build, so the first setup gets longer

**Remaining limits.** The assumption that the server is trusted, that anyone can create a room, and the availability limits (concurrent
connection slot exhaustion, `create_room` abuse) stay as they are. `control_plane.md` 1.2 rewrites that table to match this decision.

## What Was Checked

- **OpenSSL on Windows.** On the development machine, the vcpkg bundled with VS built OpenSSL 3.5.10 as `x64-windows-static-md`. It took about
  3.6 minutes and produced the `libssl.lib` and `libcrypto.lib` static libraries. This vcpkg needs a baseline commit (`builtin-baseline`) in
  the manifest to run
- **OpenSSL on Linux.** The test machine `mere-galaxy` (Ubuntu 26.04) has `libssl-dev` 3.5.5
- **Linger over TLS.** On the development machine's Python 3.14.3, an asyncio connection that started TLS with `start_tls` had `can_write_eof()`
  false, and `write_eof()` raised `NotImplementedError`. Reading and discarding the 49,990 bytes of remaining input after sending the response
  was possible, and the client received the response. Whether the response arrives without a connection reset is measured again with 20
  repetitions (`roadmap.md` Stretch 4 verification)
