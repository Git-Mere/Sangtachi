# Concurrency Model

**Project:** Direct-First P2P Virtual Network for Multiplayer Games
**Target platform:** Windows 10 / 11 x64 and Ubuntu 24.04 or later x64 console (client, [`spec.md`](spec.md) C-1)
**Requirements:** [`spec.md`](spec.md) NFR-1, NFR-2, NFR-3
**Design:** [`architecture.md`](architecture.md) 3.1 Client / **Protocol:** [`protocol.md`](protocol.md) chapter 11 Timers
**Schedule:** [`roadmap.md`](roadmap.md) Phase 1

> Korean version: [`../kor/concurrency.md`](../kor/concurrency.md)

---

## 0. Where This Document Sits

**This is the single source for the client thread and loop structure.** It settles the
following.

- The thread set and the responsibility of each thread
- The wait set, the order inside one loop iteration, timers
- State ownership and queues
- The shutdown order

`architecture.md` 3.2 Concurrency Model is a summary that points here.

| In conflict | Wins |
|-------------|------|
| Thread set, wait and loop order, state ownership, shutdown order | this document |
| Tunnel wire format, session state, protocol timer values | `protocol.md` |
| Control plane operations and encoding, control request time limits | [`control_plane.md`](control_plane.md) |
| Module decomposition, data plane path, records and logs | `architecture.md` |
| Requirements and success criteria | `spec.md` |

If an implementation needs a value this document does not have, fix this document first instead
of deciding it in code.

---

## 1. Threads

**All code that touches tunnel state runs on one thread only.** Instead of sharing under a
lock, we do not share.

The work is not split into four threads (`[main]` / `[net_rx]` / `[tun_rx]` / `[timer]`).
There are two reasons.

- Four threads would modify session state and the send `sequence` without synchronization
- Telemetry upload would share the timer thread, so **a failure of the upload target** stops
  keepalive. That one violates NFR-3 at the design stage

| Thread | Responsibility | Shared state |
|--------|------|-----------|
| `[loop]` | UDP receive, Wintun receive, console commands, timers, session state, routing, all sending | **No tunnel state.** Shares only one end of four queues (telemetry, console, control request, control response) and the shutdown/cleanup events. The GUI build has one more, the screen queue |
| `[telemetry]` | Consume the metric queue, upload to the telemetry service. Phase 9 onward. Absent when telemetry is off ([`architecture.md`](architecture.md) 3.5 Startup Input) | One queue |
| `[console]` | Read standard input. Present only in the console build | One command queue |
| `[control]` | Control plane TCP calls, DNS resolution. Phase 3 onward | One request queue and one response queue (chapter 8 The `[control]` Thread) |
| `[gui]` | Qt event loop, the window, human actions. Present only in the GUI build | One command queue and one screen queue, the shutdown/cleanup events |

**In the console build, `[loop]` is the process main thread.** In the GUI build `[gui]` is the main thread and `[loop]` is a worker
thread started by `[gui]`. The rest exist only when that phase has their work. The decision is
[ADR 0034](decisions/0034-decisions-before-phase-8.md).

> **Why.** Qt runs its event loop on the thread that created the window. If window messages were mixed into the `[loop]` wait, Windows'
> modal loop would hold that thread while the window is dragged or resized, and keepalive would stop.

| Span | Threads |
|------|---------|
| Phase 1~2 | `[loop]`, `[console]` |
| Phase 3~5 | `[loop]`, `[console]`, `[control]` |
| Phase 6~8 | `[loop]`, `[console]`, `[control]` |
| Phase 9 onward | `[loop]`, `[console]`, `[control]`, `[telemetry]` |

- `[console]` exists only in the console build. `[loop]` cannot block on standard input, so a
  separate thread reads it and pushes to a queue. The table above is the console build's composition
  - It stays after Phase 6 because it has to accept the lobby commands ([`architecture.md`](architecture.md) 3.5 Startup Inputs)
- `[gui]` exists only in the GUI build, and that build has no `[console]`. The GUI build's composition is `[gui]`, `[loop]`, `[control]`
  from Phase 8, and `[telemetry]` joins from Phase 9
  - `[gui]` takes the place of `[console]`. It turns window actions into the same command lines as the console, pushes them to the same
    command queue, and signals the same event. [`architecture.md`](architecture.md) 3.5 Startup Inputs owns which action is which command
  - **The rest of startup all runs on the `[loop]` worker thread.** Opening the log and record files, waiting for the control server name
    to resolve (`[control]` resolves it), resolving the STUN server names, preparing the adapter and cleaning up leftovers, binding the
    socket, the loop, and the cleanup of chapter 7 Shutdown. Meanwhile `[gui]` draws the window. Name resolution and adapter preparation block for several seconds each
- `[telemetry]` comes late because the place to upload to appears then. The telemetry service
  and the upload thread are deliverables of the same phase ([`roadmap.md`](roadmap.md))
- When the adapter arrives in Phase 6, the Wintun read event joins the `[loop]` wait set
  directly, so the thread count does not grow

---

## 2. Waiting

```text
WaitForMultipleObjects(n, handles, FALSE, timeout_ms)
```

| Rank | Handle | Creation | Valid range |
|------|------|------|-----------|
| 0 | Shutdown event | `CreateEvent` (manual reset) | Always |
| 1 | UDP socket event | `WSACreateEvent` + `WSAEventSelect(sock, ev, FD_READ)` | Always |
| 2 | Wintun read event | `WintunGetReadWaitEvent(session)` | Phase 6 onward. Absent when started with `--no-adapter` |
| 3 | Console command event | `CreateEvent` (auto reset). Signaled by `[console]`, or by `[gui]` in the GUI build | Always |
| 4 | Control response event | `CreateEvent` (auto reset). Signaled by `[control]` after pushing to the response queue | Phase 3 onward |

**The numbers above are logical ranks, not array indices.** `WaitForMultipleObjects`
requires an array densely filled with valid handles. Putting `NULL` in an empty slot produces
`WAIT_FAILED`. Whenever the composition changes, gather only the live handles into a dense
array and keep a separate mapping from logical source to actual index.

| Range | Array length | Handles joining and leaving |
|------|:---:|-----|
| Phase 1~2 | 3 | |
| Phase 3~5 | 4 | the control response event joins |
| Phase 6 onward | 5 | the Wintun event joins. 4 with `--no-adapter`. The GUI build is also 5. `[gui]` signals the command event |

