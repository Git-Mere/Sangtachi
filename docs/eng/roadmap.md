# Roadmap

**Project:** Direct-First P2P Virtual Network for Multiplayer Games
**Term:** CSP 400, Fall 2026
**Requirements:** [`spec.md`](spec.md) / **Design:** [`architecture.md`](architecture.md) / **Protocol:** [`protocol.md`](protocol.md)

> Korean version: [`../kor/roadmap.md`](../kor/roadmap.md)

This document is the phase-level plan. What to do first right now is in [`plan.md`](../kor/plan.md).

---

## Requirement Traceability

Maps each ID in [`spec.md`](spec.md) to the phase that satisfies it. No ID may be left untraced.

| Phase | Requirements satisfied |
|-------|------------------------|
| 1 | FR-1, C-2 |
| 2 | FR-2, FR-3, NFR-4, NFR-9 |
| 3 | FR-4, FR-5, C-3 |
| 4 | FR-6, FR-7, FR-8 (up to the minimum `DATA` round trip), FR-13 (partial), FR-16, NFR-9, M-1 to M-6 |
| 5 | FR-8 (loss and reordering accounting), FR-13, NFR-3 |
| 6 | FR-9, NFR-5, NFR-6, T-1, T-2 |
| 7 | FR-10, FR-11, NFR-2, NFR-6, T-3 |
| 8 | FR-12, FR-15, NFR-5, T-4, T-5, T-7 |
| 9 | FR-14, NFR-7, NFR-10, T-6, A-1 to A-3 |
| Stretch 1 | FR-17 |
| Stretch 5 | FR-18 |
| All phases | NFR-1, NFR-8, C-1, C-4, C-5 |

**NFR-4 (own implementation) is not judged by a behavior test.** Whether we wrote the STUN,
NAT traversal, tunnel, routing, and session management ourselves is only visible by reading the
code. That item sits in the Phase 2 verification.

---

## Ordering Principle

Phases are ordered by **technical risk**, not by difficulty. The most uncertain assumption (does UDP
hole punching actually work across arbitrary NAT environments?) is validated first. The virtual
adapter and game integration start only after that assumption is proven.

On scope overrun, work is dropped in reverse order of the priorities below.

```text
P0: UDP + STUN + endpoint exchange + hole punching + tunnel header + minimum DATA round trip + local record (Phases 1-4)
P1: Protocol robustness. Loss and reordering accounting, fuzz defenses, long-duration stability                (Phase 5)
P2: Wintun + virtual IP + Minecraft + minimum GUI                                                              (Phases 6-8)
P3: Telemetry + diagnostics + analysis                                                                         (Phase 9)
P4: Encryption + relay + extra platforms                                                                       (stretch)
```

---

## Phase 1: Core UDP Networking