`timeout_ms` is computed as below. **Do not subtract first.**

> **Why.** `GetTickCount64()` is unsigned, so when the deadline has already passed the
> subtraction underflows to a huge value, and narrowing to `DWORD` can land on `0xFFFFFFFF`,
> which is `INFINITE`. Then the loop never wakes.

```text
next_timeout:
    if no pending timers:     return INFINITE
    t = now()                              # read once
    d = next_deadline()
    if d <= t:                return 0
    return (DWORD) min(d - t, INFINITE - 1)
```

Do not call `now()` twice.

> **Why.** If the clock passes `d` between the comparison and the subtraction, it underflows,
> the timeout becomes about 49.7 days, and the loop effectively stops.

`WSAPoll` is not used because the Wintun read wait is a Win32 event handle, not a socket. To
mix sockets and event handles in one wait, it has to be `WaitForMultipleObjects`.
`WSAEventSelect` automatically switches the socket to non-blocking mode, so
`ioctlsocket(FIONBIO)` is not called separately.

**The basis for this choice exists only inside Windows.** `epoll` and `kqueue` do not have the problem
of mixing sockets and event handles in one wait at all. So on a move to another OS the wait primitive of
this chapter is not a place to fix but a place to rewrite
([ADR 0010](decisions/0010-platform-porting-seams.md) seam 2). The order and the budget of One Loop
Iteration below hold in that place too.

**Waiting in the Linux console client** ([ADR 0035](decisions/0035-linux-console-client.md)). The ranks, the dense array, and `next_timeout`
above stay the same. Only the primitives differ.

| Windows | Linux |
|---------|-------|
| `WaitForMultipleObjects` | `poll`. If several are ready, it returns the one with the lowest index |
| Event (`CreateEvent`) | A pair of non-blocking pipes. Signalling writes 1 byte to the write end. If the pipe is full and the write fails, the event is taken as already signalled |
| Auto reset | The pipe is drained when the wait returns that event. Several signals in between are merged into one |
| Manual reset | Not drained. It stays signalled |
| UDP socket event | Wait on the socket itself. It is ready while there is something left to read |
| Wintun read event | Wait on the file descriptor of the TUN device |
| Empty array, more than 64, invalid handle | Fails without waiting. If even one descriptor is invalid (`POLLNVAL`), the whole wait fails |

---

## 3. One Loop Iteration

```text
busy = false
loop:
    r = WaitForMultipleObjects(n, handles, FALSE, busy ? 0 : next_timeout())

    if r == WAIT_FAILED:                      # unrecoverable
        log, then shutdown(); break           # goes through the same cleanup as the normal path
    if r == WAIT_OBJECT_0 + idx(SHUTDOWN):
        shutdown(); break

    WSAEnumNetworkEvents(sock, udp_ev, &ne)   # resets the socket event. Required
    u = drain_udp(MAX_DRAIN)                  # do not branch on r
    w = drain_wintun(MAX_DRAIN)
    if w == RESTART:
        recreate adapter session -> on failure shutdown(); break
        on success rebuild the array and index mapping from live handles
    drain_console()
    drain_control()                           # chapter 8. Phase 3 onward
    run_expired_timers(now())
    busy = (u == BUDGET) or (w == BUDGET)
```

`WAIT_FAILED` also goes through `shutdown()`. Exiting directly here skips the `CLOSE` send and
adapter cleanup, so the peer holds a dead session for 50 seconds and the adapter and route are
left behind. **Abnormal exit is exactly the case that needs cleanup.**

**Always call `WSAEnumNetworkEvents`.** This one call handles both the event reset and the
network event query.

> **Why.** The event created by `WSAEventSelect` is manual reset, and `recvfrom` only re-arms
> the `FD_READ` notification; it does not reset an already signaled event object. If this call
> is missed, the event stays signaled after the first datagram, `WaitForMultipleObjects`
> returns immediately every time, and the loop spins burning CPU.

**Do not branch on `r`.** Draining both every iteration makes the index order irrelevant, and
the cost when empty is one `WSAEWOULDBLOCK` and one `ERROR_NO_MORE_ITEMS`.

> **Why.** With `bWaitAll = FALSE`, `WaitForMultipleObjects` returns only the lowest index
> among the signaled handles. Branching on the return value starves the Wintun event placed
> after the UDP event while the UDP event keeps being signaled. That is exactly the situation
> under heavy game traffic.

**Both drains have a budget.** `MAX_DRAIN` is 64 per source per iteration. At 1472 bytes that
is 94KB, and parsing plus send cost is under 1ms, negligible against the shortest timer (200ms
`HELLO` retransmission). When a drain stops at the budget, `busy` becomes true and the next
wait returns immediately with timeout 0. The remaining data is processed in the next
iteration, and **the timers run once in between.**

> **Why.** If they run until empty with no budget, then when the arrival rate exceeds the
> processing rate `drain_udp` never returns and the timers never run. Keepalive and `HELLO`
> retransmission stop, and the "receive first, timers after" order set just above turns into
> "timers never run".

```text
drain_udp(budget) -> {EMPTY, BUDGET}:
    repeat budget times:
        n = recvfrom(sock, buf, MAX_DATAGRAM + 1, &src)   # buffer is 1473 bytes
        if n < 0:
            e = WSAGetLastError()
            if e == WSAEWOULDBLOCK:  return EMPTY      # source is empty
            if e == WSAEMSGSIZE:                       # even 1473 bytes was not enough
                drop_oversize_datagram++; continue     # the datagram is already consumed
            rx_err_recv++; return EMPTY                # the socket stays in use
        if n > MAX_DATAGRAM:                           # exactly 1473 bytes arrived
            drop_oversize_datagram++; continue
        classify(buf, n, src)                          # protocol.md chapter 7
    return BUDGET                                      # budget exhausted. More remains
```

**Do not stop draining on an oversize datagram.** A datagram over `MAX_DATAGRAM` (1472) has
already left the socket queue by the time it is returned. Doing `return EMPTY` there ends that
iteration's drain after one item, so mixing in oversize datagrams alone would defeat batching.
Drop it and keep draining. For other errors the cause is unknown, so end that iteration.

**Bytes and datagrams sent and received are counted.** When `sendto` succeeds, the bytes sent are added
to `tx_bytes` and 1 to `tx_datagrams`. When `recvfrom` succeeds, the bytes returned are added to `rx_bytes`
and 1 to `rx_datagrams`. The bytes are the UDP payload including the tunnel header. Packet type and peer
are not distinguished, and STUN is counted too. An oversize datagram is counted as the 1473 bytes
`recvfrom` returned. A receive that failed with `WSAEMSGSIZE` has no returned value, so it is not counted.
All four live only in the process table. The capture comparison of `roadmap.md` Phase 7 uses these values.

**Every other receive error is counted by `rx_err_recv`.** With only a log line (`socket.error` of
`architecture.md` chapter 9), why that iteration ended early would not be left in a full counter dump.
It is the pair of `tx_err_send` on the send side. It is not split per error code. The code is carried by
the log.

**The receive buffer is `MAX_DATAGRAM + 1` (1473) bytes.** One byte larger, the decision
becomes the length comparison `n > MAX_DATAGRAM`, and a test can send 1473 bytes to reproduce
this path deterministically. If the buffer is sized to `MAX_DATAGRAM`, an oversize packet can
be detected only through the error code `WSAEMSGSIZE`, and that decision depends on Winsock's
truncation behavior.

**Still, the `WSAEMSGSIZE` branch is not removed.** Datagrams over 1473 bytes still come up as
that error. The two places are the same event, so they share the same counter.

`FD_READ` is level-triggered in nature. If data remains after `recvfrom`, the event is signaled
again, so reading one per iteration would not lose datagrams. **The reason for draining is
cost, not correctness.** Round-tripping the wait and `WSAEnumNetworkEvents` for every datagram
multiplies the wakeups by the number of received packets and delays timer processing by as
much. The correctness requirement is the `WSAEnumNetworkEvents` call above; draining is a
batching policy layered on top.

```text
drain_wintun(budget) -> {EMPTY, BUDGET, RESTART}:
    if session == NULL:  return EMPTY                  # No adapter. Phase 1~5 and --no-adapter
    repeat budget times:
        p = WintunReceivePacket(session, &size)
        if p == NULL:
            e = GetLastError()
            ERROR_NO_MORE_ITEMS -> return EMPTY         # ring is empty. Normal
            ERROR_HANDLE_EOF    -> signal shutdown event, then return EMPTY
            ERROR_INVALID_DATA  -> return RESTART       # ring corrupted. See below
            otherwise           -> rx_err_adapter++; return EMPTY
        guard = WintunReleaseReceivePacket(session, p) on scope exit
        route_and_send(p, size)
    return BUDGET
```

**Other receive errors are counted as `rx_err_adapter`.** It is the counterpart of `rx_err_recv` in
`drain_udp`. The log carries the error code.

**`route_and_send` counts a read packet as `adapter_rx` and hands it to [`protocol.md`](protocol.md) 8.5
Transmit-Side Validation.** If it passes, the picked session sends it as `DATA`.

**The test build's ICMP responder (`roadmap.md` Phase 6 verification) answers only destinations outside
the routing range.** Those are echo requests whose destination is inside `10.100.0.0/24` with a last octet
greater than `MAX_PEERS` and less than 255. A packet the responder answered does not go to
`route_and_send`. Every other packet goes to `route_and_send` in both builds.

> **Why.** Answering without looking at the destination would let the test build answer its own `ping`
> to the peer's virtual IP and pass without going through the tunnel. The rationale and the rejected
> alternatives are [ADR 0029](decisions/0029-decisions-before-phase-7.md).

`WintunReleaseReceivePacket` is **attached as a scope guard.** If it is placed after
`route_and_send` in call order, an early return or exception inside leaks the ring packet. Each
miss permanently shrinks the ring buffer by that much, and eventually receiving stops.

`RESTART` is handled by `[loop]`. A corrupted ring requires a new session, and **a new session
gives a new read event handle.** Therefore session recreation and wait array rebuild are one
unit. Restarting inside `drain_wintun` leaves the caller waiting on the handle it just
invalidated.

If recreation fails, go to `shutdown()` instead of continuing without the adapter. The array is
rebuilt densely, so the Wintun handle simply drops out and the wait itself keeps working. That
is what makes it more dangerous. **The tunnel is dead but pretends to be alive.** The session
stays `CONNECTED` and keepalives keep going out, but not one game packet flows.

**Inject failure is a drop.** Once `DATA` passes [`protocol.md`](protocol.md) 8.4 DATA Inner
Validation, `WintunAllocateSendPacket` reserves a slot in the send ring and `WintunSendPacket`
places it. Allocation failing because the send ring has no room is not a fault; it happens
normally under high load. Drop that packet and increment `drop_inject_ring_full`. Any other
allocation failure is also dropped and increments `drop_inject_error`.

```text
inject(p, n):                                      # p is the inner IPv4 packet that passed 8.4
    buf = WintunAllocateSendPacket(session, n)
    if buf == NULL:
        e = GetLastError()
        ERROR_BUFFER_OVERFLOW -> drop_inject_ring_full++   # the ring is full
        otherwise             -> drop_inject_error++       # includes ERROR_HANDLE_EOF
        return                                     # drop. Do not retry
    memcpy(buf, p, n)
    WintunSendPacket(session, buf)                 # no return value
```

**Failure comes only from allocation.** This is what Wintun 0.14.1's `wintun.h` and its
implementation (`api/session.c`) show.

- `WintunAllocateSendPacket` returns `NULL` on failure and the cause is read with `GetLastError`.
  The header lists two causes, `ERROR_BUFFER_OVERFLOW` (the ring is full) and `ERROR_HANDLE_EOF`
  (the adapter is terminating), and the implementation produces only those two. The header only
  says "Possible errors include", so any other value is taken as `drop_inject_error`
- `WintunSendPacket` has no return value. A failure cannot be seen there
- The implementation does not check that `PacketSize` is at most `WINTUN_MAX_IP_PACKET_SIZE`. That
  is the caller's duty. `n` is an inner packet that fit inside `MAX_DATAGRAM`, so it is below this
  limit

**`ERROR_HANDLE_EOF` on the inject side does not signal shutdown.** It only drops the packet and
increments `drop_inject_error`. Handling adapter termination belongs to one place, the
`ERROR_HANDLE_EOF` branch of `drain_wintun`. Whether the receive side sees that value in the same
iteration has not been checked.

**Do not retry.**