- **Goal:** Establish the C++ networking fundamentals.
- **Priority:** P0
- **Requirements:** The [Requirement Traceability](#requirement-traceability) table is the source. Not repeated here

### Tasks

- Relocate the repository to the target layout (`src/` -> `client/src/`, create `control-server/`)
- Set up the C++20 project with CMake. The warning level and the test executable are fixed here
- Add the test executable and register it with CTest ([ADR 0005](decisions/0005-test-framework-catch2.md))
- Wrap Winsock2 initialization and teardown (`WSAStartup` / `WSACleanup`)
- Implement a UDP socket wrapper (`socket`, `bind`, `sendto`, `recvfrom`, `WSAEventSelect` event handle)
- Implement the event loop skeleton. `WaitForMultipleObjects`, timer deadline computation, drain pattern ([`concurrency.md`](concurrency.md))
- Implement the endpoint representation type (parsing, comparison, printing)
- Send and receive UDP packets between two known endpoints
- Add basic logging

### Deliverable

```text
Client A <------ UDP ------> Client B
```

### Verification

- Bidirectional message exchange succeeds between two machines on the same LAN (or two processes on one machine)
- Received content matches sent content byte for byte
  - The test-only inputs that judged the two items above no longer exist. Now the `DATA` round-trip match in the Phase 4
    verification checks the same property. The rationale is [ADR 0028](decisions/0028-remove-test-peer-raw.md)
- On a socket error the process does not die and the error code is logged
- Console command queue cap ([`concurrency.md`](concurrency.md) chapter 6 Telemetry Isolation).
  **Observe with the consumer stopped**
  - If `[loop]` drains the queue, pushing 17 lines never overflows. Use either a queue-unit test with
    consumption blocked or a test that deliberately holds `[loop]` and injects 17 lines
  - Under that condition the first 16 lines remain in order and the 17th is dropped and
    `console_queue_dropped` increments
  - An implementation that evicts the oldest entry is caught here

  > **Why.** Without pinning the condition, a correct implementation also fails.
- Confirm the bind contract ([`protocol.md`](protocol.md) 6). After binding to `INADDR_ANY` and port
  0, `getsockname` returns a **non-zero port** and that value is logged. Launching the same
  executable twice on one machine starts both (with a fixed port the second would fail)
- `SO_RCVBUF` contract (`protocol.md` 6). Three pass conditions
  - The requested value is `262144`. Read it from `rcvbuf_requested` in the log
  - The set call actually exists
  - The applied value is at least the one-round budget of 94208 bytes. Read it from `rcvbuf_applied`
  - Logging both values is the `socket.bind` contract in `architecture.md` 9

  > **Why.** Checking only the applied value lets an implementation that requested 128KB pass while
  > violating chapter 6.
- Multiple datagrams that arrived on a single signal are processed in the same round (drain pattern works)
- An oversized datagram does not break batching. **Run the two paths separately**
  (`concurrency.md` chapter 3 One Loop Iteration)
  - (a) Exactly 1473 bytes is caught by the length comparison (`n > MAX_DATAGRAM`)
  - (b) 1474 bytes or more is caught by `WSAEMSGSIZE`
  - Insert each between several normal datagrams. Check that the oversized one increments
    `drop_oversize_datagram` and that the normal datagrams that follow in the same round keep being
    processed

  > **Why.** Testing only (a) lets an implementation that ends the round on `WSAEMSGSIZE` pass.
- Periodic timers keep expiring while receive traffic never stops (drain budget works).
  **Pin "keep" to a value**
  - Criterion. With receive load above the budget applied continuously for 10 seconds, `elapsed_ms`
    of the test build's 200ms periodic timer (`timer.tick name=probe200`) does not exceed 400
    (`architecture.md` 9)
  - Read the interval from that field, not from a timestamp on the log line. The log format has no
    timestamp
  - Make the load actually exceed the budget. In the test build, add a per-datagram delay in
    `classify` to make the overrun deterministic, and record that delay value
  - Confirm that a mutant with the drain budget code removed `FAIL`s this criterion

  > **Why.** Without a numeric tolerance, a timer that fires in an incidental gap in the load passes,
  > so an implementation without a budget is not filtered. If the loopback generator cannot outrun
  > processing, the queue is empty every round and an implementation without a budget also passes.
  > If the mutant passes, this case does not yet protect anything.
- `cmake --build` succeeds with **zero warnings at MSVC `/W4`**. Without the level written down,
  the same sentence passes at the default warning level and "no warnings" means something
  different per compiler setting
  - Fix the level and `/WX` (warnings as errors) in the CMake configuration. That is what keeps a
    person from counting this item by eye
  - Apply it only to the targets of this repository. Applying it to an outside library ties the
    build to that version of the library

---

## Phase 2: STUN Client

- **Goal:** Discover the public UDP endpoint of a client behind NAT.
- **Priority:** P0
- **Requirements:** The [Requirement Traceability](#requirement-traceability) table is the source. Not repeated here

### Tasks

- Study the Binding Request/Response parts of RFC 5389
- Build the Binding Request packet (header, magic cookie)
- Generate transaction IDs and match responses
- Send requests to public STUN servers. **Which servers, how the two are chosen, and how they are
  switched on failure are decided by [`architecture.md`](architecture.md) 3.5 Startup Inputs.** Do
  not hard-code server addresses
- Handle startup inputs. The argument list and format are in `architecture.md` 3.5. This Phase needs
  `--stun`; `--server` and `--room` are accepted and stored only
- Parse the Binding Response
- Iterate STUN attributes (TLV)
- Decode `XOR-MAPPED-ADDRESS`
- Print the discovered public IP and port
- Handle timeouts and malformed responses

### Deliverable

```text
INFO socket.bind local=0.0.0.0:51000 rcvbuf_requested=262144 rcvbuf_applied=262144
WARN stun.duplicate server=stun1.l.google.com:19302 same_as=stun.l.google.com:19302
INFO stun.result server=stun.l.google.com:19302 mapped=x.x.x.x:51000
INFO stun.result server=stun.cloudflare.com:3478 mapped=x.x.x.x:51000
```

**Why the second line is not the second entry of the list.** If the first two names of the default
list resolve to the same address, the later one is dropped and the next entry takes its place
([`architecture.md`](architecture.md) 3.5 Startup Inputs). Which names collide is decided by the DNS
answer at the time, so the lines above are one example.

The bound endpoint is `0.0.0.0:<port>` ([`protocol.md`](protocol.md) 6). An interface address
(`192.168.x.x`) is a **local candidate** of 10.1 Candidate Collection and Hygiene, and collecting it
is Phase 4.

### Verification

- The verdict for this Phase is **successful parsing of responses from two STUN servers.** Decoding
  `XOR-MAPPED-ADDRESS` from each response to obtain a public endpoint is a pass
  - Agreement with an external IP-check service is recorded for reference only. That service is a TCP
    path and may differ from the UDP send path. [`spec.md`](spec.md) M-2 keeps that observation as
    reference for the same reason
  - Which servers to query and how observations are recorded are set by the items below
- Responses with a different transaction ID are ignored
- Pointing at a non-responding address yields `STUN_DISCOVERY_FAILED` in the **log** of
  [`architecture.md`](architecture.md) 9 after the timeout, with no infinite wait. The M-6 local
  record file is a Phase 4 deliverable and does not exist in this Phase
- Truncated responses or a wrong magic cookie are rejected without a crash
- Query at least two public STUN servers and record each server-reflexive address. **Identical results are not required.** If servers differ, record the observation as destination-dependent mapping
  - **The record is kept outside the repository.** The observation contains a public IP, for the same
    reason the raw measurements under `tools/nat-probe/` are kept locally via `.gitignore`. The
    repository only states how many observations there were and whether the servers differed
  - `scripts/e2e-check.ps1` does not judge this item. That script has to run without a network, so it
    does not call public servers
- NFR-4 verdict. **Read the code** to confirm that STUN message construction, parsing, and retry are
  our own. An implementation that calls an external STUN library is caught here. A behavior test does
  not tell the two apart
- Confirm via log that the socket used for STUN is the same socket later used for hole punching and
  the tunnel. **This is reference only.** It is self-reported, so an implementation that opened a
  new socket can print the same line. The on-the-wire verdict belongs to Phase 4 verification, where
  capture is possible

---

## Phase 3: AWS Coordination Server

- **Goal:** Peers find each other and exchange candidate information.
- **Priority:** P0
- **Requirements:** The [Requirement Traceability](#requirement-traceability) table is the source. Not repeated here

### Tasks

- **The control plane schema is fixed by [`control_plane.md`](control_plane.md).** Operations,
  encoding, errors, identifiers, state transitions, and the DynamoDB table design (partition key,
  sort key, items, conditional writes, TTL) are there
  - This Phase implements that document. It does not design
  - If a value is missing from the document, fix the document first instead of deciding it in code
  - The decision to switch the store from SQLite and its cost are in
    [ADR 0004](decisions/0004-state-store-dynamodb.md)
- Local tests run on DynamoDB local. It runs as a Docker container ([ADR 0014](decisions/0014-control-server-tests-pytest-and-docker.md)). **The consistency path is not judged there, though.** Local reads usually look up to date, so a missing `ConsistentRead` does not show (ADR 0004)
- **The case tables of `control_plane.md` (their places are listed in its chapter 9 Verification) live in
  `control-server/tests/` and the document points at those files.** A table kept in two places gets
  fixed in one and drifts. Attach a mutation test to each table (`control-server/tests/mutants/`)
  - Rows that need the store to run (`needs="store"`) are unblocked when the store layer is built,
    and the store-side mutants are attached at that time
- Deploy the Python control server to AWS EC2. systemd service, security group TCP 8000. **Run the
  deployment procedure once for real, then put it in a tool and have the document point at it**
  (`control_plane.md` 7.6). The results of the deployment environment and account-side checks are
  also in that section
  - The deployment tool is `tools/cp-deploy/`. The time limits and retry counts used when the server
    calls DynamoDB belong to `control_plane.md` 7.6 Configuration and Deployment
- Implement room creation (`create_room`, idempotency nonce)
- Implement room join (`join_room`. There is one form. There is no rejoin)
- Virtual IP allocation (`VIP#` conditional-write claim)
- Candidate endpoint registration (`register_candidate`, server-side sanitation). Local candidates are used when both peers are on the same LAN
- Implement the host periodic report (`host_report`. Lease renewal, slot reclamation, pair confirmation recorded once)
- Peer information exchange (`get_peers`, monotonic-clock `elapsed_since_ready_ms`)
- Per-source rate limiting and `MAX_INFLIGHT`
- Store room/peer state in DynamoDB
- Implement the C++ control plane client. The `[control]` thread and two queues
  ([`concurrency.md`](concurrency.md) chapter 8 The `[control]` Thread), a minimal HTTP/1.1 client,
  error classification and retry (`control_plane.md` 8)
- Complete startup input handling. `--server` and `--room` are actually used
  ([`architecture.md`](architecture.md) 3.5)
  - Make `--room` given without a role a startup failure. It passes today because this is the
    Phase 1-2 path
- The lobby commands `host`, `join`, `leave` and the `FAIL` line (`architecture.md` 3.5 Startup
  Inputs, `concurrency.md` chapter 7 Lobby)
  - When an attempt fails, emit the `FAIL` line. Today only the `session.failed` log is emitted.
    Whether it then goes to the lobby follows the triggers of `concurrency.md` chapter 7 Lobby
  - Discard the late response of an attempt that `leave` aborted (`concurrency.md` chapter 8 The
    `[control]` Thread)
- **The client of this Phase stops at step 8 of `control_plane.md` 8.4 From Launch to Punch.** Steps 9
  and 10 (punch and session) are Phase 4
  - A player emits one `control.peers` line on the first response in which the condition of step 7
    still holds after step 8, and stops `get_peers` polling. After that it stays in the room until
    `leave` or `quit`
  - The host, for each peer, emits that peer's `control.peers` line on the first response in which
    that pair is `ready: true` and has peer candidates that went through step 8. The `host_report`
    cycle keeps running
  - The candidates of step 6 are reflexive candidates only. Local candidate gathering is Phase 4
  - The fields of `control.peers` belong to `architecture.md` chapter 9 Telemetry and Records. The
    candidates are the list after the hygiene of step 8

### Deliverable

Two clients on different networks obtain each other's endpoints through AWS.

### Verification

**Basic behavior.**

- The room creator receives `10.100.0.1` and the joiner `10.100.0.2`
- Joining the same room twice does not allocate a duplicate virtual IP
- The `get_peers` response includes the peer's virtual IP and public endpoint
- Room state survives a server restart. **Without any restore procedure,** the first request right
  after restart reads directly from DynamoDB ([`control_plane.md`](control_plane.md) 6.1 Storage
  Contracts, store 5)
- Joining a non-existent room yields a clear error response
- **The control server has no metrics collection endpoint.** Telemetry is a separate service and
  belongs to Phase 9 ([`architecture.md`](architecture.md) 3.4 Telemetry Service)

**Store contract and concurrency.**

- **Every place that reads room/peer items uses `ConsistentRead=true`** (`control_plane.md` 6.1
  store 1). Not only `get_peers`. Read the code directly. This cannot be judged by a behavioral test

  > **Why.** Eventually consistent reads usually return the latest value too, so the test passes even
  > when it is missing.
- Two peers joining **simultaneously** do not get overlapping virtual IPs. This is a different test from the sequential-join item above (store 3)
- Joining a room whose expiry time has passed yields `room_expired`. A non-existent room yields
  `room_not_found`. **They are different codes.** Do not wait for TTL deletion (store 4,
  `control_plane.md` 4.1 Common Envelope). Also check that the `now == expires_at_ms` boundary is on
  the expired side
- Slot reclamation (`control_plane.md` 4.6 host_report). The `PEER#` and `VIP#` of a peer the host
  reported as `departed` disappear, and the next participant receives that virtual IP
  - A call from a peer that is not the host yields `unauthorized`
  - A wrong token yields `unauthorized`
  - Reporting a `peer_id` that is already gone gives an empty `released` array and is not an error
- Server reclaim (`control_plane.md` 4.6 host_report, server reclaim). Run every row of the server
  reclaim case table
  - Build the times by injecting the server clock. Do not actually wait out the grace
  - Fill the pool with nine players that only did `join_room` and never registered candidates. A
    `host_report` after the grace puts the nine into `released`, and a later `join_room` is not
    `room_full`
  - `peer.released` in the log has `by=server`
  - Build the row that registers after the read and before the delete with a delay injection point
    in the store layer
  - Run the opposite order too. If the reclaim commits first after `register_candidate` passes the
    token check and before it writes, the result is `unauthorized`, and the deleted `PEER#` does not
    come back
- Lease renewal (`control_plane.md` 5.1 Room). If `host_report` stops, the room expires within
  `ROOM_LEASE_S` and a later `join_room` yields `room_expired`
  - **An already established tunnel is unaffected** (`spec.md` NFR-3). Lease expiry does not tear
    down a session
  - Sending `host_report` to an expired room yields `room_expired` and does not revive it
- Idempotency (`control_plane.md` 4.2 create_room, 4.3)
  - Calling `join_room` twice with the same `client_nonce` returns the same response the second time
    and **creates only one `VIP#` item**
  - A different `client_nonce` is a new join. It gets a new `peer_id` and a different virtual IP,
    because the first join still holds its slot
  - Only a join after every address in the pool is taken yields `room_full`
    (`control_plane.md` 4.3 join_room)
  - `create_room` with the same nonce is also the same room
- Ready is recorded **exactly once per pair** (`control_plane.md` 4.6 host_report, 5.2 Ready)
  - Even when the host `confirm`s the same peer twice, the server log has one `pair.ready` line
  - Re-registering candidates by either peer afterwards does not move the reference point of
    `punch_delay_ms` and `elapsed_since_ready_ms`
  - Run every row of the race case table (4.6). The order cannot be forced from outside, so build each
    order with a delay injection point right after the write in the store layer
  - Watch especially for **0 lines when a peer with no candidates is `confirm`ed**. An implementation
    that writes without a condition is caught on that row, and that is the last row of the table
  - Run the case of ten joining at once as well. That table assumes two parties, so it says nothing
    about how a room with nine pairs behaves under a race
    ([ADR 0008](decisions/0008-star-topology-followup-decisions.md))
- Until the host confirms, `get_peers` gives that pair `ready: false` and does not carry the peer's
  candidates. An implementation that grants ready from both registrations alone is caught here
  (`control_plane.md` 4.5 get_peers)
- Late join. Even when a new player enters a room where one pair is already `CONNECTED`, the
  `punch_delay_ms` reference point of the existing pair does not move, and only the new pair becomes
  ready on its own

**All rows of the case tables pass.** The `control_plane.md` sections below own **the rules** of each
table. The tables themselves are in the `control-server/tests/` files those sections point at.

- All rows of the HTTP parsing case table (`control_plane.md` 3.3 HTTP Subset) pass. In particular,
  duplicate `Content-Length`, `Transfer-Encoding`, a 4097-byte body, and `HTTP/1.0` are rejected.
  For each row, a mutant with that rule removed `FAIL`s on that row
- All rows of the `room_id` normalization case table (`control_plane.md` 2.1 room_id) pass. An implementation that "corrects" `0` to `O` is caught
- All rows of the candidate sanitation case table (`control_plane.md` 4.4) pass. If all candidates
  are rejected the result is `bad_request`, not `ok`. Read the code to confirm that `ipaddress`
  predicates are not used for the verdict
- All rows of the rate-limit case table (`control_plane.md` 6.4 Rate Limit) pass. The 11th
  failing request is `rate_limited` and **no store call is made** (count calls into the store
  layer). Successes and `bad_request` are not counted
- The server log contains no `room_id` and no `peer_token` (`control_plane.md` 7.5 Logs and Counters)
  - Walk the normal path and every error path once, then `grep` the whole log for both values.
    **Must be 0 hits**
  - This is a necessary condition, not a sufficient one. That no path emits them is confirmed by
    reading the code

**Deployment.**

- The deployed server runs all five operations against the real table. In particular, the
  `join_room` and `host_report` confirmation do not become `internal` from a permission error
  (`AccessDeniedException`). If `ConditionCheckItem` is missing from the IAM action list
  (`control_plane.md` 7.6 Configuration and Deployment), it is caught here
- While one room is created and players are added up to four and removed again, watch the table
  metrics in CloudWatch at 1-minute granularity. For `ConsumedReadCapacityUnits` and
  `ConsumedWriteCapacityUnits`, the 1-minute `Sum` divided by 60 is at most the table's provisioned capacity (`control_plane.md` 7.6 Configuration and Deployment), and the `Sum` of
  `ThrottledRequests` over the same period is 0. This is because the capacity calculation of 7.6 is
  an unmeasured worst case
  - The raw metric values are sums over the period, so they are not compared directly with the
    per-second capacity

**Clock and logs.**

- `elapsed_since_ready_ms` comes from a monotonic clock. **Run this on the same Linux as the
  deployment target** (`control_plane.md` 7.4 Clocks)
  - Restart the server process after ready and call `get_peers`; the value continues and the
    `elapsed_wall_fallback` counter is 0
  - Moving the server wall clock forward by 1 minute does not make the value jump by 1 minute
  - Do not run this item on a local Windows machine. There a correct implementation also fails

  > **Why.** With no `boot_id`, falling back to the wall clock on every process restart is the
  > behavior set by the calculation path of `control_plane.md` 7.4 Clocks, and a counter of 1 is the rule there.

**Lobby.** The verdict uses the `FAIL` line on standard output and the request log. Not the exit
code (`architecture.md` 3.5 Startup Inputs).

- Starting with no role sends no control request at all and waits in the lobby. Giving only
  `--room` is a startup failure with exit code 2
- A `join` with a non-existent room code prints one line starting with
  `FAIL CONTROL_PLANE_EXCHANGE_FAILED` on standard output, and the process stays. A following `join`
  with the correct room code joins
- After `leave` from a joined room, a `join` to the same room again receives a new `peer_id`
  - This item checks that `client_nonce` is drawn fresh for every join (`control_plane.md` 2.4
    client_nonce)
  - An implementation that reuses the value gets the old join's response back as is, so it is
    caught here
  - On joining again, a new STUN request goes out (`control_plane.md` 8.4). An implementation that
    reuses the result of the previous attempt is caught here
- `host` and `join` typed while in a room give one `WARN` line and send no request. `leave` typed in
  the lobby also gives one `WARN` line
- `leave` while a response is outstanding ([`concurrency.md`](concurrency.md) chapter 8 The
  `[control]` Thread)
  - With an injection point that delays the control server's response, leave `host` outstanding and
    `leave`
  - Even when the response arrives, no `ROOM` line appears, and after that neither a STUN request
    nor `register_candidate` goes out. An implementation that only hides the output and applies the
    response is caught here
  - `host` typed before the response arrives is a `WARN`, and `host` typed after it arrives is
    accepted
- `host_report` errors received by the host (`control_plane.md` 4.6 host_report, error table)
  - Run each of the four responses of the first row (`room_expired`, `room_not_found`,
    `unauthorized`, `bad_request`). Build `room_expired` by injecting the server clock, and the
    other three with the server's response injection point
  - For all four, the host emits one line starting with `FAIL CONTROL_PLANE_EXCHANGE_FAILED`, after
    that no more `host_report` goes out, and since there is no session it goes to the lobby
  - Build `rate_limited` by stopping the server's rate-limit refill clock and sending 10
    `join_room`s for a non-existent room from the same source. Since the refill is stopped, the
    next `host_report` is always `rate_limited`
  - Then no `FAIL` line appears and the next cycle's call goes out. Once the refill clock is
    released and the budget refills, the call succeeds
  - An implementation that stops on `rate_limited` and an implementation that keeps calling on a
    first-row response are each caught here

The default `lobby-check.ps1` run exercises some cases of each error class. `-Slow` runs all four errors above and all retry combinations below.
The unit tests in `tests/control/lobby_test.cpp` also cover every combination on the client side.

**Client-side contracts.**

- The client's `[loop]` does not stall while the control server is down
  - Give a connection-refused or non-responding address as `--server` and check that the test build's
    `timer.tick name=probe200` keeps appearing (`architecture.md` 9)
  - **The verdict is the same value as in Phase 1.** `elapsed_ms` does not exceed 400 even while a
    control request is outstanding
  - Watch console command responses too, but do not judge on them alone. At human typing speed even a
    stall of tens of seconds looks like "it responded"
  - An implementation with `connect` on `[loop]` is caught here (`concurrency.md` chapter 8)
- Control plane retry on the client (`control_plane.md` 8.3 Error Classification and Retry)
  - On `rate_limited`, `room_full`, or `unauthorized` the client reports
    `CONTROL_PLANE_EXCHANGE_FAILED` immediately without retry. `host_report` is the exception, and
    the host item of "Lobby" above covers it
  - `internal`, `unavailable`, and transport errors are attempted **3 times in total including the
    first attempt, with the same `client_nonce`**
  - Transport errors are built in two ways on loopback. A server that accepts the connection and does
    not answer (receive time limit), and a closed port (connection refused). A connect timeout cannot
    be built on Windows loopback. Even when the connection backlog is full, it ends in a refusal. A
    connect timeout itself needs an address with no route, so it is not run in this group
  - The judging axis differs per operation. For `create_room`, check that only one room is created
    (`ROOM` item count 1)
  - For `join_room`, check that the second response has the same `peer_id` and virtual IP as the
    first. **Also check that the `VIP#` item count is 1.** The pool holds nine addresses
    (`control_plane.md` 2.5), so an implementation that ignores the nonce claims a second address and
    ends with two items
  - The connection refusal and no-answer above, and `unavailable`, happen before the store is
    reached, so nonce sameness leaves no trace in the store. So it is checked with the `internal`
    retry. The first attempt is built with an injection point in the store layer that fails right
    after the commit and just before the response. The second attempt with the same nonce only
    returns the stored response again and has no write, so it does not hit that injection point. The
    second failure is built with an injection point that raises an error after the operation is
    processed and just before the response

  > **Why look at two axes.** The item count alone lets through the case where a mutant ends with
  > `room_full` in a full room and the count stays the same. Sameness of `peer_id` catches that case.

---

## Phase 4: UDP Hole Punching

- **Goal:** Establish a direct P2P UDP path without manual port forwarding. **This is the riskiest phase of the project.**
- **Priority:** P0
- **Requirements:** The [Requirement Traceability](#requirement-traceability) table is the source. Not repeated here

### Tasks

**To be decided before starting.** Two items. Implementation of those places does not begin before
they are decided

- **Before starting, measure the keepalive mapping lifetime**

  - Measure with [`tools/nat-lifetime`](../../tools/nat-lifetime/README.md). That README owns the
    procedure, wire format, and verdict table, and [ADR 0019](decisions/0019-measure-mapping-lifetime-with-a-separate-tool.md)
    owns why this method was chosen
  - The quantity measured is not "mapping lifetime" but "filter+mapping lifetime of that path"
  - The responder is not a control server feature. Neither the control plane nor the telemetry service
    opens UDP ([`control_plane.md`](control_plane.md) 1.1 What It Does and Does Not Do), so it is started
    on EC2 only when measuring
  - The rule that carries results into values is owned by [`protocol.md`](protocol.md) chapter 11 Timers. Both
    home networks used for the demo are measured. If a network breaks the rule, that chapter is changed

  > **Why.** A probe that EC2 sends to the client first is unsolicited inbound, so it is blocked as
  > measured in [`windows-prereq.md`](windows-prereq.md) 2, and "the mapping expired" cannot be
  > distinguished from "the filter was closed from the start", so the lifetime is misjudged as 0.

- **Before starting, re-measure with `tools/nat-probe`.** Confirm that the verdict "a direct
  connection is established" still holds. If conditions have changed, this is the point where there
  is still time to revert the design ([ADR 0001](decisions/0001-no-direct-connection-fallback.md))
  - **Measure at the same time how one host behaves while punching four pairs at once.** The 22
    measurements today assume two parties and say nothing about the host side of a star topology
    ([ADR 0006](decisions/0006-star-topology-no-relay.md))
    - The tools are `host` and `players` in `tools/nat-probe`. Its README owns the procedure and the
      limits of the emulation
    - Passing means three consecutive runs in which all four pairs on the host side are `success`. Only
      runs that pass the pre-punch check count
  - The risk of the host NAT is not judged before the room is created, and the person is not warned
    ([ADR 0024](decisions/0024-decisions-after-field-tests.md)). This answers the question ADR 0006 left open

**Implementation.** Implement the [`protocol.md`](protocol.md) 15 implementation conformance list. Within that list,
4.5 loss accounting and fuzz defense belong to Phase 5. This Phase is implementation, not design. What follows is
decided in this Phase on top of that list.

- **In this Phase the input to 8.5 Transmit-Side Validation is a synthetic inner packet.** Wintun
  reads become the input from Phase 6, and the checks themselves are the same
- **The own-subnet broadcast verdict of chapter 7 source hygiene goes in here.** The
  classification in Phase 2 left that row empty. Computing it needs the interface address and
  netmask, and the place that reads them is 10.1 local candidate gathering
  - **Until then a datagram whose source is our own subnet broadcast passes the classification
    step.** It is a path where a reply can be amplified, and the code that emits replies
    (`HELLO_ACK`, `PONG`) appears in Phase 4, so it is blocked in the same Phase as that code
  - A remote subnet's broadcast cannot be blocked because we do not know its netmask. That is where
    chapter 7 records a residual risk, and this item does not change it
- Candidate gathering and rendezvous polling (`protocol.md` 10.1, 10.2) **wire the control plane client
  built in Phase 3 into the session state machine.** The operation calls themselves are a Phase 3
  deliverable; here their results become the candidate set and the punch time
- `DATA` goes as far as a minimal implementation and round trip. The payload is the **complete inner IPv4 packet**
  defined in `protocol.md` 5.4 `DATA`. Without Wintun, build and insert a synthetic IPv4 packet.
  Virtual IPs are the values distributed by the control plane in Phase 3

- **Display names** ([`spec.md`](spec.md) FR-16). Fix the control server and the client that Phase 3
  built
  - Control server. The `name` check and the `NAME#` claim of `create_room` and `join_room`,
    `name_taken`, the `NAME#` deletion on both reclaim paths, and `name` in `peers` elements
    ([`control_plane.md`](control_plane.md) 2.7, section 4 Operations, 6.3 Items)
  - Write the case table of `control_plane.md` 2.7 in `control-server/tests/` first. Then fix 2.7 and
    the section 9 verification to point to that file
  - Client. The `--name` argument, the lobby command `name`, the format check of `name` in
    responses, and the `<counterpart>` field of the `FAIL` line
    ([`architecture.md`](architecture.md) 3.5 Startup Inputs, `control_plane.md` 3.5)
  - The names of `ROSTER` members go in together with `ROSTER` receive validation of `protocol.md` 5.7
  - Deploy the fixed control server. The `PEER#` of a room created before the deploy has no `name`,
    so requests for that room become `internal` (the type rule of `control_plane.md` 6.3). The
    deploy is treated as ending every room from before it. It is not rolled out during a
    demonstration or a measurement
- **Candidate hygiene bands and whitespace inside header names.** Fix the control server and client that
  Phase 3 built
  - Add reserved `240.0.0.0/4` and "this network" `0.0.0.0/8` to candidate hygiene. Both server and client
    ([`protocol.md`](protocol.md) 10.1, `control_plane.md` 4.4)
  - Reject header lines with a space or tab inside the name. Both the server's request parsing and the
    client's response parsing (`control_plane.md` 3.3, 3.5)
  - Fix the server case tables (`test_candidates.py`, `test_http.py`) and the client tests first
  - The server goes out with the display-name deploy above. It is not deployed separately
- Write the connection result (success or an FR-13 failure code) and RTT to the **local record file.** Not uploaded to the control plane (M-6). The path, line format, and definition of an attempt are in [`architecture.md`](architecture.md) chapter 9 Local Record File

> **The protocol is already fixed.** Implementation cannot start without a fixed wire protocol. That
> is why `protocol.md` was written as the final version before implementation began. Phase 4 does not
> design the protocol. It only implements `protocol.md`. If a value missing from the document is found
> during implementation, fix `protocol.md` first instead of deciding it in code.
> What is left for Phase 5 is loss and reordering accounting, fuzz defenses, and long-duration stability.

### Deliverable

```text
PC A <========== Direct UDP ==========> PC B
```

Established without router port forwarding in supported environments. The packets exchanged use the official tunnel header and are not replaced in Phase 5.

### Test Harness

Contracts of the tools the verification procedures use. These are equipment, not pass criteria.

- **Pin the console commands used by the verification procedures.** Among the commands that
  `[console]` ([`concurrency.md`](concurrency.md)) accepts, the verification procedures use the four
  below. `host` and `join`, which create and join a room, are lobby commands, and their contract is
  in `architecture.md` 3.5 Startup Inputs
  - `quit` signals the shutdown event and starts the normal shutdown procedure (`concurrency.md`
    chapter 3 One Loop Iteration). **It ends the process whether in the lobby or in a session**
  - `leave` leaves the room and goes to the lobby. The process stays (`concurrency.md` chapter 7
    Lobby)
  - `counters` dumps all counters to the log immediately (`architecture.md` 9). Verification items
    that read counters take their snapshot with this command
  - `send <n> [size] [to]` sends `n` synthetic inner IPv4 packets as `DATA`

  The contract of `send <n> [size] [to]`.

  - `n` is an integer from 1 to 1000 inclusive
  - `size` defaults to the 100 bytes below; if given, it is an integer from 20 to `MAX_INNER` (1436)
    inclusive and builds a packet of that size (the Phase 5 boundary table uses it)
  - Out of range or not an integer sends nothing and leaves one `WARN` line
  - If the chosen session is not `CONNECTED`, nothing is sent and one `WARN` line is left. The
    `tx_drop_not_connected` check of 8.5 blocks it anyway, but filtering at the command stage keeps
    the test's subject clear
  - `to` is the destination virtual IP (dotted decimal). It goes into the inner packet's destination
    field as is, and the 8.5 routing table picks the session with it (`protocol.md` 8.5 Transmit-Side
    Validation)
  - `to` may be omitted only when there is exactly one `CONNECTED` session. Then it is that session's
    peer virtual IP. If there are two or more and it is omitted, nothing is sent and one `WARN` line is
    left. This makes the command show where the host sends among several peers
  - Transmission is not crammed into one round; it is split the same way as the `MAX_DRAIN` budget
  - If `sendto` fails midway, stop there and record the count sent
  - **Pin the bytes that go out.** The table below is that layout

**Absolute offsets** of the 100-byte inner packet. Written as half-open ranges

| Offset | Size | Value |
|--------|:----:|-----|
| `0` | 1 | `0x45` (version 4, IHL 5) |
| `1` | 1 | `0x00` (DSCP/ECN) |
| `2..4` | 2 | `total_length` = 100 (BE) |
| `4..6` | 2 | id = 0 |
| `6..8` | 2 | flags + fragment offset = 0 |
| `8` | 1 | TTL = 64 |
| `9` | 1 | protocol = 17 (UDP) |
| `10..12` | 2 | IPv4 header checksum. Computed and filled in. `protocol.md` 8.4 check 13 inspects it |
| `12..16` | 4 | source = own virtual IP |
| `16..20` | 4 | destination = peer's virtual IP |
| `20..22` | 2 | UDP source port = 25565 |
| `22..24` | 2 | UDP destination port = 25565 |
| `24..26` | 2 | UDP `length` = 80 (header 8 + payload 72) |
| `26..28` | 2 | UDP checksum = 0 (allowed in IPv4. 8.4 DATA Inner Validation does not inspect it) |
| `28..32` | 4 | packet number counting from 0 (BE) |
| `32..40` | 8 | send time. Milliseconds of the RTT clock ([`concurrency.md`](concurrency.md) chapter 4) (BE). Used by the RTT baseline |
| `40` | 1 | **Direction marker.** `0xA5` is a request, `0x5A` is an echo reply |
| `41..100` | 59 | `0xA5` repeated |

> **Why.** The byte values must be fixed so that the M-5 match comparison below and the RTT
> baseline echo use the same input.

Nothing other than the checksum and the send time may be derived. **Therefore, for a single
transmission, the sender-side bytes and the receiver-side bytes are exactly the same.** That is the
M-5 comparison below.

Do not compare across different runs. The 8 send-time bytes and the checksum that depends on them
differ per run, so making a cross-run byte comparison the pass condition fails a correct
implementation.

The round-trip test and the failure-code test below are started and ended with these two commands.

> **Why.** Without the vocabulary, who initiates the round trip differs from test to test.

**Items judged on one machine with several processes and the control server are run by
[`scripts/session-check.ps1`](../../scripts/session-check.ps1).** The peer that causes failures is the fake peer of the
control server harness. **The manual procedure for items judged only by packet capture is owned by
[`tools/phase4-capture`](../../tools/phase4-capture/README.md).** Which item is judged where is in the mapping table of that
README. `session-check.ps1 -Slow` also includes the 20-sample RTT baseline comparison.

### Verification

**Items that look at counters read them by the scopes of [`architecture.md`](architecture.md) section 9.** A drop after
the session is known is read from the session table line carrying that peer's `peer_id`, and a drop before that from the
process table line. Do not pick by name alone.

**Direct path establishment.**

- Two PCs on different home networks communicate bidirectionally with no port forwarding rules
- **Two PCs on the same LAN also reach `CONNECTED`.** The "Supported Network Conditions" of
  [`spec.md`](spec.md) set two required topologies and this is one of them
  - Confirm from the log that the learned `peer_endpoint` is the peer's local candidate
    ([`protocol.md`](protocol.md) 10.1 Candidate Collection and Hygiene, 10.4 Endpoint Learning)
  - If it converges on the public candidate behind the same NAT, that relies on hairpinning, so record
    that case as an observation

  > **Why.** The same-LAN test of Phase 1 is raw send and receive before the tunnel, so it cannot stand
  > in for this item, and the "same-LAN baseline" of Phase 9 is P3, so the minimum success verdict
  > cannot rest there.
- Packet capture confirms traffic does not pass through AWS
- At step 5 of the startup procedure ([`control_plane.md`](control_plane.md) 8.4 From Launch to Punch), query two different STUN servers **from the same socket** and observe the same public
  IP:Port
  - This is the verdict for `spec.md` M-2 and "Supported Network Conditions". Phase 2 does not require
    identical results, so this verdict is made here for the first time
  - If observations diverge, it is destination-dependent mapping and an unsupported condition; record
    it as unsupported with the observed values rather than as a failure
- In the same capture, confirm that **the source port of the STUN query and the source port of
  tunnel transmission are the same** (NFR-9). Phase 2 checked this only via log, and a log is
  self-reported, so an implementation that actually opened a new socket passes it

**Wire format.**

- Deserializing a serialized header yields the original (round-trip test)
- The byte layout of captured packets matches the offsets and byte order of `protocol.md` 4.1 (Wire
  Layout) exactly. The first 4 bytes are `53 41 4E 47`

**State machine.**

- In `PUNCHING`, a `HELLO_ACK` arriving first is accepted normally (`protocol.md` 9.4)
- In `CONNECTED`, when the peer retransmits `HELLO`, `HELLO_ACK` is sent again
- Delayed packet handling after renegotiation. **Do not run this as a restart test across NAT**
  - Run it where arrival of the new `HELLO` is guaranteed: two processes on the same machine or direct
    injection into the receive path
  - In that setup, a delayed packet from the previous epoch that arrives after the new `HELLO`
    triggered `protocol.md` 9.5 Renegotiation is discarded as `drop_retired_epoch`
  - A delayed packet that arrives before renegotiation matches the pinned epoch, so accepting it is
    the rule. Expecting a drop in that interval fails an implementation built to the rule

  > **Why.** The restarted peer's new `HELLO` may be blocked as measured in `protocol.md` 10.4
  > Endpoint Learning and the protocol does not guarantee that recovery, so on the wire the renegotiation never
  > happens and a correct implementation fails. It is discarded because step 1 of renegotiation puts
  > the previous epoch in the retired list, and 8.1 common check 9 (retired list) runs before the
  > epoch comparison of 8.2 Epoch and Source Checks and 9.3 Epoch Rules.

**Receive hygiene and caps.**

- Continuously sending to a non-responding candidate does not kill the receive loop via `WSAECONNRESET`
- Local candidate decision, registered list, and the own-subnet row of received candidate hygiene
  (`protocol.md` 10.1 Candidate Collection and Hygiene). Run every row of that section's three case tables
  - The decision function must be able to take the interface enumeration and route lookup by injection
    instead of from the OS. Failures of both lookups are injected too
  - Five mutants each `FAIL`. Removing 53 from the `IfType` exclusion list, reducing the active check to
    `OperStatus` alone, removing the own-Wintun identifier rule, moving the cap cut before sorting, and
    removing the own-subnet row of received candidate hygiene
  - That section's own-subnet set is the input to the directed broadcast row of source hygiene (a) below
    and to the own-subnet row of received candidate hygiene. Both decisions are run with this set injected
- Check source hygiene (`protocol.md` 7) at two layers
  - (a) Run that section's case table as-is against the **verdict function.** Multicast, limited
    broadcast, the directed broadcast of one's own subnet, unspecified, and port 0 are rejected, and
    loopback and ordinary unicast pass
  - (b) Feed a rejected source into the **receive pipeline**; it reaches neither STUN classification
    nor tunnel classification, ends at `drop_bad_source`, and not a single response goes out
  - (b) is run by injecting the datagram directly into the receive path instead of sending it on the
    wire. An ordinary Windows UDP socket cannot produce a datagram with a forged source
  - **That requires a test entry point in the receive path.** Expose in the test build one function
    that takes `(buffer, length, source endpoint)` and runs from classification onward. That function
    must take the same code as the path after `recvfrom`
  - Confirm that a mutant with one rule line removed and a mutant changed to reject loopback each
    `FAIL`

  > **Why.** Testing only (a) lets an implementation that builds the function correctly but calls it
  > after classification pass. If the entry point is written separately for tests, the test does not
  > verify the real path.
- Terminal-state reception (9.4.1). After exchanging `CLOSE` and reaching `CLOSED`, a `KEEPALIVE`
  from the same peer only increments `drop_terminal_state` and no response goes out. Confirm silence
  with a capture
- Keeping terminal-state sessions (`protocol.md` 5.6 `CLOSE`). Run with an injected clock
  - Before 2 minutes pass it is `drop_terminal_state`; after, `drop_unknown_peer`
  - When `MAX_PEERS - 1` terminal-state sessions exist and one more ends, the one kept longest is deleted
  - Leaving the room deletes them even before 2 minutes. Kept sessions are not hit by routing table lookup
- `IDLE` has no session (`protocol.md` 9.1 States). After the peer's `peer_id` first appears with
  `ready: false`, injecting that peer's `HELLO` before candidates arrive gives `drop_unknown_peer` and no
  response goes out
- Retired list cap (`protocol.md` 4.3 `session_epoch`). **Test it as a unit**
  - Register 17 entries directly in the retired list data structure and check that the list stays at no
    more than 16 and the oldest is evicted
  - Check the pipeline separately. In a session with the peer epoch pinned, injecting a non-`HELLO`
    packet carrying the evicted epoch is caught as `drop_stale_epoch` (second line of defense)
  - Injecting it while the epoch is unpinned gives `drop_no_epoch`, which means something else was
    observed
  - An implementation that grows without bound and one that rejects new entries are each caught

  - Also check that there is one list per process. Epochs registered from two sessions go into one list and share the cap

  > **Why test it as a unit.** Producing 17 through the defined paths means combining renegotiations across several
  > host sessions, which makes the test heavy (renegotiation is capped at 8 per attempt, 9.5). Phase 4 has no means to
  > initiate a retry on our side.
- `session_epoch` randomness source (4.3). Make the source injectable and check (a) that a 0 result
  is redrawn and (b) that the draw path is the OS CSPRNG. Value distribution cannot expose a
  `rand()` implementation, so **checking the call path in code is part of the verdict**
- Timers after renegotiation (`protocol.md` 9.5 Renegotiation step 10). Inject a `HELLO` with a
  different epoch into a `CONNECTED` session to trigger renegotiation, then check three things
  - `HELLO` retransmission goes out again at 200ms intervals (capture)
  - `KEEPALIVE` and `PING` do not go out during that interval
  - **The idle timeout is halted.** Trigger the renegotiation when little idle time is left. If the
    peer's transmission is cut just before renegotiation to raise idle to 45 seconds and then the
    injection is made, an implementation that does not halt the timer ends with `TUNNEL_DROPPED`
    before the punch deadline (10 seconds) and is caught. A correct implementation makes no disconnect
    verdict in that interval
- Renegotiation caps (`protocol.md` 9.5)
  - Sending `HELLO`s with different epochs back to back within 1 second from the same-machine injector
    renegotiates only the first; the rest increment `drop_reneg_rate`
  - Exceeding `MAX_RENEGOTIATIONS` with intervals over 1 second makes the rest increment
    `drop_reneg_limit`
  - **Also check that the normal path is not caught here.** A `HELLO` retransmission after one
    renegotiation carries the same epoch and must be handled as an ordinary `HELLO`
- Provisional path cap (`protocol.md` 10.4)
  - Sending packets that pass validation and advance `sequence` from five different source ports
    outside the candidate set makes only the first four provisional paths, and the fifth increments
    `drop_probe_full`
  - **The fifth packet itself is processed normally.** The idle timer is refreshed and, if it was
    `DATA`, it is injected. An implementation that drops that packet is caught by this item
  - The verification `HELLO` goes out exactly once per path (confirm by capture). The oldest path is
    not evicted
- Common budget for unverified destinations (`protocol.md` 9.4 Transition Table). **Get the token count
  right first**
  - One `HELLO` from a new source outside the candidate set spends two tokens. One `HELLO_ACK`, and one
    verification `HELLO` that 10.4 (c) sends while promoting that source to a provisional path
  - From the second shot of the same source on, the provisional path already exists and only one token
    is spent. That slot fills 5 seconds regardless of the outcome

  Check five things.

  - (a) Sending `HELLO` at 20 per second for 10 seconds from a source outside the candidate set, the
    number of outgoing transmissions does not exceed an initial 10 + a 5 per second refill, and the
    excess increments `drop_unverified_tx`
  - (b) The same test from a source inside the candidate set has no limit and everything is answered
  - (c) **Normal retransmission is not blocked.** Sending at 200ms intervals for 30 seconds from an
    outside source, not one response is missing. The injector answers the verification `HELLO` with
    `HELLO_ACK`
  - (d) **Check that there is one budget.** Sending mixed `HELLO` and `PING` from an outside source,
    `HELLO_ACK`, `PONG`, and verification `HELLO` together stay within the limit above. An
    implementation that counts per path is caught here
  - (e) **Count the boundary.** From a source that already has a provisional path (registered within 5
    seconds), sending in a row goes out through the 10th and the 11th is blocked. Starting straight
    from a new source, the first shot spends two, so it goes out through the 9th and the 10th is
    blocked. Write down which of the two conditions is run and expect the matching number. Also confirm
    that one passes 200ms later. A fixed-window implementation is caught by (c)

  > **Why.** Leaving the token count out fails an implementation built to the rule on (e). If the
  > injector in (c) does not answer, the provisional path expires every 5 seconds and is registered
  > again, so one more token goes out every 5 seconds, and the longer the test runs the more surely
  > even a correct implementation hits the budget. If it answers, that path becomes verified and is no
  > longer an unverified destination.

**Shutdown and timers.**

- `CLOSE` send condition (`protocol.md` 5.6 `CLOSE`, 9.6 Failure Transitions)
  - Closing a session that has learned `peer_endpoint` sends `CLOSE` once to that address; closing
    before learning sends **none at all** (confirm by capture). An implementation that sprays all
    candidates is caught by this item
  - Check the reason value in the capture too. Closing a `CONNECTED` session with `quit` gives `0x00`,
    `quit` during establishment gives `0x01`, and failing at the punch deadline gives `0x03`. An
    implementation that sends one value for all three is caught here
- No transition to `CONNECTED` when only one side has received `HELLO` (a one-directional opening is not misjudged as success)
- The host stays in the room even after the last player's session ends ([`concurrency.md`](concurrency.md) chapter 7 Lobby)
  - The host's `host_report` keeps going out even after the player does `leave`
  - When that player does `join` again with the same room code, it connects
  - An implementation that goes to the lobby because the session list is empty is caught here
- Connected sessions are kept even when the room ends on the server (`control_plane.md` 4.6
  host_report, error table)
  - In a room with two players `CONNECTED`, expire the lease by injecting the server clock. The host
    emits one `FAIL` line, but the `KEEPALIVE` and `DATA` round trips of both sessions continue
  - When one player does `leave`, only that session ends and no `host_report` goes out. An
    implementation in which the immediate report rule is still alive is caught here. The host still
    stays in the room
  - Meanwhile a new player's `join` is a `FAIL` with `room_expired`
  - When the remaining player also does `leave`, the host goes to the lobby
  - Separately, once more, if the host does `leave` while two sessions remain, it closes the sessions
    and goes straight to the lobby
- When a session ends, the host's `host_report` goes out without waiting for the next cycle
  (`control_plane.md` 4.6 host_report)
  - In a full room, when one player does `leave` and, after that `host_report` response arrives, a
    new player does `join`, the result is not `room_full`
  - The verdict is that the time difference between that session's `session.state to=CLOSED` in the
    host log and `peer.released by=host` in the server log is within 20 seconds. The bound is the
    time to wait for the response of one outstanding request and then send one new request (9
    seconds per request)
  - This bound assumes that requests finish as in the `control_plane.md` 8.2 timeout table. As that
    table states, the send and receive limits are per operation and can be longer, so this item is
    run without any injection that slows the control server
  - Do not measure from the `leave` time. `CLOSE` is sent only once (`protocol.md` 5.6), so if it is
    lost the host does not know until the idle timeout, and that is not the gap this rule shrinks
  - Type `leave` right after the response of a periodic call arrives. Then the next cycle is 30
    seconds away, so an implementation that waits for the cycle does not pass by chance
- A `departed` the host could not report is carried again in the next call
  - Make one `host_report` fail with an injection point that loses the response, and let another
    session end in the meantime. The `departed` of the next successful call has both peers
- Keepalive period: in the capture, `KEEPALIVE` goes out once immediately on entering `CONNECTED`
  and then every 15 seconds. **What is measured here is our send period, not the NAT mapping
  lifetime.** Mapping lifetime measurement is the before-start item in the Tasks section above

**`DATA` round trip.**

- Round-trip a synthetic inner IPv4 packet as `DATA` in both directions and the bytes match (M-5).
  **Pin the comparison point**
  - Compare the payload byte string the sender held just before encapsulation with the payload byte
    string the payload hook received after passing 8.4 validation. The values compared are the length
    and the `sha256` of the whole byte string. When both match, the byte strings are taken as equal
  - That hook is where a `DATA` that passed 8.4 goes in a build without an adapter, and its
    contract is in `concurrency.md` chapter 3 One Loop Iteration. The echo
    responder attaches at the same place
  - Do not compare log strings or a reconstructed header
  - The byte strings are taken out through the test-build log. The sender emits `data.tx` just before
    encapsulation and the receiver's hook emits `data.rx`, both carrying `len` and `sha256`
    (`architecture.md` chapter 9 Log Output). A script matches the two processes' lines in order. The
    hash is computed from the actual byte string at that point
  - In the product build, also confirm that such a `DATA` is dropped as `drop_no_sink`. Test-only code,
    that is the sender's `data.tx` and the hook attachments `data.rx` and echo responder, is compiled only
    under the test-build CMake option. The
    hook slot itself stays in core and the product build leaves it empty (`concurrency.md` chapter 3 One
    Loop Iteration)

  > **Why.** Comparing log strings or a reconstructed header passes even when the header is rewritten
  > or padding is added. `sha256` is computed over the whole byte string at the comparison point, so if
  > that happens the value differs.
- `DATA` with a wrong inner source/destination virtual IP is discarded as `drop_inner_src` / `drop_inner_dst`

**Display names.**

- Name format check ([`control_plane.md`](control_plane.md) 2.7 name). The case table has all of the
  following
  - Pass: 1 character, 16 characters, digits only, underscores only, mixed case
  - Reject: empty string, 17 characters, a space in the middle, a leading or trailing space, a
    hyphen, Hangul, full-width digits, a trailing newline, control characters, a value that is not a
    string
  - The mutation that deletes the character set check and the mutations that replace it with
    `str.isalnum()` or the regex `\w` each `FAIL`
- Uniqueness within the room (`control_plane.md` 4.3, 6.3)
  - Joining a room that has `Alice` as `alice` is `name_taken`. In a different room it succeeds
  - Sending two joins with the same name at the same time, only one succeeds. This needs the store
  - `name_taken` does not move to the next address in the pool. That request makes one transaction
    attempt. An implementation that looks at `VIP#` first is caught by the attempt count
- A name is released together with its slot (`control_plane.md` 4.6)
  - A new join succeeds with the name of a peer the host reported in `departed`
  - The same goes for the name of a peer reclaimed by the server
  - Before reclaim, the same name is `name_taken`
- `peers` elements have `name`, and the field set matches `control_plane.md` 4.5 get_peers
- The `<counterpart>` field of the `FAIL` line ([`architecture.md`](architecture.md) 3.5 Startup
  Inputs)
  - Attach two players to a host and make only one pair fail. The `<counterpart>` of the host's
    `FAIL` line is that player's name, and the other pair stays `CONNECTED`. To make only one pair
    fail, use the injection of the forced failure-code tests below
  - For a player's pair failure, `<counterpart>` is the host's name
  - For `STUN_DISCOVERY_FAILED` and `CONTROL_PLANE_EXCHANGE_FAILED`, `<counterpart>` is `-`
- Names in `ROSTER` ([`protocol.md`](protocol.md) 5.7 ROSTER). Run them by receive-path injection
  - A name length of 0 or 17, a last member that runs past the end of the payload, and bytes left
    over after reading `count` members are `drop_type_length`
  - Lengths 1 and 16 are accepted
  - A name containing a space or a control byte is `drop_roster_name`
- After the name is changed with the lobby command `name`, the next `join` request carries the new
  name. A malformed `name` leaves one `WARN` line and does not change the name

**Records and failure codes.**

- The line count of the local record file matches whether `CONNECTED` was reached (M-6,
  `architecture.md` chapter 9 Local Record File. "That section" below means this section)
  - **An attempt that did not reach `CONNECTED` has one establishment line; an attempt that reached
    `CONNECTED` has two lines, establishment and termination.** On failure the FR-13 code is written
  - RTT is normally empty when there is no sample. The establishment line is usually empty because
    `PING` has not run yet, and the termination line carries the last sample. An empty value is not
    judged as failure
  - The line count is counted separately for each row of that section's "What Counts as One
    Attempt" table. If two players join a host, both pairs are made to start punching, only one
    is connected, and then everything ends, the host file has two attempts and three lines. If one
    player leaves before ready, that pair is not a host-side attempt. A host that created a room and saw nobody come has no lines
  - A `leave` during establishment makes one establishment line with `result=ABORTED`. An
    implementation that writes no line and one that writes a failure code are caught here
  - A `CLOSE` from the other side is injected through the receive path during establishment. If
    `reason` is `0x01` it is `ABORTED`; if `0x03`, `PEER_FAILED`. An implementation that writes both
    as the same value is caught here
  - Every line has nine fields in the order of that section's table, and an empty value is `-`
  - Units are checked by injecting values into the function that builds the line. An RTT of 23410
    microseconds is `rtt_us=23410`, and a setup time of 2410 milliseconds is `setup_ms=2410`. An
    implementation that writes milliseconds into the microseconds field is caught here
  - The verdict uses only runs that fall under that section's "runs that can be judged"
  - Two processes on the same machine create different files. The PID in each file name is that
    process's own
  - Create a new executable folder without a `records` folder, make it impossible to create
    subfolders and files in that folder, then start. That is a startup failure
  - Injecting a write failure raises `record_write_failed`, no lines for later attempts appear in
    the file, and the tunnel continues
- On hole punching failure, `HOLE_PUNCH_TIMEOUT` is recorded and the `FAIL` line appears. **The
  process does not end.** The player goes to the lobby and the host stays in the room
  (`concurrency.md` chapter 7 Lobby)
  - Also confirm by capture that `HELLO` retransmission stops at that transition. In an implementation
    that does not stop, a finished session keeps firing at every candidate (`protocol.md` 9.6)
- The RTT baseline comparison uses **a round trip on the same socket and the same endpoint pair,** not
  ICMP
  - Do not create a new wire type for the baseline. Carry the send time in the synthetic inner IPv4/UDP
    packet used by the M-5 item above as `DATA`
  - The echo responder swaps the inner source and destination, changes the direction marker at offset
    40 to `0x5A`, recomputes the IPv4 header checksum, and sends it back
  - Do not respond to a packet that is `0x5A`
  - The echo responder goes into the test build only. Not in the product build. Gate it with a CMake
    option, and a build with it enabled leaves one `WARN` line at startup so the log alone tells them
    apart
  - Pass condition. The median of 20 `PING`/`PONG` samples is within an absolute difference of 10ms or
    a relative difference of 30% of the median of 20 `DATA` echoes (allowing for user-space processing
    overhead)
  - An ICMP comparison may be recorded for reference only

  > **Why.** ICMP toward a peer behind NAT is often blocked or answered by the peer's router, so it
  > does not measure the same path. Without the `0x5A` rule, when both sides enable the option the
  > reply is echoed again and packets bounce between the two peers forever. If the checksum is left as
  > is, the returned packet is caught by `protocol.md` 8.4 check 13 as `drop_inner_checksum` and this
  > test cannot run. A feature that sends received `DATA` back is a reflection path by itself and must
  > not remain in the demo build. Since `protocol.md` 5 has no echo type and the chapter 7
  > classification discards datagrams outside the protocol, assuming a separate echo packet means an
  > implementation built to the rule cannot run this test.
- Forced failure-code tests: control plane down -> `CONTROL_PLANE_EXCHANGE_FAILED`, inject a
  non-responding endpoint -> `HOLE_PUNCH_TIMEOUT`, block the `HELLO_ACK` response ->
  `PEER_HANDSHAKE_FAILED`. Each records the exact code and state transition

### Risk

NAT environments exist where this Phase fails. Failures are not hidden; they are recorded with NAT
environment information. Supported and unsupported network conditions are defined explicitly. Relay
fallback is not implemented at this point and remains a stretch goal.

---
## Phase 5: Tunnel Protocol Completion

- **Goal:** Add robustness to the tunnel whose round trip was confirmed in Phase 4. Loss and reordering accounting, defenses against corrupted packets and fuzzing, and long-duration stability.
- **Priority:** P1
- **Requirements:** The [Requirement Traceability](#requirement-traceability) table is the source. Not repeated here
- **Prerequisite:** The [`protocol.md`](protocol.md) 15 implementation conformance list is in the code. 4.5 loss accounting and fuzz defense belong to this Phase and are left out of the check. Items still missing after comparing against the code are held by [`plan.md`](../kor/plan.md).

### Tasks

- Implement **4.5 loss accounting and fuzz defense** from the `protocol.md` 15 implementation conformance list
  - The acceptance window itself belongs to Phase 4
  - Loss values are emitted as `session.loss` in [`architecture.md`](architecture.md) chapter 9 Log Output
- A test build with ASan enabled (MSVC `/fsanitize=address`). The fuzz tests below run in this build. `scripts/test.ps1 -Asan`
  runs the unit tests with that build
- Long-duration connection stability
- A way to run Phase 4 captures C6-C9. Add modes that create those four scenes to the fake peer of the
  control server harness. The scenes and verdicts are owned by the deferred sections of
  [`tools/phase4-capture`](../../tools/phase4-capture/README.md)

**What Phase 4 already implemented is not built again here.** For the three below, the **tests**
belong to this Phase and the implementation is in Phase 4. If where things live is unclear, the
verification criteria split across two Phases.

| Item | Implementation | What this Phase does |
|------|------|----------------------|
| 8.1 common checks 1-9 and per-reason drop counters | Phase 4. The check 8 tag check is Stretch 5 | Inject a bad magic, unsupported version, length mismatch, and truncated packets and check that the counter for the right reason increments |
| 8.4 / 8.5 size limits and `payload_length` validation | Phase 4 | Test the 20-byte and `MAX_INNER` boundaries, and just outside each boundary |
| 9.4 full session state machine | Phase 4 | Check that state stays as specified through long-duration intervals and failure transitions |

### Deliverable

An application-level tunnel exists between two peers that carries inner IPv4 packets reliably under
loss, reordering, and corruption. In Phase 7 the IP packets actually captured by Wintun go into this
`DATA` payload slot.

### Verification

- Run the whole boundary-size case table. **Write ranges as values, not words.** Without values, just outside the boundary is not tested

| Payload size | Expected |
|--------------:|------|
| 19 | `drop_type_length` on receive. The `DATA` minimum is 20 |
| 20 | **One-way arrival and comparison.** Not a round trip. See the note below |
| 576 | Round trip succeeds. Midpoint |
| 1436 | Round trip succeeds. `MAX_INNER` boundary |
| 1437 | `tx_drop_oversize` on send. **The receive side is not tested with this table.** The datagram is 20+1437+16 = 1473 bytes, so the `n > MAX_DATAGRAM` length comparison discards it as `drop_oversize_datagram` and it never reaches the validation pipeline ([`concurrency.md`](concurrency.md) chapter 3. The `WSAEMSGSIZE` path starts at 1474 bytes) |

  The match verdict for round-trip success cases uses the same comparison point as Phase 4 (the
  payload hook).

  **How the size is given, and the note on 20 bytes.** The Phase 4 console command is used as
  `send <n> [size] [to]`. Omitting `size` gives the 100-byte layout pinned in Phase 4; giving it builds an
  inner IPv4/UDP packet of that size.

  - 20 bytes is an IPv4 header only, so neither the UDP header nor the direction marker (offset 40)
    fits. The echo responder cannot read the direction marker, so not sending it back is the rule, and
    therefore this size is sent one way and the bytes are compared at the receiver's hook
  - 576 and 1436 keep the 100-byte layout and only grow the fill bytes after offset 41
  - `total_length`, UDP `length`, and the IPv4 checksum are recomputed for the size
- Packets with a bad magic, unsupported version, or `payload_length` mismatch are all discarded and the counter for that reason increments
- Fuzz test. **Split it into two stages**
  - **Stage 1 (classification and 8.1).** Injecting 100,000 random packets of 1-2000 bytes generated
    from a fixed seed into the socket causes no crash and no memory error
  - **Stage 2 (after 8.2 Epoch and Source Checks).** Attach a valid header through magic, version, the
    peer `peer_id`, and the pinned epoch, fill the rest at random, and feed 100,000 such packets into
    the Phase 4 receive injection entry point. Put `type` and `payload_length` in the mutation set too
    so length mismatches and boundaries are exercised
    - Most are sealed with the peer's pair key so they pass the 8.1 check 8 tag check. Some leave the tag bytes random so they are
      caught at check 8 as `drop_bad_tag` (`protocol.md` 4.6)
    - Whether it got there is read from the counters. If only `drop_magic` increments and no counter
      after it moves at all, that test did not walk the pipeline
  - Both stages log the seed, count, and length range so they are reproducible
  - Both stages run as unit tests of the ASan test build. Passing means no crash and no ASan report

  > **Why.** Running only stage 1 barely exercises the validation pipeline. Three quarters of random
  > first bytes end at the chapter 7 classification of [`protocol.md`](protocol.md), and what is left
  > is caught almost entirely by the 4-byte magic, so no input reaches past 8.2 Epoch and Source Checks
  > (the nonce table, the duplicate suppression bitmap, 8.4 inner validation, `CLOSE` reason,
  > renegotiation).

  > **Why ASan.** The standard library assertions of a Debug build only see access through containers
  > and iterators. Reading or writing past a buffer through a raw pointer or `memcpy` can pass without a crash.
- Control plane outage test: after reaching `CONNECTED`, taking the control server down keeps `DATA` transfer and session state for 10 minutes (NFR-3)
  - Run it with two processes on the same machine and the control server harness. The harness takes the control server down
  - This test and the 1-hour test below do not fit in the ctest per-case limit, so they run as a separate
    script outside `scripts/test.ps1` (`scripts/soak-check.ps1`)
- Deliberately dropping packets yields a loss rate computed from `sequence` gaps. Read it from the
  `expected`, `accepted`, and `lost` of `session.loss`
- Injecting packets out of order is not counted as loss (the 64-slot acceptance window of
  `protocol.md` 4.5 Duplicate Suppression and Loss Accounting accepts reordered packets and they count
  toward `accepted`)
  - A number older than the first accepted packet that arrives inside the window after `CONNECTED` is not
    counted in `accepted`. `lost` does not wrap negative. A mutation that starts `position` at 0 is caught here
- For a session with a renegotiation in between, `session.loss` is the sum of both accounting segments
  (`protocol.md` 4.5). Run it through the receive injection entry point
- `sequence` reaching the end of 32 bits is not treated as a wrap. **Run it through the receive injection entry point**
  - A small number after `0xFFFFFFFF` was received is old. When `highest` is `0x80000001`, `0` does not push the window forward
    (`protocol.md` 4.4, 4.5)

  > **Why.** Counting from 0 as the rule says would need 2^32 packets to reach the boundary, so it
  > cannot be run on the wire.
- Idle timeout test: cutting the peer's transmission entirely records `TUNNEL_DROPPED` with the correct state transition (completes the FR-13 failure code set)
  - After that the player goes to the lobby and does not join again on its own. The host stays in the room
    (`protocol.md` 9.6 Failure Transitions)
- Session state stays `CONNECTED` during a long (1 hour or more) connection
  - The verdict is made with two processes on the same machine
  - It is also run once between two different homes and recorded as an observation. The same machine
    has no NAT, so it cannot see keepalive interacting with the mapping lifetime. The procedure is test 5 of
    [`field-test`](../../field-test/README.md)

---

## Phase 6: Windows Virtual Network Adapter

- **Goal:** Capture and inject IP packets through a virtual interface.
- **Priority:** P2
- **Requirements:** The [Requirement Traceability](#requirement-traceability) table is the source. Not repeated here

### Tasks

- The build downloads the Wintun distribution from the URL in
  [`cmake/Wintun.cmake`](../../cmake/Wintun.cmake) and compares it against the expected values in the
  same file. The pass criteria belong to [`windows-prereq.md`](windows-prereq.md) 4 Distribution
  packaging
- Wintun dependency **approved.** Documentation of what it provides is kept as is
- The sources that call Wintun and IP Helper live in `client/src/platform/win32/`
  ([ADR 0010](decisions/0010-platform-porting-seams.md) seam 3). `tools/platformgate/` judges it
  - **Put every OS header we start using into that tool's `OS_HEADERS` list first.** A header that is
    not on the list is not judged and passes. If a `.h` or `.c` source is brought in, fix
    `SOURCE_SUFFIXES` too. The current content of both lists is owned by
    [`../../tools/platformgate/README.md`](../../tools/platformgate/README.md)
  - When an adapter source appears, fix the target structure of [`architecture.md`](architecture.md)
    chapter 10 as well. That document is the source of the current layout
- Create and open the virtual adapter
- Assign the virtual IP address
- Read packets from the adapter
- Inject packets into the adapter. Failure handling and counters belong to [`concurrency.md`](concurrency.md) chapter 3 One Loop Iteration
- Set up the required Windows routes and clean them up on exit
- Verify traffic with basic IP tools, without a game

### Deliverable

```text
Windows IP stack
      |  packets destined for 10.100.0.0/24
      v
Wintun Adapter  --- read ---> client (counter increments)
Wintun Adapter  <-- inject -- client (hand-built reply)
```

On a single host, packets can be read from the virtual adapter and injected back. Communication between two virtual IPs requires tunnel integration and is a Phase 7 deliverable.

### Verification

- If the Wintun distribution the build downloaded fails any of the three criteria in `windows-prereq.md` 4,
  the build fails. Change the zip hash, the DLL hash and the `Subject` in `cmake/Wintun.cmake` one at a
  time and check that each fails
- `ipconfig` shows the virtual adapter and the assigned virtual IP
- `route print` shows the `10.100.0.0/24` route pointing at the adapter
- On the same machine, `ping` to an **unassigned** virtual IP (for example `10.100.0.11`) increments
  the adapter read counter `adapter_rx`. Hand-building an ICMP reply to that packet and injecting it
  makes `ping` receive a reply (verifies the read/inject path in both directions)
  - The ICMP reply generator goes into the test build only. It sends back what it received, so it is
    of the same kind as the Phase 4 echo responder and sits under the same CMake option
- `ping` to one's own virtual IP is short-circuited by the Windows local stack and does not pass through the adapter, so it is not used for verification
- A real virtual IP round trip between two peers comes after tunnel integration and is verified in Phase 7
- No adapter or route remains after the client exits
- After an abnormal exit, rerunning recreates the adapter normally
- The first item is checked by changing the values in `cmake/Wintun.cmake` and configuring again. The
  remaining adapter items are run in one go by `scripts/adapter-check.ps1`. It needs administrator
  rights, so it is not in `scripts/test.ps1`. Without administrator rights it ends without a verdict

### Risk

Windows virtual networking can be more complex than expected. This work is kept separate from the
Phase 4 NAT traversal work. Wintun is used only for virtual interface access; the routing decision
logic is owned by the project.

---

## Phase 7: Virtual Adapter and P2P Tunnel Integration

- **Goal:** Forward virtual network IP packets between peers.
- **Priority:** P2
- **Requirements:** The [Requirement Traceability](#requirement-traceability) table is the source. Not repeated here

### Tasks

- Remove the test-only `--peer` argument, `raw` console command, and `rx.raw` log ([ADR 0028](decisions/0028-remove-test-peer-raw.md))
- Read outgoing IP packets from Wintun
- Determine the target peer from the destination virtual IP
- Encapsulate as `DATA` packets
- Transmit over the direct UDP connection
- Decapsulate received packets
- Inject the original IP packet into Wintun
- Inbound firewall rule for the virtual adapter ([`windows-prereq.md`](windows-prereq.md) 2). ICMP echo and TCP from the peer must come in through the adapter. The client verifies the rules and creates them if missing
- Narrow the test build's ICMP responder to destinations outside the routing range ([`concurrency.md`](concurrency.md) chapter 3)
- Handle packet size limits and fix the MTU
- Add counters and diagnostics. `tx_drop_not_unicast` ([`protocol.md`](protocol.md) 8.5) and the sent/received byte and datagram counters (`concurrency.md` chapter 3)
- The pre-start decisions are [ADR 0029](decisions/0029-decisions-before-phase-7.md)

### Deliverable

Two Windows machines communicate using virtual IPs only.

### Verification

- The two-machine verification runs on the product build. The test build's ICMP responder does not get involved
- Before starting, check on both machines that no other block rule stops TCP 25565 or ICMP echo requests.
  The startup verification checks only our rules, not this (`windows-prereq.md` 2)
- `ping` round trip to the peer's virtual IP succeeds
- File transfer between virtual IPs succeeds with matching content. Send it through a temporary TCP
  server on 25565 and compare the SHA-256 on both sides
  ([`tools/transfer/Test-Transfer.ps1`](../../tools/transfer/Test-Transfer.ps1)). **This item is the verdict for NFR-2**
  - It shows that non-Minecraft traffic passes through the tunnel unchanged
  - One more pass condition is attached. Run this test and the Phase 8 Minecraft test with the same
    tunnel build. If the tunnel code had to be changed to switch applications, NFR-2 does not hold
- Maximum-size packets are delivered without fragmentation (MTU value fixed by measurement)
- Packets sent to a virtual IP with no routing target are discarded and the counter increments. It works on one machine, so `scripts/adapter-check.ps1` checks it
- Injection failure handling ([`concurrency.md`](concurrency.md) chapter 3 One Loop Iteration).
  When the send ring is made full, that packet is discarded as `drop_inject_ring_full` and **the
  loop does not wait there**
  - The verdict does not look at the counter alone. Also check that the keepalive send interval is
    maintained during the interval where injection fails
  - An implementation that retries until space frees up is caught because that interval collapses
  - The verdict is made by a unit test that makes the send ring full with a fake adapter
    (`tests/adapter_loop_test.cpp`). The real ring depends on how fast the operating system drains it,
    so it cannot be filled deterministically
- Cross-check send/receive byte counters against a packet capture. **The pass criteria belong to the
  table below.**

| Item | Definition |
|------|------|
| Counting basis | **UDP payload bytes including the tunnel header.** Ethernet, IP, and UDP headers are not counted |
| Measurement point | The client counts the bytes returned by successful `sendto`/`recvfrom` (`tx_bytes`, `rx_bytes` of `concurrency.md` chapter 3). The capture filters by that socket's local UDP port on the same machine. The counters do not distinguish peers or packet types, so the capture does not either |
| Sample condition | **Generated traffic,** not game traffic. It is one 64 MiB file transfer with the same tool as the file transfer item above. The peer sends to the measuring side. That process carries no other application traffic (Measurement boundary below). The session's control packets may mix in, and the counters and the capture both count them |
| Network condition | **The two PCs' private subnets do not overlap.** If they do, put one side on a network in another range, such as a phone hotspot |
| Measurement boundary | **The whole lifetime of the measuring client process.** The capture is started before the client starts and stopped after it exits. The counters start at 0, so the full dump at exit is the sum over that interval. **The peer exits first, and the measuring side exits a few seconds later.** The other way round, the peer's keepalives arrive after the measuring side's last receive and are left only in the capture. The counters accumulate from process start and keepalive and `PING` flow even when idle, so cutting in the middle leaves no way to align the counter difference with the capture boundary. The procedure is [`field-test/README.md`](../../field-test/README.md) test 6 |
| Valid interval | Judge **only in an interval where the capture tool reports 0 loss.** If it is non-zero, it is not a failure; discard and measure again |
| Pass condition | Byte sums match in the valid interval. If the capture sum is **greater** than the counter sum: on the send side bytes were sent uncounted, which is a failure. On the receive side, if the operating system's UDP receive error statistics (`netstat -s -p udp`) rose in that interval, it is not a failure; discard and measure again. A datagram dropped from the socket buffer is in the capture but not in `recvfrom`. If they did not rise, bytes were received uncounted, which is a failure. Both are counting bugs |
| Packet count | **Recorded for reference only.** The counters are `tx_datagrams` and `rx_datagrams`. With UDP segmentation offload on, the capture sees a different number of datagrams. The byte sum is still the same |

  **What this test does not guarantee.** Accuracy in an interval where the capture experiences loss is
  not judged. This test says nothing about counting accuracy under high load

  > **Why a file transfer.** The console `send` stops with `WSAEWOULDBLOCK` when the socket send buffer
  > fills. At large sizes only a few dozen datagrams go out per command, so it cannot reach a useful
  > count. A file transfer runs to the end because TCP resends what is lost, and it produces tens of
  > thousands of datagrams.
  >
  > **Why a network condition.** If the peer's private candidate is inside the own subnet, a `HELLO` goes
  > to that address during the punch. If no device has that address, the datagram may be counted because
  > `sendto` succeeded and still never reach the wire. In a measurement where both homes' routers used
  > the same range, only the send counter exceeded the capture, by multiples of the `HELLO` size. This
  > behavior was not confirmed, so the condition avoids it instead of changing the verdict rule. The
  > rationale is [ADR 0032](decisions/0032-byte-count-check-uses-a-file-transfer.md).

---

## Phase 8: Minecraft Validation and GUI Demo

- **Goal:** Demonstrate a real multiplayer session through the GUI.
- **Priority:** P2
- **Requirements:** The [Requirement Traceability](#requirement-traceability) table is the source. Not repeated here

### Tasks

- **Rehearse once before the demo.** On the same network pair as the demo, create and join a room with
  the client and go as far as connecting to Minecraft. It is done a few days before, while there is still
  time to respond. The direct-connection verdict is an observation at a point in time and can be
  invalidated by a router replacement or an ISP configuration change
  - If the connection fails or drops in the rehearsal or the demo, use `tools/nat-probe` to tell whether
    the cause is mapping, filtering, or timing
  - This rehearsal replaces the Phase 8 preparation re-measurement of
    [ADR 0001](decisions/0001-no-direct-connection-fallback.md). There is no just-before-demo
    re-measurement and no mapping lifetime measurement of the demo networks. The rationale is
    [ADR 0037](decisions/0037-one-rehearsal-before-the-demo.md)
- Run a Minecraft Java server on the host
- The player connects to the host's virtual IP
- Confirm login and world entry
- Extended play
- Measure latency and disconnection behavior
- Record packet and connection metrics
- **Implement the minimum GUI** (the five actions of [`spec.md`](spec.md) FR-15). Qt is used
- **The member list and each member's connection status are read from the roster the host sends over
  the tunnel** ([`protocol.md`](protocol.md) 5.7 ROSTER). What that status means is set by the FR-15
  note under the FR table of `spec.md`. Sending, receiving, and validating the roster are Phase 4
  deliverables; this Phase only displays it
- **What had to be decided before starting was decided by [ADR 0034](decisions/0034-decisions-before-phase-8.md).** The GUI thread
  model is owned by [`concurrency.md`](concurrency.md) chapter 1 Threads, the values the window takes and its screen by
  [`architecture.md`](architecture.md) 3.5 Startup Inputs, the relation between the buttons and the rate limit by
  [`control_plane.md`](control_plane.md) 6.4 Rate Limit, and elevation refusal, the timing of leftover cleanup, and the Qt runtime by
  [`windows-prereq.md`](windows-prereq.md) 1, 4, and 14
- **Linux console client** ([ADR 0035](decisions/0035-linux-console-client.md)). It lets the two-machine verification run with a Windows machine and a Linux
  machine. The execution prerequisites are owned by [`linux-prereq.md`](linux-prereq.md)
  - Verification: run a Windows host with a Linux player, and a Linux host with a Windows player, once each. Check joining the room,
    virtual IP `ping` in both directions, and that the peer receives `CLOSE` when one side ends with a shutdown signal. When Linux is
    the host, also check the Minecraft connection
- **Measure the file list and size when building the Qt distribution for the first time.** Write what `windeployqt` gathered in
  `windows-prereq.md` 4 Qt runtime
- **Measure whether host shutdown fits inside the OS grace period.** Measure whether the `CLOSE`
  messages sent per session (at most `MAX_PEERS - 1`) plus adapter cleanup finish inside 3 seconds. This is measuring,
  not deciding (`concurrency.md` chapter 7 Shutdown)
  - The console build is measured by closing the console window, via `CTRL_CLOSE_EVENT`
  - The GUI build measures the `WM_ENDSESSION` path with a logoff

### Deliverable

```text
Minecraft Client -> 10.100.0.1:25565 -> Project Virtual Network -> Minecraft Server
```

### Verification

- **The five actions of FR-15 are performed end to end through the GUI alone** (`spec.md` T-7). No command line arguments are used
- **When one player is cut, the other player's member list shows that member as disconnected**
  (the last condition of T-7). The judgement deadline is the moment the host learns of the
  disconnect plus one roster period (`protocol.md` 5.7 ROSTER)
  - There are three machines: one host and two players. The only way a player learns another player's state is the roster
  - A clean shutdown makes it the moment the host receives `CLOSE` (`protocol.md` 5.6 CLOSE)
  - Killing the process makes it the moment of the idle timeout (`protocol.md` chapter 11 Timers)
  - Run each of the two once. Running only one leaves one disconnect verdict path untested
  - **If the one cut is the host, there is no side left to send the roster.** What the player sees
    then is not a change in the member list but leaving the room and returning to the lobby, and that
    rule is owned by the Lobby section of [`concurrency.md`](concurrency.md) chapter 7. Run that case
    once too
- The player connects by entering only `10.100.0.1:25565`, with no public IP/port entry
- Succeeds with no port forwarding rule on the host's router
- No forced disconnect during 30 or more minutes of continuous play
- Record the game-displayed latency and the tunnel RTT over the same interval and **report the
  difference between them.** The pass criteria belong to the table below

| Item | Definition |
|------|------|
| What is measured | Game-displayed latency is the value the Minecraft client shows; tunnel RTT is the `PING`/`PONG` measurement. **They do not measure the same thing.** The game value is an application-layer round trip and sits on top of the tunnel |
| Measurement point | The game value is read from the network graph on the F3 debug screen of the player-side Minecraft; the tunnel value is read from the client log |
| Sample condition | At least 20 each over the same interval. Log the start and end of the interval. **This is not a claim of statistical sufficiency; it is the minimum condition for a record.** The game-displayed latency updates about once a second, so collecting 20 takes roughly 1 minute |
| Statistics | Median and interquartile range. Mean and standard deviation are not used |
| What is judged | **Measurement consistency. Not quality.** No matter how large the game latency is, this criterion alone does not fail it. Perceived quality is judged by the propagation test below |
| Pass condition | The median of the game-displayed latency is **at or above** the tunnel RTT median. If it is smaller, it still passes as long as the difference is within the tolerance. The tolerance is the larger of the tunnel RTT interquartile range and one unit of the game display's resolution. On a quiet LAN the interquartile range approaches 0, and if screen rounding alone could flip the result there, a correct implementation would fail. Smaller by more than the tolerance is a failure and means one of the two is being measured wrong. Do not invent the tolerance in milliseconds. Use only the spread from the same measurement and the tool's display resolution |
| Report | Put the median and interquartile range of the difference in [`experiments.md`](experiments.md) |

  **What this criterion does not guarantee.** No absolute latency ceiling is guaranteed. Perceived
  quality is judged only by the propagation test below
- Place blocks and chat several times; there is no noticeable delay before they appear on the other client. The repository owner
  watches and judges this directly
- **Record the behavior when Wi-Fi drops.** It is not judged. Turn off the player-side Wi-Fi for about 10 seconds and about 60
  seconds. 60 seconds exceeds the 50-second idle timeout ([`protocol.md`](protocol.md) chapter 11 Timers). Write down what happens to
  the session state on both sides, the `FAIL` lines, and the Minecraft connection

---

## Phase 9: Monitoring and Experimental Evaluation

- **Goal:** Go beyond a working demo and produce measurable CSP analysis results.
- **Priority:** P3
- **Requirements:** The [Requirement Traceability](#requirement-traceability) table is the source. Not repeated here

### Tasks

- **The pre-start decisions are owned by [ADR 0039](decisions/0039-decisions-before-phase-9.md).** They cover the collection schema, authentication, upload period, retention period,
  table, resource isolation, and the aggregation and graphs. The results are in [`architecture.md`](architecture.md) 3.4 Telemetry Service, 6.3 Telemetry Service
  Interface, and chapter 9 Telemetry Upload
- **The measurement plan is fixed before measuring.** Where the networks in the test environment table below come from, the peer devices and people, and the schedule
- The client's `--telemetry` input and the build default (`architecture.md` 3.5 Startup Input)
- Record creation and upload in the client. Move telemetry upload to a dedicated thread and a lossy queue
  ([`concurrency.md`](concurrency.md) chapter 6 Telemetry Isolation, `architecture.md` chapter 9 Telemetry Upload)
  - Connection establishment time, RTT, packet loss, jitter, session bytes, session duration
- Implement and deploy the telemetry service (a separate process and port from the control server). Room matching, input caps, storage, CloudWatch metrics, systemd
  resource limits and the journald cap (`architecture.md` 3.4)
- Widen the deploy tool. [`tools/cp-deploy`](../../tools/cp-deploy/README.md) picks a target and also deploys the telemetry service
- **The telemetry load is applied inside the instance from several loopback sources.** Run `verify.py --tm-load` on the instance against
  `127.0.0.1`, rotating the source of each request over loopback addresses starting at `127.0.0.2`. Usage is in the [`tools/cp-deploy`](../../tools/cp-deploy/README.md) README.
  Record with the result that the load program uses the same instance's resources and does not cross the network or the security group

  > **Why.** The per-source budget is 30 a minute per source, so one machine cannot reach the global cap (5 per second). The server
  > tells sources apart by the connection's peer IP, so each loopback address is counted separately. The deployed configuration does not change and no infrastructure is added
- **The repository owner does the AWS console work.** It is done before the service is first deployed
  - Lower the control plane table's capacity to RCU 20, WCU 20 ([`control_plane.md`](control_plane.md) 7.6)
  - Create the telemetry table. Its keys, capacity, and TTL are set by Storage in `architecture.md` 3.4 Telemetry Service
  - Add the permissions of `architecture.md` 3.4 to the instance role
  - Open inbound TCP 8001 in the security group
- **The repository owner creates the CloudWatch dashboard after the field measurements.** The dashboard only shows stored metrics, so data from before it was created is still visible. The 1-minute resolution values a batch's graphs use are fetched within 15 days of measuring it

  > **Why 15 days.** CloudWatch keeps 1-minute resolution data for 15 days and 5-minute resolution data for 63 days. Whenever the dashboard is created, only the coarser resolution remains after that
- **Put the analysis script in `tools/`.** It reads the records of a UTC time range from DynamoDB and builds the tables that go into
  [`experiments.md`](experiments.md). It uses only `boto3` and the standard library
  - Attempt count and success count, 95% Wilson interval, count per failure code, comparison by observed mapping behavior, comparison paired with the mapping behavior of the host in the same room, by same LAN or not, by build kind, host-side establishment time, session values (RTT, jitter, loss, session duration), the number of losses visible as gaps in the send sequence number
  - The tool is [`tools/tm-analysis`](../../tools/tm-analysis/README.md). What is counted from which records (denominator and numerator per result, the `room_known` filter, the loss count) and the format of the measurement batch file
    belong to that README
  - The limits of the `room_known` filter are written in `experiments.md`
- State the collected items in the README and the package guide. Also state that addresses, candidates, and display names are not uploaded
- For each measurement batch, write the UTC time range and the environment in a local file blocked by `.gitignore` (`tools/tm-analysis/local/`). Telemetry does not carry the environment, so the analysis script splits by this. `experiments.md` carries only the date and the environment. Publishing times only down to the date is required follow-up 2 of [ADR 0001](decisions/0001-no-direct-connection-fallback.md)
- Test across multiple network environments
- Compare successful and failed NAT traversal cases (by observed mapping behavior, not NAT type)
- Visualize experimental results. The graphs are drawn by [`tools/tm-plot`](../../tools/tm-plot/README.md) ([ADR 0042](decisions/0042-experiment-graphs-drawn-by-analysis-tool.md)). Graphs put in `experiments.md` must not show clock times on the time axis; convert it to elapsed time or dates (ADR 0001 required follow-up 2)
- Document limitations
- Put the Phase 9 measurements and analysis in [`experiments.md`](experiments.md)

### Test Environments

| Environment | Purpose |
|------|------|
| Same LAN | Baseline measurement |
| Home network to home network | Primary use scenario |
| Home network to mobile hotspot | Difficult NAT conditions such as CGNAT |
| Campus network to home network | Institutional firewall conditions |
| Other available NAT behaviors | Comparison by mapping behavior. A destination-dependent mapping is also measured as an emulated controlled condition ([ADR 0040](decisions/0040-emulated-destination-dependent-mapping.md)) |

### Statistical Design

**The table below is the statistical design of Phase 9.** It fixes, before measuring, what counts as
one trial, whether trials are independent, and how uncertainty is written.

> **Why.** Without that, nobody can later say what the resulting numbers mean.

| Item | Definition |
|------|------|
| One trial | From client start to reaching `CONNECTED` or recording a failure code. Session duration and quality measurement are a separate interval after `CONNECTED` |
| Between trials | Shut the client down and restart with a new `session_epoch`. Rest longer than the idle timeout (50s) so the previous NAT mapping is no longer alive |
| Independence | **10 consecutive runs on the same network on the same day are not called independent trials.** Router state and the ISP path are shared. Record them as repeated measurements and count only environment changes as separate conditions |
| Representative value | Median and interquartile range. **Mean and standard deviation are not used.** RTT and establishment time are skewed, so the mean does not represent them |
| Success rate | **Always write the denominator n** alongside the ratio. When attaching an interval, use the Wilson score interval. The normal approximation produces a wrong interval when n is small and the ratio is near 1 |
| Sample count | 10 or more per environment. **Not a claim of statistical sufficiency.** It is the minimum that is feasible on the networks reachable in one semester. Write that limitation in [`experiments.md`](experiments.md) and do not overload the numbers with meaning |

**What this design does not guarantee.** This design is not population estimation. It only records
what was observed on the few networks we could reach, and it does not generalize to other NAT
environments.

### Deliverable

A repeatable experiment set and data for the final report and presentation.

### Verification

- Rerun the control plane outage test: with telemetry enabled, taking **both the control server and
  the telemetry service** down keeps the tunnel for 10 minutes (NFR-3). The Phase 5 test is rerun in
  the telemetry-enabled configuration.

  > **Why.** Both are taken down because a failure of either must not break the tunnel. Taking down
  > only one leaves the other alive, and then it is not clear what held the tunnel up
- With **only the telemetry service process** stopped, room creation, room join, and `get_peers`
  respond normally (NFR-10). This is the verdict for separation 4
  ([`architecture.md`](architecture.md) 3.4 Telemetry Service). It is not a test that takes the
  instance down. Both are on the same EC2, so taking the instance down kills both and judges nothing
- With **only the control server process** stopped, metrics uploads are received normally (NFR-10).
  This is the verdict for separation 2. An implementation where telemetry asks the control server process
  fails here. Room matching reads the table, so even then `room_known` is attached as `true` or `false`
- The telemetry service's record checks and room matching pass a case table. The table has a right type and a wrong type for each field of 6.3, and the four cases of `room_known` (`architecture.md` 3.4 Room Matching)
- The input caps apply. Over the source budget gives `rate_limited`, over the global cap or the concurrent connections gives `unavailable`, over the body cap gives `too_large`
- Run the two checks of [`windows-prereq.md`](windows-prereq.md) section 6 (the bind inside the instance, `Test-NetConnection` on this machine) against port 8001 of the deployed telemetry service
- Load the instance running both services; control plane operations respond normally and the telemetry service stays within its systemd limits. The control plane load is that of `tools/cp-deploy/verify.py --soak`, and the telemetry load is uploads up to the global cap
  - The telemetry load uses the records of `verify.py --tm-load`. They are host `interval` records with `room_id` `null` and `build_kind`
    `test`. So they do not enter the CloudWatch metrics or the analysis script's attempts, successes, and session values. They stay in the telemetry table. The send
    sequence number grows only on accepted requests, so rejected requests do not count in the loss count
- Compare the `SetupTime` and `Rtt` percentiles on the CloudWatch dashboard with the analysis script's values once. If they differ, the numbers in `experiments.md` use the analysis script's values
- With the queue full, metric recording on `[loop]` does not block and `telemetry_queue_dropped`
  increments. **Also check the size and the drop direction**
  - The ring size is owned by [`concurrency.md`](concurrency.md) chapter 6 Telemetry Isolation.
    The value at this point is 256 entries
  - When full it drops the new record. An implementation that drops the oldest must be filtered here

  > **Why.** Dropping the oldest makes the metrics look better, but the producer is moving the
  > consumer's tail.
- At least 10 repeated measurements collected per environment. Follow the trial definition and spacing of the statistical design above
- Every failure has its stage code and NAT environment information recorded. Controlled failures and real-environment failures are **tallied separately** (A-2)
- **Run both controlled failure scenarios for real** ([`spec.md`](spec.md) A-2)
  - (1) Blocking outbound UDP in the host firewall and starting the client records
    `STUN_DISCOVERY_FAILED`. Revert the rule after the test
  - (2) Injecting a non-responding endpoint records `HOLE_PUNCH_TIMEOUT`. This reruns the same Phase 4
    test once more in this configuration
  - The two are evidence of the failure handling path, not evidence of a failure rate. Write them that
    way in the tally

  > **Why (1) is a different path from Phase 2.** The "non-responding address" test of Phase 2 has a
  > wrong address, while this one has our own transmission blocked. Whether the deadline and the
  > recording still run on a blocked path is only observed here.
- Success rate is tallied by observed mapping behavior. No statement asserts a NAT type from RFC 5389 Binding results alone
- Graphs and a limitations write-up are included in [`experiments.md`](experiments.md)

---

## Stretch Goals

Start only if Phases 1-9 finish with time to spare. Do not proceed at the expense of the core P2P goal.

| Item | Note |
|------|------|
| Relay fallback | For peers that cannot connect directly. Rescues environments classified as unsupported in Phase 4 |
| Encryption and peer authentication | No in-house cryptographic algorithms. "Stretch 5" below ([ADR 0051](decisions/0051-stretch-5-encrypt-and-authenticate-the-tunnel-with-x25519-and-chacha20-poly1305.md)) |
| Control plane TLS and caller authentication | The limits v1 accepts are in [`control_plane.md`](control_plane.md) 1.2 Trust Assumptions |
| Windows installer | |
| Automatic reconnection | |
| Virtual network with 11 or more people | One room caps at 10 ([ADR 0006](decisions/0006-star-topology-no-relay.md), [ADR 0047](decisions/0047-room-limit-raised-to-10.md)). The work that raised it from 5 to 10 is "Stretch 2" below ([ADR 0044](decisions/0044-host-cost-measurement-and-criteria-for-larger-rooms.md)) |
| UDP-based game validation | Further proof that the tunnel is game-agnostic |
| macOS client | Outside the current target OS list. Amend [`spec.md`](spec.md) C-1 when starting. `platform/posix` is the place macOS would share ([ADR 0035](decisions/0035-linux-console-client.md)) |
| Mobile client | Outside the current target OS list. Amend [`spec.md`](spec.md) C-1 when starting |
| Room admission control | Even with the room code, nobody gets in without the host's acceptance. See "Stretch 1" below ([ADR 0043](decisions/0043-room-admission-control.md)) |
| Host upload measurement | Mean and bursts of the host upload needed per party size. See "Stretch 6" below ([ADR 0053](decisions/0053-measure-host-upload-every-second-on-the-player-side-interface.md)) |

**Order.** The six below are done in this order. If time runs short, cut from the end. The other rows are not done this time.

| Order | Item | To decide before starting |
|:---:|------|------------------|
| 1 | Room admission control | Nothing. ADR 0043 decided it |
| 2 | Virtual network with 6 or more parties | Nothing. ADR 0044 decided the measurement and criteria. After measuring, ADR 0047 set `MAX_PEERS` to 10 |
| 3 | GUI polish | None. [ADR 0048](decisions/0048-stretch-3-is-admission-screens-and-member-count-only.md) set the boundary |
| 4 | Control-plane TLS | None. [ADR 0050](decisions/0050-stretch-4-tls-on-control-plane-and-telemetry-paths.md) decided it. The telemetry path is included too |
| 5 | Encryption and peer authentication | None. [ADR 0051](decisions/0051-stretch-5-encrypt-and-authenticate-the-tunnel-with-x25519-and-chacha20-poly1305.md) decided it |
| 6 | Host upload measurement | None. [ADR 0053](decisions/0053-measure-host-upload-every-second-on-the-player-side-interface.md) decided it |

Items 4 and 5 use one crypto library, OpenSSL. [`spec.md`](spec.md) NFR-5 and [`architecture.md`](architecture.md) chapter 11 External dependencies own the approval and the provided scope.

> **Why 4 comes before 5.** The public keys of 5 travel over the control plane. Item 4 protects that path first. Item 5 also reuses the work of bringing OpenSSL into the build and the package in 4.

### Stretch 1: Room admission control

**Work.**

- Control server: `reject` and `lock` in `host_report`, `room_locked` in `join_room` ([`control_plane.md`](control_plane.md) 4.3, 4.6, 6.3). Tests and mutation cases
- Client: replace the automatic `confirm` with waiting for acceptance. Approval window, console commands, the GUI's join-request rows and lock ([`architecture.md`](architecture.md) 3.5 Startup Inputs)
- Test harnesses and field scripts send `approve` to the host
- Server deployment. After the repository owner approves

**Verification.**

- Client unit tests. Before acceptance nothing goes into `confirm`. Accepting reports at once. If skipped for lack of candidates, it goes into the next report again. After the approval window, the request is rejected
- Server unit tests. `join_room` into a locked room, unlocking, a retry with the same `client_nonce`, `reject` not deleting a peer that has `PAIR#`. A mutant dies for every new decision branch
- `lobby-check` cases in `scripts/test.ps1 -Full`. Before acceptance the player does not receive the host's candidates. A rejected participant's seat frees at once. A locked room gives `room_locked`. Accepting just before the approval window ends still connects within the player's deadline
- One field run. A Linux console host and a Windows GUI player, from acceptance to a Minecraft connection
- During that field run, DynamoDB usage stays at or below the provisioned capacity in [`control_plane.md`](control_plane.md) 7.6 and throttles are 0. The method is the same as the CloudWatch table metrics item in the Phase 3 verification "Deployment" group

### Stretch 2: Virtual network with 6 or more parties

The new `MAX_PEERS` is decided after measuring the host's cost. The rig, the criteria, and the rule for choosing the value belong to [ADR 0044](decisions/0044-host-cost-measurement-and-criteria-for-larger-rooms.md). The chosen `M` is 10, and the decision with the added capacity criterion belongs to [ADR 0047](decisions/0047-room-limit-raised-to-10.md).

**Work.**

- Measurement rig: tools that start console players and Minecraft bots in network namespaces on device `G`, a host CPU sampler, and a judging script. Under `tools/`
- Measure each N with the measurement build and the measurement control server. Graphs use the Phase 9 analysis tools
- With the candidate value, measure concurrent join and one room's `Query` RCU on the real table. It writes and deletes test items, so only after the owner approves
- Record the chosen value `M` in a new ADR. Change `MAX_PEERS` in [`protocol.md`](protocol.md) chapter 3 first, then its copies and descriptions. Also change [`spec.md`](spec.md) FR-4

**Verification.**

- The measurement results are judged by ADR 0044's criteria, and that judgment is in `M`'s ADR
- Client and server unit tests. After the participant pool fills `M - 1` seats, the next join is `room_full`. `ROSTER` encodes and decodes correctly with `M` members
- Real table. `M - 1` players joining at once all get in within the retries. In the worst minute, with `M - 1` players all waiting for acceptance and polling at the polling interval ([`protocol.md`](protocol.md) chapter 11), reads stay within the table RCU in [`control_plane.md`](control_plane.md) 7.6 (the capacity criterion of [ADR 0047](decisions/0047-room-limit-raised-to-10.md))
- A `lobby-check` case with capacity `M` in `scripts/test.ps1 -Full`
- Hole punching is claimed only up to the head count measured with real devices. That field run happens in the stretch field-run batch

### Stretch 3: GUI polish

[ADR 0048](decisions/0048-stretch-3-is-admission-screens-and-member-count-only.md) set the scope: the three admission control screens and the member count. [ADR 0049](decisions/0049-failures-show-a-cause-sentence-without-the-code.md) added the failure display. The screen rules are owned by
[`architecture.md`](architecture.md) 3.5 GUI executable and Member list.

**Work.**

- Player: while waiting for the host to accept, say so on the status line and in the console guide
- Host: move join requests into lines inside the member list, with the seconds left in the approval window and the `Accept` and `Reject` buttons in a cell merging the virtual IP cell and the connection state cell. Move the lock check box to the right of the own virtual IP line
- Host console: the seconds left in the approval window in the request guide and in the room `help`
- The member count above the member list
- Show failures as a cause sentence without the code, on the GUI status line and the console screen. The `FAIL` line of redirected standard output stays

**Verification.**

- Client unit tests. A request's deadline is set by when it was first seen and the approval window. A player's wait is true only while it polls `get_peers`.
  Request lines come below the roster lines and only for a host. The seconds left do not go below 0. Mutations of the seconds-left count die
- Client unit tests. Each failure path sets the cause of the [`architecture.md`](architecture.md) chapter 8 failure sentence table. The `FAIL` line goes only to redirected output. Mutations of each branch choosing the cause die
- `scripts/test.ps1 -Full`
- A human check. Run the accept flow once with a Linux console host and a Windows GUI player, and once with a Windows GUI host and player

### Stretch 4: Control-plane TLS

The decision is [ADR 0050](decisions/0050-stretch-4-tls-on-control-plane-and-telemetry-paths.md). The rules are owned by [`control_plane.md`](control_plane.md) 3.6 TLS, 3.4 Server-Side Time Limits, 7.2, and 8.2.

**Work.**

- Server: in the accept loop the two services share, take an in-progress request slot and then start TLS. With no slot, drop the connection without a response. The `tls_error` counter. Linger over TLS. The test self-signed certificate and key live in the test folder. Tests and mutation cases
- Client: `control/tls` (memory BIO, TLS 1.3, pin check), and `control/exchange` does the handshake within the connect stage deadline. `--server-pin` and `SANGTACHI_SERVER_PIN`. Tests and mutation cases
- Build: the vcpkg manifest at the repository root, `scripts/build.ps1` and `scripts/package-gui.ps1` (the OpenSSL notice in `NOTICE.txt`), `libssl-dev` on Linux
- Test harness: `scripts/harness-lib.ps1` starts the test server with TLS and gives the client the test pin
- Deployment: `tools/cp-deploy` creates the key on the instance and fetches the pin. Creating the key for the first time and deploying the server come after the repository owner approves
- Rebuild the builds on the field-test machines with the new pin

**Verification.**

- Server unit tests. Clients with TLS 1.2 or lower are not accepted. A connection that does not finish the handshake is dropped at `SERVER_READ_TIMEOUT_S` and holds a slot meanwhile. With no slot, the connection is dropped without a handshake and `unavailable` goes up. A handshake failure raises `tls_error`. A connection that does not answer the TLS shutdown is aborted after `TLS_SHUTDOWN_TIMEOUT_S` and holds its slot until then. Mutations of each new decision branch die
- Client unit tests. With a matching pin the request goes out. With a different pin no request byte goes out and it is a transport error. A case table for the pin format check. A handshake that runs past the connect stage deadline is a transport error. Mutations of the pin comparison and the deadline branch die
- Linger over TLS. Send `413` 20 times and get the response all 20 times without a connection reset
- `scripts/test.ps1 -Full`
- Against the deployed server, `curl --pinnedpubkey` gets a response when the pin matches and none when it does not. A plaintext request gets no response
- Field run. Use the server's `http.request` `ms` to measure how much the time per request grew compared to before TLS. If this value differs much from the estimate in ADR 0050, revisit `MAX_INFLIGHT`
- Once from acceptance to a Minecraft connection with a Linux console host and a Windows GUI player. Run this during the stretch field-run batch

### Stretch 5: Encryption and Peer Authentication

The decision is [ADR 0051](decisions/0051-stretch-5-encrypt-and-authenticate-the-tunnel-with-x25519-and-chacha20-poly1305.md). The rules are owned by [`protocol.md`](protocol.md) chapter 2 Security Model, 4.6 Keys and Sealing, 8.1 Common Checks, chapter 12, and
[`control_plane.md`](control_plane.md) 4.4, 4.5, and 6.3.

**Work.**

- Client: `tunnel/crypto` (OpenSSL X25519, HKDF-SHA256, ChaCha20-Poly1305). A key pair per join, `public_key` of `register_candidate`,
  pair keys from `public_key` of the ready element, sealing in the session's send path, 8.1 check 8 in the tunnel's receive path. `TUNNEL_VERSION` `0x02`, `MAX_INNER` 1436,
  `sequence` does not wrap. Tests and mutation cases
- Server: format check and storage of `public_key` in `register_candidate`, `public_key` in the ready element. Tests and mutation cases
- Test harness: the fake peer of the control server harness sends and receives sealed packets. The three algorithms are implemented with the Python standard library and checked
  with RFC test vectors (ADR 0051 decision 13)
- Server deployment. After the repository owner approves. Rebuild the builds on the field-test machines

**Verification.**

- Client unit tests. RFC 7748, RFC 5869, and RFC 8439 test vectors. No session is made with a low-order point or an equal public key. Flipping any bit in the parts that pass
  checks 1-7 of 8.1 (the header's `session_epoch` and `sequence`, the ciphertext, the tag) gives `drop_bad_tag` and changes no other counter or state. The tag check comes before the retired list. Nothing is sent after
  `0xFFFFFFFF`. A new key pair per join, and no private key in the logs. Mutations of the tag check, the check order, the equal-public-key rejection, and the number exhaustion branches die
- Server unit tests. A `public_key` format violation is `bad_request`. Only ready elements carry `public_key`. Registering again changes it. Mutations of each new decision
  branch die
- Interoperability. The harness's Python implementation and the client produce the same bytes on the same test vectors
- Fuzz stage 2 raises `drop_bad_tag` and the counters after it together (Phase 5 verification)
- `scripts/test.ps1 -Full`, and `-Slow` when closing this item. Includes the round trip at the boundary size 1436
- Real table. Measure the reads again over the worst minute, while nine players wait for acceptance together and poll at the polling interval ([`protocol.md`](protocol.md) chapter 11). `public_key` made the items larger ([`control_plane.md`](control_plane.md) 7.6). It writes and deletes test items, so it needs owner approval
- Field run. In three Phase 9 environments (same LAN, home to home, home to hotspot), measure RTT and loss after sealing and compare them with [`experiments.md`](experiments.md) 6.2.
  Measure host CPU again with the host cost rig of stretch 2 ([ADR 0044](decisions/0044-host-cost-measurement-and-criteria-for-larger-rooms.md)) and compare it with the values from then. With adapter MTU 1400 and its changed headroom (36 bytes), it again passes
  the maximum size check of [`experiments.md`](experiments.md) chapter 2. Run this during the stretch field-run batch

### Stretch 6: Host upload measurement

The decision is [ADR 0053](decisions/0053-measure-host-upload-every-second-on-the-player-side-interface.md), and extending N to 16 and comparing sent bytes directly is [ADR 0054](decisions/0054-extend-the-upload-measurement-to-16-and-compare-sent-and-delivered-bytes-directly.md). The rig and the load are those of stretch 2 ([ADR 0044](decisions/0044-host-cost-measurement-and-criteria-for-larger-rooms.md)).

**Tasks.**

- Rig: a sampler on machine `G` that records the veth transmit counters every second, the measurement runner starting and collecting it for each N, and an analysis script that gives each window's mean, 95th percentile and maximum of the 1-second values, per-player values, and the share Sangtachi adds. Under `tools/host-cost`
- Measure N = 2, 4, 6, 8, 10, 12, 16 with a measurement build of the current code with only `MAX_PEERS` and the `ROSTER` size check tied to it adjusted to 16 (client and measurement control server). This constant is not committed

**Verification.**

- Analysis script unit tests. Mean, percentile, maximum, subtracting the Ethernet header, per-player values, the added share, and the cases with no value. Mutations of each computation are killed
- Sampler unit test. Only the bridge-side veths are summed, not the namespace side or other interfaces
- One short trial run puts the sampler file in the runner's folder and the analysis script gives values
- Both windows' values for each N are in [`experiments.md`](experiments.md), together with the CPU, RTT, and the comparison of the host's send failures with the loss counted by players of the same run

---

## Risk Management

| Risk | Response |
|------|------|
| Hole punching does not work on all networks | Validate early in Phase 4 before building upper layers. Record NAT-related failures rather than hiding them. Reserve relay fallback as a follow-up solution. State supported/unsupported conditions explicitly |
| Windows virtual networking is more complex than expected | Separate virtual adapter work from NAT traversal work. Verify direct P2P first with ordinary application data. Use Wintun only for interface access. The project owns the routing logic |
| Scope overrun | Fix the P0-P4 priorities. Remove from the lowest priority upward and keep the core P2P goal until the end |
| Third-party library constraints | Request approval before using non-basic dependencies such as Wintun. Implement core algorithms independently of those dependencies. Document exactly what each library provides |