> **Why.** This thread is also responsible for the timers and both receive paths, so waiting
> for a slot stops keepalive and `HELLO` retransmission in the meantime. When consumption has
> fallen far enough behind to fill the ring, retrying on the spot blocks at the same place
> again.

The cost of dropping is one inner packet. **Whether that cost is recovered depends on the inner
protocol.** If the inner protocol is TCP, retransmission fills the gap, so it is a delay (the
Minecraft path in [`architecture.md`](architecture.md) chapter 4 Data Plane Path is that case);
if it is an unreliable protocol like UDP, that packet is lost for good. The tunnel does not
distinguish the inner protocol (NFR-2), so this is not written as "always just a delay".

**Inject failure has four behavior contracts.** When inject fails, drop that packet, increment
the counter for its cause, do not retry, and do not stop the loop. All four are independent of the
cause.

**Where a `DATA` that passed 8.4 DATA Inner Validation goes is also decided here.** In a run without
the adapter (`--no-adapter`), the next step that section points to with "just before Wintun injection" is empty.

| Run | `DATA` that passed 8.4 |
|------|------------------|
| Adapter present, both builds | the injection path above |
| No adapter, test build | handed to the **payload hook**. The hook is a single function that takes the extracted payload bytes and length as they are, and the `data.rx` used by the M-5 comparison and the echo responder of [`roadmap.md`](roadmap.md) Phase 4 attach at that point |
| No adapter, product build | dropped, and `drop_no_sink` is incremented |

**The hook is not written as a test-only path.** It has to hang at the same point after 8.1~8.4
validation so that the test exercises the real receive path. This is the same reason
`protocol.md` chapter 7 Receive Classification pins the receive entry point to one place with
the source hygiene test, and this is the symmetric exit. `drop_no_sink` is a diagnosis in
itself, because a non-zero value in a product build means the design has drifted.

**The hook slot lives in core.** With the adapter, both builds attach injection to the slot. Without the
adapter, the product build leaves the slot empty. The `data.rx` line of the M-5 comparison and the echo
responder are compiled only under the test-build CMake option. The slot itself is not split by test build
because the same place leads to the injection path above.

`drain_console` drains the command lines that `[console]` pushed to the queue. The event is auto
reset, so no separate reset call is needed. In the console build it stays after Phase 6 (chapter 1
Threads).

**The `quit` command signals the shutdown event.** It does not call `shutdown()` directly. That
way `[telemetry]` and `[control]` wake on the same signal, and the next iteration's wait returns
from the shutdown handle and follows the order of chapter 7 Shutdown exactly. The "if not done yet"
in chapter 7 (1) is this path.

**Send backlog created by the console counts toward `busy`.** `send <n>` (Phase 4~5) is not pushed
out in one iteration but split the same way as `MAX_DRAIN`, so an iteration with backlog left must
have `busy = true` for the next wait to return immediately with timeout 0. Otherwise the remaining
sends stretch out by one timer interval each.

`drain_control` drains the results that `[control]` pushed to the response queue and applies
them to session state (chapter 8 The `[control]` Thread). Both queues are small and requests arrive
at human speed, so neither has a budget.

The Wintun documentation recommends spinning briefly on `ERROR_NO_MORE_ITEMS` under high load
before waiting on the event. **We do not spin.** This loop is also responsible for the timers,
so spinning delays keepalive and `HELLO` retransmission by that much. Spinning is a throughput
optimization and our goal is latency (NFR-1). If Phase 7 measurements show receive as the
bottleneck, revisit it then.

**Adapter reads are counted by `adapter_rx`.** It goes up every time `WintunReceivePacket`
returns one packet. This is the value that the Phase 6 verification reads as the "adapter read
counter" (`roadmap.md`). The injection side does not count successes. Only failures are counted,
by `drop_inject_ring_full` and `drop_inject_error`.

**The counters in this section are at a different layer from the counters in `protocol.md`.**
`drop_oversize_datagram`, `drop_inject_ring_full`, `drop_inject_error`, `drop_no_sink`, `adapter_rx`,
`rx_err_adapter`, `tx_bytes`, `rx_bytes`, `tx_datagrams`, and `rx_datagrams` count results
returned by the socket and adapter APIs, so this document defines them. The `drop_*` counters in
`protocol.md` chapter 7 Receive Classification and chapter 8 Receive Validation Pipeline belong
to wire classification and the validation pipeline. Do not mix the two sources when making a
list.


---

## 4. Timers

- The monotonic clock is `GetTickCount64()`. It is a 64-bit millisecond value, so there is
  effectively no wraparound (about 580 million years). Only RTT measurement uses
  `QueryPerformanceCounter`, and **values from the two clocks are never compared with each
  other.**
- Linux uses `CLOCK_BOOTTIME` for the millisecond clock and `CLOCK_MONOTONIC` for the RTT clock. The
  millisecond clock is not `CLOCK_MONOTONIC` so that, like `GetTickCount64()`, time spent in sleep also
  passes. The idle timeout does not stall across a sleep
- The timer set is small. The table in [`protocol.md`](protocol.md) chapter 11 Timers has no more
  than twenty kinds, and the cap on the number of sessions one process holds is a single digit
  (`protocol.md` 8.5 Transmit-Side Validation). Adding the sessions kept in a terminal state
  (`protocol.md` 5.6 `CLOSE`, at most `MAX_PEERS - 1`) still keeps it at twenty or below. The number of live deadlines does not exceed the
  product of the two. Every iteration does a linear scan for the earliest deadline. No timer wheel
  is needed.
  - The "expiry value" table in the same chapter (discard list, nonce, probe, `pending_pings`)
    holds **a lifetime attached to each item**, not a session timer, so it is checked while
    walking those items
  - The telemetry interval (`TELEMETRY_INTERVAL_S`) is one session timer outside the table in `protocol.md` chapter 11. It sends
    nothing on the wire. Its value and start time are in [`architecture.md`](architecture.md) chapter 9 Telemetry Upload
  - That timer is set and removed in this timer set, one per session, by the attempt runner, not by the session object. Its name is
    `telemetry.interval.<peer_id>`. When the expiry is processed, the next `TELEMETRY_INTERVAL_S` is set again
- `protocol.md` chapter 11 Timers defines the deadline comparison as `deadline <= now` and defines
  priority by dequeue time. Receive events dequeued in the same iteration are processed before
  that iteration's timers. **This loop order, drain receives first and run timers after, is the
  implementation of that rule.**
  - That inequality has to be the same as the one in `next_timeout` of chapter 2 Waiting. The
    reason is in `protocol.md` chapter 11
  - The reason it is not arrival time is the drain budget, and the rationale is in
    `protocol.md` chapter 11


---

## 5. State Ownership

All of the following is owned solely by `[loop]`. No mutex and no atomic variable. None is needed.

- The session state machine, `session_epoch`, the send `sequence`, the replay-prevention
  bitmap, `peer_endpoint`, the last receive time, the candidate list, `pending_pings`, and all
  drop counters
- **The join's key pair and the session's pair keys** ([`protocol.md`](protocol.md) 4.6 Keys and Sealing). `[loop]` seals
  in the session's send path and opens in 8.1 common check 8. The request body `[control]` sends carries only the public key
- **The local record file handle and its writes**
  ([`architecture.md`](architecture.md) chapter 9 Telemetry and Records)
- **Local candidates and the own-subnet set** ([`protocol.md`](protocol.md) 10.1 Candidate Collection and
  Hygiene). `[loop]` reads the interfaces just before sending `register_candidate` and builds them. The two
  users of that set (chapter 7 source hygiene and hygiene of received candidates) are also `[loop]`. So
  nothing needs to be handed over
  - Reading the interfaces is a synchronous OS call. On this development machine, 20 measurements gave a
    median of 2.1ms and a maximum of 4.8ms. It runs once per attempt, so it is not moved to `[control]`.
    It is two orders of magnitude smaller than the shortest timer (200ms)
- **Setting up and tearing down the adapter session and the virtual IP address**
  ([`architecture.md`](architecture.md) chapter 7 Adapter lifetime). Setting the address is a
  synchronous IP Helper call made once per room. DAD is turned off, so waiting for `Preferred`
  takes almost no time ([`windows-prereq.md`](windows-prereq.md) 9)
- Values received from the control plane such as `room_id`, `peer_id`, `peer_token`, and the
  remote peer info. `[control]` only passes those values through the response queue; it does
  not hold them as its own state. The one exception is the resolved server address noted in
  chapter 8 The `[control]` Thread

**The send `sequence` increment happens only in `[loop]`.** `DATA` and `KEEPALIVE` share the
same counter, so incrementing from two threads sends out two packets with the same number. The
receiver's duplicate suppression ([`protocol.md`](protocol.md) 4.5 Duplicate Suppression and
Loss Accounting) correctly drops the later one. It is a forged duplicate we made ourselves.

No struct gets a "thread safe" comment. Single ownership is the only rule, and the moment one exception is allowed the rule is gone.

---

## 6. Telemetry Isolation

`[telemetry]` is a separate thread for **isolation**, not parallelism.

- `[loop]` pushes records into a fixed-size SPSC ring buffer. With exactly one producer and one
  consumer, it is implemented **without a lock** using only atomic head/tail
- When full, the new record is dropped and `telemetry_queue_dropped` is incremented. No
  waiting, no failure report
- `[telemetry]` drains the queue and uploads to the telemetry service. Whether the upload
  blocks or fails is irrelevant to `[loop]`
- Telemetry uses **its own TCP socket to the telemetry service.** It is not shared with the
  control plane socket. The single-socket constraint in [`protocol.md`](protocol.md) chapter 6
  Socket Ownership applies only to the UDP data plane
- `[telemetry]` sends each record over its own connection. Before sending, it resolves the service address on this thread. Even if
  resolution is synchronous, it does not block `[loop]`. If resolution fails, that record is an upload failure
- **There is not a single lock in the data plane.**

**The ring holds 256 entries.** The basis is the production rate of records. There is one record per attempt at
establishment and one at end, and one per interval per `CONNECTED` session ([`architecture.md`](architecture.md) chapter 9
Telemetry Upload). The cap on the number of sessions is a single digit, so normally it is fewer than ten records per minute. At
that rate 256 slots hold tens of minutes' worth, which covers a span where uploads hit the socket timeout (chapter 7 Shutdown)
again and again and consumption falls behind.

**Bursts are not covered by this size.** Test-driven consecutive connection attempts can produce several establishment
records in the same second, and then it fills faster. Then new records are dropped. That is the intended behavior.

> **Why.** Metrics are a thing that tolerates loss, and raising the size to cover bursts only
> holds stale metrics longer during an outage.

**The console command queue holds 16 lines and uses the same policy.** When full, the new line
is dropped and `console_queue_dropped` is incremented. The producer is `[console]` and the
consumer is `[loop]`, one each, so no lock is needed here either.

- **Two counters are exceptions to the sole-ownership rule of chapter 5 State Ownership: this one and `telemetry_upload_failed`.**
  - `console_queue_dropped`: the side that drops is the producer `[console]`, so that thread increments it
  - `telemetry_upload_failed`: `[telemetry]`, which does the upload, increments it ([`architecture.md`](architecture.md) 6.3)
  - Each is one atomic variable and `[loop]` only reads it (the `counter` event in `architecture.md` chapter 9). Every other drop counter is
    incremented by `[loop]`
- **The two queues do not share one counter name.** Without names, Phase 1 verification cannot
  say what it is looking at

> **Why 16 lines.** A situation where 16 lines of human-typed commands back up means `[loop]`
> is already blocked, and a bigger queue would not get processed then.

Dropping the oldest is better for metric quality, but that requires the producer to move the
consumer's tail, which needs a lock. **We do not bring a lock into `[loop]` to save one more
metric.** Even with a mutex the critical section is short and would rarely block in practice,
but "rarely" is not a guarantee. If the consumer is descheduled while holding the lock,
`[loop]` stalls for that long.

The Phase 5 "server down for 10 minutes" test (NFR-3) cannot pass without this isolation. In
the 4-thread design, a TCP upload to an unresponsive **telemetry service** blocks the timer
thread for tens of seconds, keepalive does not go out in the meantime, and the NAT mapping
expires. A remote service outage tears down the tunnel.

**Even with the services split in two, this isolation is still needed.** The split only keeps a
telemetry outage from blocking the control plane; inside the client, only thread isolation
stops the upload from blocking `[loop]`.

**The GUI build's command queue is the same queue.** The producer is `[gui]` instead of `[console]`.

**The screen queue exists only in the GUI build.** It is the same kind of ring, with `[loop]` as producer and `[gui]` as consumer. One entry is the whole state the window shows.
It holds whether it is in the lobby, the role, whether a control request is outstanding, whether a player waits for the host to accept, the name, the room code, the own virtual IP, the member list, for a host the join requests (for each the name and the approval window deadline) and the lock state, the last failure line and its number, and the preparation and shutdown stage.

- The queue has 4 slots. `[loop]` uses at most 2 of them and leaves the other 2 for the final state after the loop ends (shutting down, finished, or failed). Once the
  loop ends, there is no later iteration to push again
- `[loop]` pushes the first entry before it enters the loop, and after that pushes a new entry only on an iteration where the state changed. The lobby has no timer, so the first
  iteration does not come until the next event
- **The last state is not dropped even when the queue is full.** `[loop]` holds the entry it could not push and pushes it again on the next iteration. If the state changes again in the meantime, the held
  entry is replaced with the new one. `[loop]` does not wait. If it holds an entry, it runs one more iteration after `GUI_POLL_MS`
- Each time `[gui]` reads, it drains the queue and draws only the last entry. A failure line is shown anew only when its number changed
- The seconds left in an approval window travel in the entry as a deadline. `[gui]` counts them on each read with the same monotonic clock as `[loop]`. `[loop]` pushes no new entry as the seconds go down
- `[loop]` does not wake `[gui]`. `[gui]` reads the queue with a timer every `GUI_POLL_MS` (100ms)

> **Why not wake it.** A Qt queued call takes the lock of the receiving thread's event queue. That would bring a lock into `[loop]`. 100ms is not noticeable on a screen a
> human watches, and the T-7 decision deadline is in seconds.

> **Why the whole state.** If events were carried one by one, losing just one would leave the screen wrong from then on. Carrying the whole state means that even if an intermediate entry is lost, the last
> entry corrects the screen. The failure line is also put in the state so it is not lost.

---

## 7. Shutdown

- `[telemetry]` wakes every second with `WaitForSingleObject(shutdown_ev, 1000)` and drains the
  queue. The event is not signaled on every push. The shutdown event is manual reset, so
  signaling it wakes this wait as well, immediately.
- `[telemetry]` puts a 1.5-second time limit on the upload socket's connect and sets `SO_SNDTIMEO` / `SO_RCVTIMEO` to 1.5 seconds on the socket.
  It checks the shutdown event between uploads.
- **When `[telemetry]` sees the shutdown event, it does not end right away.** It waits for the (7) cleanup-complete event
  below. That is when it becomes certain that (3) has put in the last records. After that it drains what is left in the queue,
  sends the records one by one, and ends. How much it sends is cut off by the (8) join bound.

**1.5 seconds does not bring the total time of one upload under 2 seconds.** The three time limits
are per operation, so if connect, send, and receive each hit theirs once the sum is 4.5 seconds, and a send split into several parts can take longer because each part can hit the limit. The name resolution before them (chapter 6) has no time limit. So what
keeps the join bound is not this value but the `_exit` below. The reason for 1.5 seconds is
**to finish the common case fast**, and going larger loses even that effect.

`SetConsoleCtrlHandler` signals the shutdown event. **The handler never touches state owned by
`[loop]`.** It runs in a different thread context.

**The return timing differs by control signal type.**

| Signal | Handler |
|------|--------|
| `CTRL_C_EVENT`, `CTRL_BREAK_EVENT` | signal the event and return `TRUE` immediately |
| `CTRL_CLOSE_EVENT`, `CTRL_LOGOFF_EVENT`, `CTRL_SHUTDOWN_EVENT` | signal the shutdown event, then wait for the cleanup-complete event up to inside the OS grace period (3 seconds) before returning |

**The Linux console client receives signals** ([ADR 0035](decisions/0035-linux-console-client.md)). The four signals below are blocked on every
thread, and a dedicated thread receives them with `sigwaitinfo` and handles them as the row of the table
above. Nothing waits inside a signal handler. If the thread the signal is delivered to is `[loop]`,
cleanup stalls. `SIGPIPE` is ignored.

| Signal | Row of the table above |
|------|------------|
| `SIGINT` | `CTRL_C_EVENT` |
| `SIGQUIT` | `CTRL_BREAK_EVENT` |
| `SIGHUP` (terminal closed) | `CTRL_CLOSE_EVENT` |
| `SIGTERM` | `CTRL_SHUTDOWN_EVENT` |

On Linux the process does not end when the handler returns. The 3-second wait remains but does no harm. There is no separate signal that corresponds to logoff.

**A control signal not in the table is not handled.** The handler returns `FALSE` and passes it to the
next handler. Hanging shutdown on a signal whose meaning is unknown is worse.

**Failing to install the handler is a startup failure.** The exit code is the same as the startup
failure of [`architecture.md`](architecture.md) 3.5 Startup Inputs. Coming up without it installed means
closing the window ends the process without cleanup, so the shutdown contract of this chapter cannot be
kept.

For the latter three signals, **Windows terminates the process the moment the handler
returns.** Signaling and returning means neither the `CLOSE` send nor the adapter cleanup runs.
Closing the console window is a normal way to exit this program, so this is the main path, not
exception handling.

`[loop]`'s `shutdown()` runs in the order below. `[control]` exists only from Phase 3 onward,
so before that (8) is `[telemetry]` only.

| # | Action |
|---|---------|
| 1 | signal the shutdown event (if not already) |
| 2 | send `CLOSE` once per target session as defined by [`protocol.md`](protocol.md) 5.6 `CLOSE`. That section defines the targets and reason values. The conditions are not restated here |
| 3 | **write the line of each unfinished attempt to the local record file** ([`architecture.md`](architecture.md) chapter 9). A session that had reached `CONNECTED` gets the end line `CLOSED`; an attempt that was still establishing gets the establishment line `ABORTED`. A session already in a terminal state has written that line and does not write it again. For each line written, a record of `architecture.md` chapter 9 Telemetry Upload is put on the queue |
| 4 | **emit all counters as a `counter` event** (`architecture.md` chapter 9) |
| 5 | end the adapter session |
| 6 | clean up the adapter/address/route |
| 7 | **signal the cleanup-complete event** |
| 8 | join `[telemetry]` and `[control]` |

- **A session ending does not end the process.** When a session becomes `FAILED` or
  `CLOSED` (`protocol.md` 9.6 Failure Transitions, 5.6 `CLOSE`), `[loop]` leaves that session's
  record line and counters. The session object stays briefly in its terminal state and is then deleted.
  When it is deleted is decided by `protocol.md` 5.6 `CLOSE`. Whether it goes to the lobby is decided not
  by whether the list is empty but by the triggers in "Lobby" below. The process ends only when the
  shutdown event is signaled.
- **No shutdown marker goes into the queue.** The queue drops new items when full, so if the
  marker is dropped at exactly that moment, `[telemetry]` never sees the shutdown. Shutdown is
  delivered only through the event outside the queue.
- **Cleanup comes before join.** Because of this order, the console handler can return without
  waiting for telemetry, and if the OS kills the process at that point, all that is lost is a
  few metrics.
- The join bound is 2 seconds for both threads combined. Past it, abandon the remaining records
  and the in-flight control request, skip the join, and end immediately with `_exit`. The exit code is 0, the same as a normal exit. The exit code does not carry the result of the attempt. Cleanup
  already finished at (7), so this is safe. **What actually enforces the bound is this `_exit`,
  not the socket timeouts.** The socket timeouts only end the common case cleanly; what keeps
  shutdown from ever being held hostage to telemetry service availability is `_exit`.
- **`[console]` is not joined.** This thread blocks on reading standard input. **This design
  does not use any means to cancel that read from outside.** So joining would stall shutdown
  until the user types one more line. Signal the shutdown event, leave it, and let process exit
  take care of it. `[console]` owns only the command queue and has no external resources to
  clean up, so nothing is lost.
  **On Linux, standard input is read with `read`, not through stdio.** A blocked stdio read keeps
  holding the stdin lock, and process exit (`exit`) waits for that lock, so it does not finish until
  the next input arrives.
- Cleanup of the adapter, virtual IP address, and route, and handling of leftovers after
  abnormal exit, are in [`windows-prereq.md`](windows-prereq.md) section 3.

### Shutdown in the GUI Build

**The GUI build does not install a console control handler.** There is no console, so there is no signal to receive. `[gui]` creates the
shutdown event and the cleanup-complete event before starting the worker thread, so that closing the window during preparation still
triggers shutdown. The `shutdown()` order above is one set with the console build.

| Trigger | What `[gui]` does |
|------|-------------------|
| Closing the window | Does not close the window right away. Signals the shutdown event and shows `Closing...`. Does not block `[gui]`. When the screen queue reports that cleanup finished, it closes the window and joins the worker thread |
| Logoff, system shutdown (`WM_ENDSESSION`) | Signals the shutdown event, then waits for the cleanup-complete event up to the same 3 seconds as the table above before returning. Once it returns, Windows may end the process |

- Adapter preparation and scripts during preparation are not stopped midway. If the window is closed, shutdown follows after that step
  finishes
- If `[loop]` ends without a human closing the window, the same dialog as a startup failure is shown after cleanup finishes, and closing
  it ends the process. This is the case of losing the adapter or `[control]` stopping
- The `_exit` of the join bound above is the same in the GUI build. Cleanup has already finished, so the window disappears on the spot

### Lobby

**The state in which the process belongs to no room.** The process is alive. It leaves the
lobby the moment it accepts a lobby command (`host`, `join`). While that attempt is in progress it
is not in the lobby, even before the room is set up or the join completes. The commands and when
they are accepted are owned by [`architecture.md`](architecture.md) 3.5 Startup Inputs.

There are five triggers for going to the lobby.

| Trigger | Who |
|------|------|
| Started without a role argument | Everyone |
| Received `leave` | Everyone |
| The attempt failed. It goes after emitting the `FAIL` line | Player always. Host only before the room is set up |
| The session with the host ended in `CLOSED` | Player |
| The room ended on the server and all remaining sessions ended too (reached a terminal state). The `FAIL` line was already emitted when it learned the room had ended | Host |

**After setting up the room, the host stays in the room even when the session list is empty.**
There are three triggers for leaving the room. They are `leave`, `quit`, and all remaining sessions
ending after the room has ended on the server. The decision that the room has ended on the server
is owned by the final error rule of [`control_plane.md`](control_plane.md) 4.6. The room is set up when `register_candidate` succeeds
(step 6 of `control_plane.md` 8.4 From Launch to Punch).

> **Why.** The host has no session both right after setting up the room and after the last
> player leaves. Deciding the lobby by the session list would abandon the room at those two
> moments, and the room that late joins and seat reclamation rely on would disappear. The basis is
> [ADR 0011](decisions/0011-lobby-is-room-membership.md).

**When one pair on the host side fails, the host emits a `FAIL` line and stays in the room.** The
other pairs are not affected. That line carries the name of the player in the failed pair. The line format is owned by
[`architecture.md`](architecture.md) 3.5 Startup Inputs.


| What | In the lobby |
|------|--------------|
| UDP socket | **Kept.** It is not bound again ([`protocol.md`](protocol.md) chapter 6 Socket Ownership). If the port changes, the STUN result and the local candidates all go stale |
| Adapter session | **Kept.** Only the address and the route are set again in the next room. Creating the adapter needs administrator rights and takes a few seconds |
| Counters | The process table is not reset. It accumulates per process. A session table goes away with its session object, including the tables of kept sessions deleted on leaving the room. Those tables were already emitted when the session reached a terminal state (`architecture.md` chapter 9) |
| Local record file | Kept open and appended to. It is not reopened per attempt |
| Late packets | They keep arriving because the socket is open. Leaving the room deletes even the sessions kept in a terminal state (`protocol.md` 5.6 `CLOSE`), so they fall to `drop_unknown_peer` (`protocol.md` 8.1 Common Checks) |
| The host's `host_report` | **Stops.** Leaving the room drops the lease (`control_plane.md` 5.1) |

**Do not assert that the mapping survives.** The socket is kept because rebinding changes the
mapping **for certain**, and keeping it does not guarantee that the mapping lives. So an attempt after the lobby also runs
STUN again, in the order of `control_plane.md` 8.4 From Launch to Punch.

**The console vocabulary splits in two.**

| Command | What it does |
|------|---------|
| `leave` | Leave the room. Close all sessions, abort the attempt in progress, then go to the lobby. The process stays |
| `quit` | Signal the shutdown event. It goes through the `shutdown()` order above |

> **Why split the words.** Making one `quit` do different things depending on state forces the
> verification scripts to track which state we are in now. Leaving the meaning of `quit` as it
> is keeps the existing verification alive.

**In the GUI, closing the window is `quit` and the leave-room button is `leave`.** There are
then two sources of the shutdown signal, but both signal the same shutdown event and there is
one `shutdown()`.

---

## 8. The `[control]` Thread

Control plane TCP calls and DNS resolution are not done in `[loop]`. `getaddrinfo` is also a
synchronous call and sits in the same place.

> **Why.** If the control server is dead, a TCP `connect` burns tens of seconds in SYN retries.
> The "control server is down" item of `roadmap.md` Phase 3 verification creates that situation deliberately. If that time passes in `[loop]`,
> `HELLO` retransmission (200ms), keepalive (15s), and response to the shutdown event all stop.
> It is the reason chapter 6 Telemetry Isolation discarded the 4-thread design coming back through
> another door, and a violation of [`spec.md`](spec.md) NFR-3.

**Putting a non-blocking socket into the `[loop]` wait set is not used.** TCP connection, HTTP
parsing, and DNS would all have to be rewritten as state machines, and `getaddrinfo` has no
non-blocking form. One thread is cheap.

| Item | Value |
|------|-----|
| Queues | `[loop]` -> `[control]` request queue, `[control]` -> `[loop]` response queue. Each an SPSC ring of **8 entries**. Same implementation as the ring in chapter 6 Telemetry Isolation, no lock |
| When full | If the request queue is full, `[loop]` drops that request, increments `control_queue_dropped`, and **ends that attempt with `CONTROL_PLANE_EXCHANGE_FAILED`.** Only one request is outstanding at a time (below), so it does not fill on the normal path. If it fills, `[control]` has stalled |
| Outstanding requests | **One at a time.** `[loop]` does not push the next request before receiving the response. `get_peers` polling is "the polling interval ([`protocol.md`](protocol.md) chapter 11) after response received". If the poll timer expires while the previous request is outstanding, that round is skipped |
| Wakeup | `[control]` waits on the shutdown event and the request event (auto reset, signaled by `[loop]`) with `WaitForMultipleObjects`. `[loop]` wakes on the response event (rank 4 in chapter 2 Waiting) |
| Socket | A new TCP socket per request, with TLS on top. Non-blocking `connect` + `select` for the connection time limit, and the TLS handshake within the same deadline. `SO_SNDTIMEO`/`SO_RCVTIMEO` for the send/receive time limits. Values are in [`control_plane.md`](control_plane.md) 8.2 Time Limits |
| DNS | Once at startup. `[control]` holds the resulting single IPv4 address and uses it for all later requests. This is the only state `[control]` has |
| Shutdown | On seeing the shutdown event, close the socket and return without waiting for the response of the in-flight request. In the connect and receive stages it is within 50ms. In the send stage, the per-call send time limit (`control_plane.md` 8.2 Time Limits) can pile up once per call (below). That is fenced by the 2-second join bound and `_exit` in chapter 7 Shutdown |

**When the response queue is full, `[control]` does not drop the response; it waits until a slot frees.** While it waits it
still watches the shutdown event. There is only one outstanding request, so on the normal path it does not fill.

> **Why.** If it dropped the response, the attempt waiting for that response would stall until its deadline. Unlike the request queue,
> nothing on the `[control]` side can end the attempt.

**If a wait in `[control]` fails or the thread ends with an exception, it emits one `ERROR` line and signals
the shutdown event.** It is the same judgement as `WAIT_FAILED` in chapter 3 One Loop Iteration. A process that cannot handle control requests cannot
be used as a lobby either.

**While waiting for connect and receive, it checks the shutdown event every 50ms.** `select` cannot wait on the
event too, so the wait is split into pieces of that length. So the shutdown delay in those stages is within 50ms. Send is
left to `SO_SNDTIMEO`, so this interval does not apply. If a send is split into several calls, the delay piles up by that much, and what fences the end is the join bound and `_exit` of chapter 7 Shutdown.

**If the next request's turn comes while one is outstanding, it is sent right after the response arrives.** The host's `host_report` cycle and
`register_candidate` retries are such cases. Only `get_peers` polling is skipped. Retries are counted by the number of times
actually sent.

- If the attempt that ends because the request queue is full is the `host_report` of the host that set up the room, it is handled like the first row
  of the host error table in `control_plane.md` 4.6 host_report. Emit the `FAIL` line once and stop `host_report`

> **Why `host_report` is not skipped.** If lease renewal slips by one cycle, the room is that much closer to expiry.
> Polling does the same work on the next iteration, so skipping it loses nothing.

**An outstanding request runs to completion even when the attempt ends.** The triggers are both
`leave` and `FAIL`. An example of `FAIL` is a `get_peers` poll response still outstanding when
the deadline hits. The failure of one pair on the host side is not the end of the attempt. The
outstanding `host_report` response at that time is applied as usual. `[control]` handles that
request as usual and pushes it to the response queue. `drain_control` does not apply that
response and discards it. It does not emit the room code standard output line either. If it was
waiting for a retry, it clears that timer.

- **Do not push the next attempt's request before that response arrives.** It is the outstanding
  request rule of the table above as is. `host` and `join` arriving in the meantime are not
  accepted ([`architecture.md`](architecture.md) 3.5 Startup Inputs)
- The bound on the wait is the bound of one request (`control_plane.md` 8.2 Time Limits)

> **Why.** Even without attempt numbers on requests, which attempt a response belongs to is not
> mixed up. There is always one outstanding request, so there is always one response to discard.

**`[control]` neither reads nor writes session state.** It sends what it takes from the request
queue and pushes what it receives to the response queue. Applying responses to session state is
`drain_control`, and that is `[loop]`. Response interpretation (JSON parsing, error
classification) may be done by `[control]`. The result is a value, not shared state. **However, hygiene of
received candidates is done by `[loop]`.** The own-subnet row uses `[loop]`'s own-subnet set (chapter 5 State
Ownership).

**It is not merged with `[telemetry]`.** Telemetry upload tolerates loss and does not return
failure as an attempt result. It leaves only a counter and a log line (`architecture.md` 6.3). A control request needs a response, and its failure is `CONTROL_PLANE_EXCHANGE_FAILED`.
Mixing the two natures in one thread lets a telemetry service outage delay control requests and
eat into the `get_peers` deadline (60s). That would undo, inside the client, the reason the two
services were split (`architecture.md` 3.4 Telemetry Service).
