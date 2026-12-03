# Architecture

**Project:** Direct-First P2P Virtual Network for Multiplayer Games
**Target platform:** Windows 10 / 11 x64 and Ubuntu 24.04 or later x64 console (client, [`spec.md`](spec.md) C-1), Linux/AWS EC2 (control server)

> Korean version: [`../kor/architecture.md`](../kor/architecture.md)

---

## 1. Design Principles

| # | Principle | Meaning |
|---|------|------|
| 1 | Direct-First | Game traffic flows over the direct peer-to-peer path whenever possible. AWS is for coordination only and is not on the data path. |
| 2 | Plane separation | The control plane (Python/AWS) and the data plane (C++/client) operate and are tested independently of each other. |
| 3 | Game-agnostic | No Minecraft-specific logic goes into the tunnel layer. Minecraft is only the validation target. |
| 4 | Observable | Every connection attempt records success/failure and the **failure stage**. |
| 5 | Minimal dependencies | Wintun handles virtual interface access only. STUN, NAT traversal, tunneling, and routing are implemented directly. |
| 6 | Risk first | The most uncertain part (NAT traversal) is validated first. The virtual adapter comes after. |

---

## 2. System Composition

```text
             AWS (1 EC2 instance, 2 processes, separate ports)
   +---------------------------+     +--------------------------+
   | Python Coordination Server|     | Python Telemetry Service |
   |  rooms / peers            |     |  telemetry ingest        |
   |  candidate exchange       |     |  connection results      |
   +-------------+-------------+     +------------+-------------+
                 |                                |
                 +------- Amazon DynamoDB --------+
                 |                                |
      coordination traffic (TCP/JSON)   metric upload (TCP/JSON)
                 |                                |
                 +----------------+---------------+
                                  |
            +---------------------+---------------------+-- ...
    +-------v---------+   +-------v---------+   +-------v---------+
    | Windows Host    |   | Windows Player 1|   | Windows Player 2|
    |  Wintun Adapter |   |  Wintun Adapter |   |  Wintun Adapter |
    |  Router         |   |  Router         |   |  Router         |
    |  Tunnel         |   |  Tunnel         |   |  Tunnel         |
    |  Hole Punch     |   |  Hole Punch     |   |  Hole Punch     |
    |  STUN Client    |   |  STUN Client    |   |  STUN Client    |
    |  Telemetry      |   |  Telemetry      |   |  Telemetry      |
    +-+-+-+-----------+   +--------+--------+   +--------+--------+
      | | |                        |                     |
      | | +==== Direct P2P UDP ====+                     |
      | +================ Direct P2P UDP ================+
      |
    Minecraft Server      Minecraft Client      Minecraft Client
      10.100.0.1:25565      10.100.0.2            10.100.0.3
```

**Only two players are drawn.** [`spec.md`](spec.md) FR-4 owns the member cap and the range
over which tunnels are established.

Even if the control plane dies, **an already established P2P tunnel keeps working.** The
control plane is needed only for session establishment.

**Telemetry collection is not the control plane's job.** It is a separate service with a
separate deployment unit. The two services run as different processes on the same EC2
instance, but there is no dependency in either direction. The boundary contract is owned by
3.4 Telemetry Service.

---

## 3. Components

### 3.1 Client (C++20)

| Module | Responsibility | External dependency |
|------|------|-----------|
| `network/udp_socket` | Winsock2 init/teardown, UDP socket creation, non-blocking send/receive, exposing the event handle ([`concurrency.md`](concurrency.md)) | Winsock2 |
| `network/endpoint` | `IP:Port` value type, parsing, comparison, serialization | None |
| `peer/session` | One attempt with one peer. Takes the peer's identifier, virtual IP and candidate endpoints and does hole punching (simultaneous bidirectional send, retry), handshake, keepalive, the connection state machine, success decision and failure reason classification, and RTT measurement | None |
| `peer/candidates` | Local candidate decision, default route, registration list, own-subnet set (`protocol.md` 10.1). Interface enumeration and route lookup are injected and default to `platform/interfaces` | None |
| `peer/epoch` | `session_epoch` generation, attempt nonces, retired lists (`protocol.md` 4.3, 5.1). The random source is injected and defaults to `platform/random`. Used by `peer/session` | None |
| `tunnel/packet` | Tunnel header serialization/deserialization, corrupt packet validation | None |
| `tunnel/crypto` | Per-join key pair, pair keys, packet sealing and opening ([`protocol.md`](protocol.md) 4.6). Brings in no OS headers | OpenSSL |
| `tunnel/replay` | `sequence` comparison and the acceptance window (`protocol.md` 4.4, 4.5). Used by `tunnel/tunnel` | None |
| `tunnel/tunnel` | Dispatch by packet type, encapsulation/decapsulation, sequence management | None |
| `tunnel/router` | Virtual IP -> peer session mapping, destination decision | None |
| `tunnel/roster_publisher` | The host's `ROSTER` roster, `generation`, and the three send times ([`protocol.md`](protocol.md) 5.7, Chapter 11) | None |
| `tunnel/data_sender` | The console `send`, synthetic inner packets, sending split across rounds ([`roadmap.md`](roadmap.md) Phase 4 Test Harness) | None |
| `testbuild/instrument` | Test-build instrumentation. `data.tx`, `data.rx`, echo responder, the adapter ICMP responder (`roadmap.md` Phase 6 verification). The executable compiles it only in the test build ([ADR 0023](decisions/0023-decisions-before-round-3-h-and-i.md)) | None |
| `adapter` | The adapter's name, GUID and subnet constants and the face the loop sees (read event, read, inject, session restart). A single header | None |
| `platform/tun` | Virtual adapter create/open and packet read/inject (Wintun), virtual IP address and route setup (IP Helper), administrator check, running the subnet conflict and firewall rule scripts. Chapter 7 Adapter lifetime | **Wintun (approved)**, IP Helper |
| `telemetry/telemetry` | Metric collection and the values and body of the telemetry record (6.3) | None |
| `telemetry/uploader` | The `[telemetry]` thread, the telemetry queue, transmission to the telemetry service (`concurrency.md` chapter 6 Telemetry Isolation) | None |
| `ui/main_window` | Window and widgets of the minimum GUI. [`spec.md`](spec.md) FR-15 owns the five actions | Qt |
| `ui/gui_ui` | The `ClientUi` of the GUI build. On the worker thread it puts entries into the screen queue, collects the `ERROR` lines during startup, and signals the cleanup-complete event. It does not use Qt | None |
| `platform/session_end` | Tells whether a window message is a logoff or system shutdown (`WM_ENDSESSION`) (`concurrency.md` chapter 7 Shutdown in the GUI Build) | Win32 |
| `ui/view` | Builds what the window shows from an entry of the screen queue: the member lines, the status line wording, and the rules that enable buttons. It does not use Qt, so the test executable links it ([ADR 0034](decisions/0034-decisions-before-phase-8.md)) | None |
| `loop` | One loop iteration, the wait set, the per-source drain budget, console command handling. `concurrency.md` chapters 2 and 3 own the structure | None |
| `timer` | The periodic timer set and the next wait timeout calculation (`concurrency.md` chapter 4) | None |
| `console` | The line queue of the `[console]` thread and its lifetime (`concurrency.md` chapter 6 Telemetry Isolation also owns that queue policy). Present only in the console build | None |
| `log` | Line format and field encoding of the chapter 9 log output | None |
| `counters` | The table of the chapter 9 `counter` event. The names come from [`protocol.md`](protocol.md), `concurrency.md`, and this document's 6.3 (`telemetry_upload_failed`) and chapter 9 (`record_write_failed`) | None |
| `record` | Line format, file name, attempt numbers, and stopping after a write failure of the chapter 9 local record file. The write and the wall clock are injected and default to `platform/record_file` | None |
| `args` | Startup argument parsing (3.5) | None |
| `hash` | SHA-256. Used by the `wintun.dll` hash check (chapter 7) and by `data.tx` and `data.rx` in the test build (chapter 9) | Windows CNG |
| `network/stun` | STUN message construction and parsing. Includes `XOR-MAPPED-ADDRESS` decoding and holds pure functions only. RFC 5389 is implemented directly ([`protocol.md`](protocol.md) chapter 13 STUN Scope) | None |
| `network/stun_client` | STUN retries and deadlines, server selection and replacement. The clock, socket, random source and name resolution are injected | None |
| `platform/wait` | Monotonic clocks (milliseconds, and microseconds for RTT), event handles, waiting on several handles at once (`concurrency.md` chapters 2 and 4) | Win32 |
| `platform/random` | CSPRNG bytes. Used by the transaction ID and later by epoch and nonce | Win32 |
| `platform/interfaces` | IPv4 interface enumeration (address, netmask, type, status, GUID) and default route lookup. Used by `peer/candidates` | Win32 (IP Helper) |
| `platform/resolve` | Name to IPv4 endpoint. Called once at startup (3.5) | Win32 |
| `platform/console_ctrl` | Receives console control signals, signals the shutdown event and waits for cleanup to finish (`concurrency.md` chapter 7) | Win32 |
| `platform/record_file` | Creates the `records` folder and the record file under the executable folder, and writes one line with one write call. UTC wall clock and PID (chapter 9 Local Record File) | Win32 |
| `control/channel` | The `[control]` thread, the request and response queues, and the DNS resolution done once when the thread starts (`concurrency.md` chapter 8 The `[control]` Thread) | None |
| `control/exchange` | Sends and receives one request over TLS on a new TCP connection. It blocks, so only the `[control]` and `[telemetry]` threads call it | None |
| `control/tls` | TLS 1.3 client and the pin check ([`control_plane.md`](control_plane.md) 3.6 TLS). It only transforms bytes through memory BIOs; `platform/tcp` holds the socket | OpenSSL |
| `control/http` | Request bytes and response checks of the HTTP subset. Pure code ([`control_plane.md`](control_plane.md) 3.3, 3.5) | None |
| `control/json` | The minimal JSON of control plane bodies. Pure code | None |
| `control/ops` | Request bodies and result classification of the five operations (`control_plane.md` chapter 4, 8.3). Pure code | None |
| `control/lobby` | The state machine of the lobby and attempts. Pure code that takes events and returns a list of actions | None |
| `control/runner` | Carries out on `[loop]` the actions that `control/lobby` returned | None |
| `platform/tcp` | One TCP connection for the control plane and telemetry upload. Timeouts on connect, send and receive, and the abort event check (`control_plane.md` 8.2). It knows nothing of TLS | Winsock2 |
| `platform/stdout` | One line of standard output. Writes the `ROOM` and `FAIL` lines of 3.5 | Win32 |

**The external dependency column is for the Windows implementation.** The Linux console client differs only in the sources under `platform/`, and their dependencies are POSIX and Linux kernel APIs. The placement is in chapter 10 Target Structure, and the decision is in [ADR 0035](decisions/0035-linux-console-client.md).

The client is a single process. Thread composition and state ownership are in `concurrency.md`.

The names in the table above are **where the public header sits**, and that name points at the
responsibility. Which OS API fills that responsibility is told by **the directory the source sits
in**, and the two can differ. The header of `network/udp_socket` sits in `network/` while its
implementation sits in `platform/win32/`. **Source files that include OS headers go only under
`client/src/platform/`.** That directory is the place rewritten when porting, and
[ADR 0010](decisions/0010-platform-porting-seams.md) owns the rule and the reasoning behind that
decision. `tools/platformgate/` decides that rule, and **what is in that place right now is
owned by the tree in chapter 10 Repository Structure.**

**`ui/main_window` runs on the GUI thread.** In the GUI build that thread is the process main thread and `[loop]` is a worker thread.
`concurrency.md` chapter 1 Threads owns the thread layout.

**All UDP send/receive shares one local socket, and one receive loop owns that socket
exclusively.** This constraint holds from Phase 2 onward.

> **Why.** If different sockets are used, the NAT maps each to a different public port, so
> the endpoint discovered through STUN does not apply to the tunnel.

Sharing the socket means STUN responses and tunnel packets arrive in the same queue. If the
STUN client calls `recvfrom` directly, the two readers steal each other's packets. The STUN
client only registers requests; responses are delivered to it by the receive loop.
Classification rules and the required socket options (`SO_EXCLUSIVEADDRUSE`,
`SIO_UDP_CONNRESET` off, no `connect()` call) are in [`protocol.md`](protocol.md) chapter 6
Socket Ownership and chapter 7 Receive Classification.

### 3.2 Concurrency Model

**All code that touches tunnel state runs on one thread only (`[loop]`).** The other threads
exist only in the phases that need them. Which threads each build has and which one is the
process main thread are held by [`concurrency.md`](concurrency.md) chapter 1 Threads.

The thread set, the wait set, the order inside one loop iteration, timers, state ownership, the
shutdown order and the `[control]` thread are held by `concurrency.md`.

### 3.3 Control Plane (Python)

**The single source for the control plane is [`control_plane.md`](control_plane.md).**
Operations, encoding, errors, identifiers, room and peer state transitions, DynamoDB table
design, storage contracts, server module structure, and the client-side call contract are all
in that document. This section records only architecture-level facts.

- Uses the Python standard library (`asyncio`, `json`) and the AWS SDK (`boto3`). No web
  framework. **`boto3` is not part of the standard library.** It was approved under
  [`spec.md`](spec.md) NFR-5
- State lives in Amazon DynamoDB, and the server does not hold room/peer state in memory. The
  five storage contracts are owned by `control_plane.md` 6.1 Storage Contracts
  - **Why this was decided and what was rejected** is owned by
    [ADR 0004](decisions/0004-state-store-dynamodb.md)
- So there is no "restart recovery" procedure. Keeping room state across a restart, as
  `spec.md` NFR-3 requires, holds through the storage contracts, not a recovery procedure
- It handles no game traffic, no metrics, and no UDP. The list of what it does not do is in
  `control_plane.md` 1.1 What It Does and Does Not Do


### 3.4 Telemetry Service (Python)

**A separate service, split from the control plane.** It is not a module of the control plane. The decisions in this section belong to [ADR 0039](decisions/0039-decisions-before-phase-9.md).

The modules are in the `telemetry-server/telemetry/` package.

| Module | Responsibility |
|------|------|
| `server.py` | HTTP/JSON ingest endpoint and the input limits below |
| `ingest.py` | Record validation (6.3), room check, DynamoDB storage |
| `metrics.py` | Collecting and sending the CloudWatch metrics below |
| `__main__.py` | Reading the configuration below and startup |

**HTTP parsing, responses, time limits, the accept loop, and the configuration reading rules come from importing the control server's `controlplane` package.** The process and
the deployment are separate. This code sharing is not an inter-service contact point under the separation contracts below. But when that part of `controlplane` changes, the telemetry
service is also retested and redeployed.

The separation has four contracts.

| Contract | Content |
|------|------|
| Split 1 | The control plane does not call the telemetry service |
| Split 2 | The telemetry service does not call the control server process. Whether a room exists is checked by reading the control plane table directly, per "Room Check" below |
| Split 3 | The only contact points between the two services are the identifier namespace and reads of `ROOM` items in the control plane table. `room_id` and `peer_id` are issued by the control plane and telemetry records them as opaque values. Telemetry does not write to the control plane table |
| Split 4 | Even if the telemetry service process stops, control plane operations are not blocked **on the call path**. The contract's scope ends at inter-service calls. Shared resource exhaustion on the same instance is not covered by this contract |

**There is no authentication.** Anyone can send records. The input limits below block; the room check and the analysis filter.

#### Room Check

**If a record that passed the checks has a `room_id`, the service reads that room's `ROOM` item from the control plane table once.** The key is
the one in [`control_plane.md`](control_plane.md) 6.3 Items. Strongly consistent reads are not used. The result is written to the record's `room_known`.

| Case | `room_known` |
|------|--------------|
| The item exists. Even if expired, it exists | `true` |
| The item does not exist | `false` |
| The record has no `room_id` | `null` |
| The read failed | `null` |

**A record is stored even if the check fails.** A failure that ended before a room was set up has no room to check. Rejecting it
would drop failures and inflate the success rate. What is filtered is set by the CloudWatch metrics table below and "What is counted" in
the `tools/tm-analysis` README.

> **Why check on receipt.** Records usually arrive while the room is alive or within a day after it expires. A control plane item is
> deleted only a day after expiry (`control_plane.md` 6.5 TTL). At analysis time the item is already gone.

**This check only sees whether the room exists.** It cannot filter fakes sent by someone who knows a live room code. A genuine record
that arrives after the room item was deleted gets `false`. These are records of sessions that continued more than a day after the room expired.

#### Input Limits

Request format, TLS, and time limits reuse [`control_plane.md`](control_plane.md) 3.3 HTTP Subset, 3.6 TLS, and 3.4 Server-Side Time Limits as is. The
only path is `/v1/report`. Responses and errors use 4.1 Common Envelope of the same document. Error codes are `bad_request`,
`too_large`, `rate_limited`, `internal`, `unavailable`, and the parse errors of 3.3. Other values are in the table below.

| Name | Value | Meaning |
|------|----|----|
| `MAX_HEADER_BYTES` | 2048 | Request line and headers combined |
| `MAX_BODY_BYTES` | 4096 | Body. One record is under 1KB |
| `RATE_LIMIT_BUCKET` | 54 | Tokens per source IP. Each request uses one. Successes count too |
| `RATE_LIMIT_REFILL_PER_MIN` | 54 | Continuous refill. One about every 1.1 seconds |
| `MAX_RATE_ENTRIES` | 4096 | Cap on the source table. Handling when full is the same as `control_plane.md` 6.4 Rate Limit |
| `GLOBAL_RATE_PER_S` | 5 | Requests per second for the whole server. Over it is `unavailable`. Counted by the rules under this table |
| `MAX_INFLIGHT` | 32 | Connections in progress. Over it, the connection is dropped without a response (`control_plane.md` 7.2) |

- The per-source budget is checked at the same point as in the control server: after parsing the request, before reading the store (`control_plane.md` 6.4 Rate Limit)
- The global cap counts only requests that passed parsing and the per-source budget check. It is checked after those, before the record checks and the store
- The global cap is a token bucket. Capacity 5, refilled continuously at 5 per second. A rejected request does not use a token

> **Why these values.** If all ten people are behind one public IP, there are eighteen sessions, normally 18 records a minute, and
> briefly 36 when establishments and ends bunch up. The per-source budget is three times the normal count and 1.5 times the burst. The global cap matches the
> telemetry table's write capacity of 5 WCU.

#### Storage

**One table.** Its name is set by deployment configuration. It is separate from the control plane table.

| Item | Value |
|------|-----|
| Partition key | `pk` (string). `<instance_id>#<attempt>`. The records of one attempt gather in one partition |
| Sort key | `seq` (number). The send sequence number of 6.3 |
| Attributes | The record fields of 6.3, `room_known`, `received_at_ms` (UTC wall-clock milliseconds when the server received it) |
| Write | `PutItem`. Condition `attribute_not_exists(pk)`. No overwrite. If the condition fails it is `bad_request`; any other storage failure is `internal` |
| TTL | None. A person deletes it after the report is submitted |
| Capacity | Provisioned, RCU 5, WCU 5. Together with the control plane table it is within the account's free capacity (`control_plane.md` 7.6) |

> **Why server time.** Client clocks drift per machine. Environments are split by time range (`roadmap.md` Phase 9), so times must
> come from one clock.

#### CloudWatch Metrics

**The service builds ten custom metrics from received records and puts them into CloudWatch.** There are no dimensions. The namespace is `Sangtachi`.
The repository owner builds the dashboard. Ratios are computed with dashboard math expressions. The graphs of `experiments.md` are drawn by `tools/tm-plot`, not the dashboard ([ADR 0042](decisions/0042-experiment-graphs-drawn-by-analysis-tool.md)).

| Metric | Unit | Value put | Records used |
|------|------|---------|-------------|
| `Attempts` | Count | 1 | Player `establish`. Excludes those whose `result` is `ABORTED` |
| `SetupTime` | Milliseconds | `setup_ms` | Player `establish`, `result` is `OK`, `room_known` is `true`. Not added when the value is `null` |
| `StunFailures` | Count | 1 | Player `establish`, `result` is `STUN_DISCOVERY_FAILED` |
| `PunchFailures` | Count | 1 | Player `establish`, `result` is `HOLE_PUNCH_TIMEOUT` or `PEER_HANDSHAKE_FAILED` |
| `Rtt` | Milliseconds | One real number per sample of `rtt_us`, divided by 1000 | `interval` and `end` from both sides, `room_known` is `true` |
| `Jitter` | Milliseconds | `jitter_us` divided by 1000 as a real number | Same. Not put if the value is `null` |
| `LossRate` | Percent | `(total_expected - total_accepted) / total_expected` as a percentage. Weight is `total_expected` | `end` from both sides, `room_known` is `true`. Not put if `total_expected` is 0 |
| `TunnelBytes` | Bytes | `bytes_out` | `interval` and `end` from both sides, `room_known` is `true` |
| `SessionDuration` | Seconds | `duration_ms` divided by 1000 as a real number | Player `end`, `room_known` is `true` |
| `TunnelDropped` | Count | 1 | Same. `result` is `TUNNEL_DROPPED` |

- The success count is the sample count of `SetupTime`, and the count of finished sessions is the sample count of `SessionDuration`
- The success rate is the sample count of `SetupTime` divided by the sum of `Attempts`. Other failures are `Attempts` minus the successes and the two failures above
- **These other failures include `OK` records whose `room_known` is not `true`.** The analysis script removes those `OK` records from the
  denominator ("What is counted" in the `tools/tm-analysis`
  README). So the dashboard's success rate and the analysis script's success rate can differ by that count
- The server does not check whether `setup_ms` of an `OK` is `null`. When such a player `establish` has `room_known` `true`, it has no `SetupTime` sample, so the dashboard shows it
  as another failure, while the analysis script drops it only from the setup time distribution and counts it as a success
- Thanks to the weights, the average of `LossRate` is total lost divided by total expected. Per-session ratios are not simply averaged
- `LossRate` comes only from `end`. An interval's loss difference can be negative, because a packet missing in an earlier interval can arrive late and count in a later interval's `accepted` ([`protocol.md`](protocol.md) 4.5). If a session ends without an `end`, that session is left out of this metric
- Only records that passed the checks and whose `PutItem` succeeded go into the metrics. This keeps the dashboard from seeing records the analysis script does not have. Conversely, a batch whose CloudWatch put failed is missing only from the dashboard. Their count shows in `metrics_put_error`
- Every 60 seconds the service puts the values since the last put, bundled as arrays of values and counts. If one metric has more than
  150 values, the request is split. On failure it drops that batch and increments the counter `metrics_put_error`. It does not resend
- The data carries no time (`Timestamp`). CloudWatch uses the time it received the data. The resolution is the default, 60 seconds
- When the service ends, batches not yet sent are dropped

> **Why count players only.** One trial in the statistics design of `roadmap.md` Phase 9 is seen from the player side. Counting both
> sides counts one connection twice, and the host's setup time has a different start point (setup time in chapter 9 Local Record
> File). Throughput counts only sent bytes, so adding both sides does not count the same bytes twice.

> **Why no dimensions.** Each combination of name and dimension values is one metric, and the free limit is ten. Environments are chosen
> by the dashboard's time range. Exact per-condition tables are built from DynamoDB by the analysis script of `roadmap.md` Phase 9.

#### Resources on the Same Instance

**Placing them on the same EC2 instance is deployment convenience, not coupling.** But while
on one machine they share CPU and disk.

**Split 4 does not cover that risk.** If telemetry exhausts disk or CPU, the control plane
stops with it, and that happens even when this contract is honored. Having no design dependency
and having isolated resources are different statements.

**Isolation is done three ways.**

- The telemetry service's systemd unit gets `MemoryMax=256M`, `CPUQuota=20%`, `IOWeight=50`. The control server unit does not
- journald total usage is capped at 200MB. A drop-in in `/etc/systemd/journald.conf.d/` sets `SystemMaxUse=200M` and
  `RuntimeMaxUse=200M`. The first caps the journal on disk, the second the journal in memory (`/run`). It is an instance-wide setting, so control server logs are capped too
- The input limits above

**This lowers the ceiling on exhaustion but does not remove it.** Whether the two services hold up together with these values is
checked under load after deployment (`roadmap.md` Phase 9).

#### Configuration and Deployment

Configuration is environment variables. They are read by the same rules as the control server ([`control_plane.md`](control_plane.md) 7.6 Configuration and Deployment).

| Variable | Meaning | Default |
|------|-----|--------|
| `SANGTACHI_TM_PORT` | bind port | `8001` |
| `SANGTACHI_TM_TABLE` | Telemetry table name | None. Required |
| `SANGTACHI_TM_CP_TABLE` | Control plane table name read for the room check | None. Required |
| `AWS_REGION` | Region | None. Required |
| `SANGTACHI_TM_ENDPOINT` | DynamoDB endpoint URL override. For local tests | None |
| `SANGTACHI_TM_TLS_CERT` | Server certificate PEM file path. The same certificate as the control server ([`control_plane.md`](control_plane.md) 3.6 TLS) | None. Required |
| `SANGTACHI_TM_TLS_KEY` | Server private key PEM file path. The same key as the control server | None. Required |

- Deployment is one systemd service, `sangtachi-tm.service`. Its system user and configuration file are also separate from the control
  server. The deployment tool is [`tools/cp-deploy`](../../tools/cp-deploy/README.md), extended to choose a target
- The security group opens inbound TCP 8001
- The same IAM role gets `dynamodb:PutItem` on the telemetry table, `dynamodb:GetItem` on the control plane table (already there),
  and `cloudwatch:PutMetricData`. The last is allowed only for the namespace `Sangtachi` through a condition key
- Time limits and SDK attempts for the DynamoDB and CloudWatch calls are the same as the control server's DynamoDB calls. Connect 1 second, read 1 second, 1 attempt
  (`DDB_CONNECT_TIMEOUT_S`, `DDB_READ_TIMEOUT_S`, `DDB_MAX_ATTEMPTS` in `control_plane.md` 7.6). The endpoint override applies
  only to DynamoDB

#### Logs and Counters

The log shape and levels are the same as the control server's (`control_plane.md` 7.5 Logs and Counters). **The request line does not carry the source IP.** The per-source
rate limit uses the IP only in memory.

| Event key | Required fields |
|----------|-----------|
| `http.request` | `op`, `status`, `error` (`-` on success), `ms`. The control server's line of the same name without `src` |
| `server.started` | `bind`, `port`. Emitted once after listening succeeds |
| `counter` | `name`, `value` |

The counters are the seven below. They are emitted at the same times as the control server's: in full at shutdown and every 60 seconds, including those whose value is 0.

| Counter | Meaning |
|--------|-----|
| `http_read_timeout` | Same as `control_plane.md` 3.4 Server-Side Time Limits |
| `tls_error` | Connections whose TLS handshake failed. Same as `control_plane.md` 3.4 Server-Side Time Limits |
| `internal_error` | Requests answered `internal` because of an exception during processing. Storage failures land here |
| `rate_limited` | Requests answered `rate_limited` because they exceeded the per-source budget |
| `rate_table_full` | Times a new source passed without a limit because the source table was full (`control_plane.md` 6.4) |
| `unavailable` | Connections dropped without a response by `MAX_INFLIGHT` (`control_plane.md` 7.2) and requests rejected by `GLOBAL_RATE_PER_S`, counted together |
| `metrics_put_error` | Failed CloudWatch requests (CloudWatch Metrics above) |

---

### 3.5 Startup Inputs

The values the client receives at startup and how they are passed. **Phase 1~5 uses CLI
arguments only.** There is no configuration file. The values are few, and if values that change
per test live in a file, which file a run used does not appear in the record. When a file
becomes necessary is decided by [`roadmap.md`](roadmap.md).

**Three values are built in.** The default control server address, the default telemetry
service address, and the default server public key pin. The CMake values `SANGTACHI_DEFAULT_SERVER`,
`SANGTACHI_DEFAULT_TELEMETRY`, and `SANGTACHI_SERVER_PIN` put them into the executable, and `--server`,
`--telemetry`, and `--server-pin` override them respectively. If left
empty, there is no default. The repository holds no real address; whoever makes a release build
gives it at configure time. Test builds leave it empty. The decisions are
[ADR 0030](decisions/0030-startup-input-and-console-screen.md),
[ADR 0039](decisions/0039-decisions-before-phase-9.md), and
[ADR 0050](decisions/0050-stretch-4-tls-on-control-plane-and-telemetry-paths.md).

| Input | Argument | Required | Value |
|------|------|:---:|-----|
| Role | First positional argument `host` or `player` | No. Without it the process starts in the lobby | The same as typing one lobby command right after startup. `host` is `host`, and `player` is `join <--room value>`. Phase 1~2 only accepts and stores it |
| Control server address | `--server <name or IPv4>[:<port>]` | Yes from Phase 3, unless a default is built in. Phase 1~2 only accepts and stores it, and starts without it | DNS name or IPv4 literal. If the port is omitted, `CONTROL_PORT` from [`control_plane.md`](control_plane.md) 2.6 Constants. The built-in default gets the same format check, and if it is wrong that is a startup failure. No real address is hard-coded in documents |
| Room code | `--room <6 chars>` | `player` always. Phase 3 onward. **Giving it to `host` is a startup failure.** Giving it without a role is also a startup failure from Phase 3 | Format from `control_plane.md` 2.1 `room_id`. Lowercase is accepted. The server normalizes to uppercase |
| Display name | `--name <name>` | No. Without it the default name is used | Format from [`control_plane.md`](control_plane.md) 2.7 `name`. Every room creation and join of this process uses this name. It is changed in the lobby with the `name` command below. The default name is `user_` followed by 8 ASCII lowercase letters and digits chosen with a CSPRNG. The generated name is left as one line `INFO lobby.name name=<name>`. If the random source fails, that is a startup failure |
| STUN servers | `--stun <name or IPv4>:<port>`, repeatable | No | If given, it **replaces the default list below entirely**. The behavior when the list has one entry is below the table |
| Without adapter | `--no-adapter` | No | A switch without a value. Does not create the virtual adapter and skips every startup step of chapter 7 Adapter lifetime. Starts without administrator rights. A release build with the administrator manifest is the exception ([`windows-prereq.md`](windows-prereq.md) section 1). Used by tests that run several processes on one machine |
| Server public key pin | `--server-pin sha256//<base64>` | Yes unless a default is built in. A control server address always exists, so it is always needed | Format is in [`control_plane.md`](control_plane.md) 3.6 TLS. The control server and the telemetry service use the same value. A wrong format is a startup failure |
| Telemetry service address | `--telemetry <name or IPv4>[:<port>]` | No. Phase 9 onward | Format and checks are the same as the control server address. If the port is omitted, 8001 (3.4 Telemetry Service). If neither this argument nor a built-in default exists, telemetry is off. The `[telemetry]` thread is not started and the 6.3 `instance_id` is not made either. One line `INFO telemetry.off` is left |

**A `--stun` list with one entry leaves one `WARN` line at startup.** That list cannot produce
responses from two different servers, so it ends as `STUN_DISCOVERY_FAILED` per "Server
selection" below.

> **Why.** The warning comes at startup because telling the user the input is wrong is better
> than waiting 5 seconds and then seeing the failure.

**STUN default list.** The source is `DEFAULT_STUN_SERVERS` in
[`tools/nat-probe/natprobe.py`](../../tools/nat-probe/natprobe.py). The 22 measurements ran
with that list. **There are two more places that copy that value.** The block below in this
section and the default list constant in the client. If one place changes, change all three
together.

```text
stun.l.google.com:19302
stun1.l.google.com:19302
stun.cloudflare.com:3478
stun.nextcloud.com:3478
```

**Server selection.** Query the first two servers in the list **simultaneously** on the same
socket. The transaction ID separates the responses ([`protocol.md`](protocol.md) chapter 13
STUN Usage Scope). The STUN deadline is per server (`protocol.md` chapter 11 Timers).

**When a slot becomes free, the next server in the list takes that slot.** There are three
triggers that free a slot.

| Trigger | How that server is read |
|------|----------------------|
| It hit the deadline | There is no answer |
| A success response arrived | One observation was obtained |
| An error response (Binding Error Response) arrived | An answer arrived and that answer is a refusal. It is not retried |

The server that comes in starts its retry schedule and deadline fresh. The bound for the whole
step is computed by [`protocol.md`](protocol.md) chapter 11 Timers, and **the "list length" in
that computation is the length after the deduplication below.**

> **Why refill the slot even when a response arrived.** Refilling only on the deadline makes
> the remaining entries take one slot in turn after an early answer from a leading server, and
> the step then exceeds the bound.

**Entries that resolve to the same endpoint count as one.** A different name does not mean a
different server. One provider commonly puts several names on the same address. After
resolution, if the same `IP:port` remains, only the first one stays in the list and the rest are
removed while leaving one `WARN` line. The "fewer than two" decision below is applied after
that.

> **Why.** The reason for asking two servers is to see whether the mapping stays the same when
> the destination changes ([`spec.md`](spec.md) supported network conditions). Asking the same
> address twice makes the destination single, so that decision does not hold, while the entry
> count alone still looks like two.

**If the list is exhausted without responses from two different servers, it is
`STUN_DISCOVERY_FAILED`.** Even one response only is a failure.

> **Why.** M-2 and the "supported network conditions" decision need two, and proceeding with
> one enters the punch without distinguishing destination-dependent mapping, so that failure
> gets recorded as a NAT failure.

**STUN server names are resolved once at startup.** The default list is all DNS names, so
resolution is needed, and that call (`getaddrinfo`) is synchronous, so it is not placed inside
`[loop]`.

- **The whole list is resolved before `[loop]` starts.** Phase 1~2 has no `[control]` thread
  ([`concurrency.md`](concurrency.md) chapter 1 Threads), so that thread cannot be borrowed for
  it either
- If there are several results, the first IPv4 address is used. This is the same rule as
  `control_plane.md` 3.2 Address. `AAAA` is not used
- **An entry that fails to resolve is removed from the list and leaves one `WARN` line.** If
  fewer than two entries remain, it is `STUN_DISCOVERY_FAILED` per the rule above
- **A name made of digits only is not resolved.** If every label split by dots is decimal or
  `0x` hexadecimal notation, it is read as a mistyped IPv4 literal and ends with no value.
  Asking something with too few parts such as `1.2.3` as a name returns a wrong address on
  networks that append a search suffix. **A normal name that starts with a digit such as
  `1drv.ms` is not blocked.** If even one label is not a number, it is a name

Unlike the control server address, a resolution failure here is not a startup failure. The list
has several entries, so one dead entry still allows progress.

**The `peer_token` never leaves the process.** It arrives in the `create_room` and `join_room`
responses, is used for control plane calls during that participation, and is discarded
(`control_plane.md` 2.3 `peer_token`). It is not put on standard output, not put in the log, and
not stored in a file.

> **Why.** There is no rejoin (`control_plane.md` 4.3 `join_room`), so a human has no reason to
> carry that value. A secret with no use is not left on the screen and in the shell history.

**The room code also goes to standard output.** The host has to pass the `room_id` from the
`create_room` response to the players who will play together. It is not put in the standard
error log (chapter 9).

> **Why.** If the log file becomes the list of room codes, reading the log is room hijacking.
> Standard output is the screen a human watches, and not redirecting it is the default.

**Failures also go to standard output.** When standard output is redirected, the failure code of [`spec.md`](spec.md) FR-13 and a
human-readable sentence go out together on one line. Chapter 8 Failure Diagnosis owns the code, and the sentence is in the chapter 8
failure sentence table. **When standard output is a console, no `FAIL` line goes out and only that sentence goes out as a guide line**
(Lobby guide below).

```text
ROOM <room_id>
FAIL <failure code> <counterpart> <human-readable sentence>
```

The first word is fixed. Tests split lines with it. **On a `FAIL` line, the fourth field through
the end of the line is one sentence and contains spaces.** It is a different line from the
`<name>=<value>` log format (chapter 9).

**`<counterpart>` holds, as a name a person chose, which member the failure is with.** The field
is always present.

| Failure code | `<counterpart>` |
|-----------|----------|
| `HOLE_PUNCH_TIMEOUT`, `PEER_HANDSHAKE_FAILED`, `TUNNEL_DROPPED` | The display name of that session's counterpart. It is the value received in a `peers` element of the control plane response (`control_plane.md` 4.5) |
| `STUN_DISCOVERY_FAILED`, `CONTROL_PLANE_EXCHANGE_FAILED` | `-` |

The latter two codes are failures before a session exists or failures of the whole room. `-` is
not in the character set of names (`control_plane.md` 2.7), so it does not mix with names.

> **Why the field is always present.** A host has several pairs, so without the counterpart the
> line alone does not tell whom the failure is with. If the field were present only for pair
> failures, the reader would have to guess whether the third word is a name or the start of the
> sentence. The rationale and the rejected alternatives are in
> [ADR 0015](decisions/0015-refer-to-members-by-display-name.md).

**`<counterpart>` is a value for humans to read.** When a test tells failed pairs apart by
machine, it uses `peer_id`, not the name. The name is not authenticated.

**When standard output is redirected, it is written as UTF-8 bytes.** The line ending is a single LF. When
standard output is a console, it is emitted with the console's Unicode write. The console code page is not changed.

> **Why.** Characters outside names and room codes can appear in a line, so if the byte encoding is not fixed, scripts cannot match the lines.
> Changing the code page stays on that console even after the process ends.

> **Why emit the code and the sentence together.** Emitting the code alone leaves the user not
> knowing what to do next, and emitting the sentence alone makes it impossible to match what the
> user reported against the classification in chapter 8.

**The process does not end after emitting a `FAIL` line.** Whether it then goes to the lobby is
decided by `concurrency.md` chapter 7 Lobby. The exit code does not carry the result of the
attempt, so scripts decide by the `FAIL` line.

**Lobby commands.** The lobby is the state in which the process belongs to no room
(`concurrency.md` chapter 7 Lobby). In the lobby, console commands create a room or join a room.
The order is from step 4 of `control_plane.md` 8.4 From Launch to Punch.

| Command | What it does | When it is accepted |
|------|---------|---------|
| `host` | Creates a room with `create_room` | In the lobby, with no outstanding control request |
| `join <room code>` | Joins that room with `join_room`. The format check of the room code is the same as `--room` | In the lobby, with no outstanding control request |
| `leave` | Goes to the lobby. What it does is decided by `concurrency.md` chapter 7 Lobby | When not in the lobby |
| `name <name>` | Changes the display name that the next `host` and `join` will use. Sends no request. The format check is the same as `--name` | In the lobby |
| `help` | Emits the lobby guide again in the lobby, or the room guide in a room ("Lobby guide" below). Sends no request | Always |

A command that arrives when it is not accepted, a `join` with no room code or a malformed one,
and a `name` with no name or a malformed one send no request and leave one `WARN` line. A
malformed `name` does not change the name. Words left after the command also make it malformed. Commands are case-sensitive. The process stays in the state it was in. Unlike a
format violation of `--room`, this is not a startup failure. The reason `host` and `join` are not
accepted while a request is outstanding is in `concurrency.md` chapter 8 The `[control]` Thread.

**The CLI role is a lobby command right after startup.** It is converted per the role row of
the table above and run once. After an attempt ends, the path to the next room is a lobby
command regardless of the role.

> **Why.** If the CLI and the console entered a room by different paths, the same failure would
> end differently depending on the path it came in by. The rules are kept as one set.

**Host commands in a room.** While in a room, the host answers join requests and locks the room ([`spec.md`](spec.md) FR-17).
[`control_plane.md`](control_plane.md) 4.6 Accept and Reject owns when and how requests are sent.

| Command | What it does | When accepted |
|------|---------|---------|
| `approve <name>` | Accepts the join request with that name | When in a room as host and a join request with that name exists |
| `reject <name>` | Rejects the join request with that name | The same |
| `lock` | Locks the room. New joins end with `room_locked` | When in a room as host and the room has not ended on the server |
| `unlock` | Removes the lock | The same |

- The name is turned into a `peer_id` from the `peers` of the last `host_report` response when the command is received. Case is
  ignored, because name uniqueness in a room ignores case (`control_plane.md` 2.7). Everything after that uses the `peer_id`
- A join request is a peer in the response's `peers` whose `ready` is false and that has been neither accepted nor rejected yet
- Accepted even with a control request outstanding. The call goes out right after that response arrives (the immediate call of
  `control_plane.md` 4.6)
- A command at a time it is not accepted, and a malformed command, send no request and leave one `WARN` line, as for lobby commands.
  `lock` in an already locked room and `unlock` in an unlocked room do nothing

**Console commands outside the lobby commands.**

| Command | What it does |
|------|---------|
| `counters` | Emits every counter at once. Chapter 9 fixes three points at which counters are emitted, and this is one of them |
| `quit` | Signals the shutdown event. `concurrency.md` chapter 3 One Loop Iteration owns that path |

The contract of `send`, which sends synthetic packets as `DATA`, is owned by [`roadmap.md`](roadmap.md) Phase 4 Test Harness.
The test-only inputs once used to confirm Phase 1 send and receive are not kept. The rationale is
[ADR 0028](decisions/0028-remove-test-peer-raw.md).

**Lobby guide.** When standard output is a console, guide lines that tell a human what to do next
are emitted. **When standard output is redirected, they are not emitted.** Then standard output
carries only `ROOM` and `FAIL` lines, as before.

| When | What |
|------|------|
| Right after the log file is opened (chapter 9 Log output) | `Loading...`. The adapter and the firewall rules take a few seconds. It does not end the line, and it is erased before the next line or the input prompt appears in its place |
| On entering the lobby after starting without a role, on returning to the lobby, and on `help` in the lobby | The lobby guide. The current name on the header line, and the lobby commands and `quit` below it |
| On `help` in a room | The room guide. The room code, the name, and the virtual IP on the header line, and `leave`, `help`, `quit` below it. A host also gets the lock state, the name and the seconds left in the approval window for each join request, and the host commands above |
| When a join request first appears (host) | That name, the `approve`/`reject` commands to answer it, and the length of the approval window |
| When the approval window passes and the host rejects (host) | That name |
| After a `ROOM` line | What to do next and the own virtual IP. For a player, what to do next is to wait for the host to accept |
| On a failure | The sentence of the chapter 8 failure sentence table. It replaces the `FAIL` line |
| When a session enters `CONNECTED` | That counterpart's name |
| When the name was changed with `name` | The changed name |
| When a lobby command was not accepted | One line per reason. The `WARN` line above still stays in the log |
| A file the adapter needs is not next to the executable (chapter 7 Adapter lifetime) | The names of the files to keep in the same folder |
| An unknown console command | One line pointing to `help`. The `WARN console.rejected reason=unknown_command` line left with it does not carry the typed text. A mistyped `join` would contain the room code |

- Going to the lobby as part of the shutdown procedure does not emit the lobby guide
- Lines shown to humans, both the guides and the chapter 8 sentences, are in English
- A guide line does not start with `ROOM` or `FAIL`, because scripts tell lines apart by the first word
- **The wording of the guides is not a contract.** Tests do not judge by the wording. The wording lives in the code (`client/src/control/lobby.cpp`)

**Input prompt.** When standard output is a console, `> ` is shown while waiting for input. Every
standard output line, `ROOM` included, starts with a single CR that overwrites the
`> ` being shown, and `> ` is shown again after the line. It is shown again after a command with
no output as well. It is erased before exiting. Neither CR nor `> ` is written to a redirected
standard output.

> **Why only for a console.** If the guides were always emitted, scripts reading standard output would have to tell for every line
> whether it is a guide. The window a human looks at and the output a script reads are already split by whether it is a console.

**What is not a startup input.** The local record file path is set by "Path" under chapter 9
Local Record File. It is not in the table above.

**Behavior on argument errors.** An unknown argument, a missing required argument, or a format
violation all leave **one `ERROR` line and fail startup with exit code 2**. Nothing is guessed
and corrected.

- If the same argument is given twice, `--stun` accumulates into the list and the rest take the
  last value
- **An argument that is given is checked even when that span does not use it.** "Only stored" in
  the table above means the value is not used, not that it is not checked

> **Why.** Deferring the check means an input that passed in Phase 1 is refused only in Phase 3,
> and in between the record cannot tell which format the tests ran with.

**The startup failure window.** When this process alone uses its console, like a window opened by
double-clicking in Explorer, and standard input and standard output are that console, after a startup failure (an exit
code other than 0) it emits two guide lines and waits for Enter. The first line says the reason
is in the `ERROR` line on the screen and gives the log file name, and the second says pressing
Enter closes the window. Cleanup finishes before that. Runs launched from a shell and tests share
the console with the shell, so they do not wait.

> **Why.** A window used alone closes the moment the process ends, so the `ERROR` line cannot be read.

**The "required" column of the table above decides what counts as missing.** Missing is the
absence of a value in a span that column requires. The role may be absent in every span and the
process still starts. But a value that is neither `host` nor `player` is a format violation.

**The source of each format differs per value.** The rules are not copied here.

| Value | Source |
|-------|--------|
| `--room` | `control_plane.md` 2.1 `room_id`, its normalization and checks |
| `--name` | `control_plane.md` 2.7 `name`, its checks |
| The port in `--server` | If omitted, `CONTROL_PORT` in `control_plane.md` 2.6 Constants |
| Every port | 1~65535 |
| The address in `--stun` | A name or an IPv4 literal. The port cannot be omitted |

**The tests own the counterexample list.** The case tables for IPv4 literals, the port range,
and `--room` live in `tests/`. Keeping them in the document means matching the same
table in two places, and counterexamples grow as the implementation grows.

**GUI executable.** `sangtachi_gui.exe` takes no command-line arguments. The window takes two values: the name and the room code. The control
server address uses only the build default, the STUN servers use the default list above, and the adapter is always created. Configuring
the GUI target with an empty default stops the configuration. The decision is
[ADR 0034](decisions/0034-decisions-before-phase-8.md).

**Icon.** The icon of the executable and its window is [`client/res/sangtachi.ico`](../../client/res/sangtachi.ico). It goes into the
executable as a Windows resource. The window holds no picture. No Qt image plugin is used, so the distributable stays the same
([`windows-prereq.md`](windows-prereq.md) Qt runtime).

What the console commands and lines become in the window. The rules are one set with the console. Actions in the window enter `[loop]` as
the same commands ([`concurrency.md`](concurrency.md) chapter 1 Threads).

| Console | Window |
|------|-----|
| `--name`, `name <name>` | The name field. Prefilled with the default name. Editable only in the lobby. The format check is the same as `--name`; if it is wrong, no request is sent and the reason is shown on the status line |
| `host` | The create room button. Sending the request clears the room code field |
| `join <room code>` | The room code field and the join button. The format check is the same as `--room` |
| `leave` | The leave room button |
| `approve <name>`, `reject <name>` | The join request lines inside the member list. A cell merging the virtual IP cell and the connection state cell holds the seconds left in the approval window and the `Accept` and `Reject` buttons (Member list below) |
| `lock`, `unlock` | The room lock check box to the right of the own virtual IP line. Shown only in a room as host, and enabled only while the room has not ended on the server |
| `quit` | Closing the window. It does not ask for confirmation |
| `help`, `counters` | None |
| `ROOM` line | The room code display and a copy button |
| `FAIL` line | The status line inside the window. It shows only the sentence of the chapter 8 failure sentence table. The code is not shown |
| Lobby guide and room guide | The window state. In a room it shows the room code, the name, and the own virtual IP. While a player waits for the host to accept, the status line says so with the room code. That wait is while it polls `get_peers` (`control_plane.md` 8.4) |
| `Loading...` | Shows `Loading...` and disables the buttons until preparation finishes |
| The startup failure window | A dialog. It shows the `ERROR` line and the log file name, and closing it ends the process. The same applies when the process ends without a human closing it (`concurrency.md` chapter 7 Shutdown in the GUI Build) |

- The create room and join buttons are enabled only in the lobby with no outstanding control request. This is the same as "When it is
  accepted" of the lobby commands above. [`control_plane.md`](control_plane.md) 6.4 Rate Limit owns the relation to rate limiting
- Before preparation finishes (`Loading...`) and during shutdown, every button and field is disabled
- Leading and trailing spaces in the name and room code fields are not trimmed. If the format is wrong, no request is sent and the status line shows the same sentence as the console's rejection guide.
  Sending a command clears that guide
- The console's other rejection guides are not shown in the window. The buttons are disabled per the rules above, so a command does not go out when it is not accepted
- The dialog shows the last `ERROR` line from startup or from just before the end, cut at 512 bytes. Even if the window was closed during preparation, the dialog is shown
  if startup fails
- There is no standard output or standard error. Logs go only to the log file of chapter 9 Log Output. The local record file is the same
  as in the console build
- When the window is closed, `Closing...` is shown until cleanup finishes

**Member list.** In a room, one line per member shows the name, the virtual IP, and the connection state. The source is the roster
([`protocol.md`](protocol.md) 5.7 ROSTER). A player shows the last roster it accepted, and the host shows the roster it sends. The
connection state is only the two values of bit 0. The own line gets `(you)`. A member dropped from the roster has its line removed. The
window makes no state that is not in the roster. Above the list it shows the roster size and `MAX_PEERS`.

The host's list adds join request lines below the roster lines. A request not yet accepted is not in the roster. The source of such a line is
the join requests of the last `host_report` reply (Host commands in a room above). The line has the name and one cell merging the virtual IP cell and the
connection state cell. That cell holds the seconds left in the approval window and the two buttons. The virtual IP before acceptance is not shown. The seconds left are what remains of the approval window counted from when the request was first
seen (`protocol.md` chapter 11 Approval window). They do not go below 0. An accepted request enters the roster and becomes a roster line.

> **Why.** The roster is display-only. If the window kept departed members separately, the roster and the screen would say different
> things.

---


## 4. Data Plane Path

The full path a game packet takes to reach the remote machine.

```text
Minecraft (TCP, 10.100.0.2 -> 10.100.0.1:25565)
   |
   v  Windows routing table sends 10.100.0.0/24 to the virtual adapter
Wintun Adapter (sending side)
   |
   v  platform/tun reads the original IP packet
Router: destination virtual IP -> peer session decision
   |
   v  tunnel attaches the DATA header
[TunnelHeader][original IP packet]
   |
   v  udp_socket sends over the direct P2P path
Internet (UDP, public endpoint -> public endpoint)
   |
   v  remote udp_socket receives
tunnel: header validation and removal
   |
   v  platform/tun injects the original IP packet
Wintun Adapter (receiving side)
   |
   v
Minecraft Server
```

Minecraft Java Edition uses TCP for gameplay, but the tunnel itself uses UDP. This is not a
problem because the original TCP packet is carried as payload. TCP retransmission and congestion
control remain the job of the game's TCP stack.

### MTU Handling

The tunnel header and tag are added, so the available payload size shrinks.

```text
1500 (assumed path MTU)
 - 20 (outer IPv4 header)
 -  8 (outer UDP header)
 - 20 (TunnelHeader)
 - 16 (tag)
= 1436 bytes (maximum inner IP packet)
```

The default virtual adapter MTU is owned by [`protocol.md`](protocol.md) chapter 12. It is a value
with margin below the 1436 bytes above, and the basis of the margin and the DF bit handling are in
that chapter too. **The number is not copied here.** A copy would make this document stale when that value
changes.

However, the calculation above depends on the **assumption that the outer path MTU is 1500.**
Paths over PPPoE lines or through other tunnels are smaller, and in that case the outer UDP packet
is fragmented. Measurement on paths that break the assumption and the record of limits are also
defined by the same chapter.

---

## 5. Tunnel Protocol

### 5.1 Header

```text
 offset  size  field             description
   0      4   magic             0x53414E47 ("SANG")
   4      1   version           0x02
   5      1   type              PacketType
   6      2   payload_length    number of bytes after the header. Ciphertext and tag
   8      4   peer_id           sending peer identifier
  12      4   session_epoch     identifier of the sending peer's current session attempt
  16      4   sequence          per-direction monotonically increasing counter
  = 20 bytes, network byte order
```

After the header come the payload ciphertext and a 16-byte tag. The pair keys and sealing rules are owned by [`protocol.md`](protocol.md) 4.6 Keys and Sealing.

`session_epoch` is **per session attempt**, not per process. Without this field, delayed
packets from a previous attempt are accepted into the new session after a restart or retry.

The receiver pins the remote epoch from the first valid packet; afterwards a `HELLO` with a
different epoch means the remote has started a new attempt, so it is handled as renegotiation
rather than a drop, and the other types are dropped. The draw method, the drop list, and the
renegotiation procedure are owned by [`protocol.md`](protocol.md) 4.3 `session_epoch`, 9.3
Epoch Rules, and 9.5 Renegotiation.

All 4-byte fields are placed at offsets that are multiples of 4, so no padding appears even
under MSVC default alignment. Still, the struct is not `memcpy`ed as is. Byte order conversion
is needed, and relying on alignment happening to match breaks silently. **Serialize field by
field** and fix the length as a constant.

> **Details are in `protocol.md`.** Constant values, payload layouts, the receive validation
> pipeline, candidate nomination, the full transition table, and confirmed timer values have
> that document as their only source. This section is a summary, and on conflict `protocol.md`
> wins.

### 5.2 Packet Types

| Type | Direction | Payload | Purpose |
|------|------|----------|------|
| `HELLO` `0x01` | Both | nonce(16) + virtual IP(4) | Hole punch attempt and handshake start |
| `HELLO_ACK` `0x02` | Both | echo nonce(16) + virtual IP(4) | Proves the remote actually received my packet |
| `KEEPALIVE` `0x03` | Both | None | NAT mapping maintenance (15-second period) |
| `DATA` `0x04` | Both | Inner IPv4 packet | Game traffic delivery |
| `PING` `0x05` | Both | ping_id(8) | RTT measurement. The timestamp is not carried on the wire |
| `PONG` `0x06` | Both | ping_id echo(8) | RTT measurement response |
| `CLOSE` `0x07` | Both | reason(1) | Normal shutdown notice. Without it the remote holds a dead session until the 50-second idle timeout |
| `ROSTER` `0x08` | **Host -> player** | generation(4) + count(1) + members(11~26 by name length x count) | Room roster and member names and connection status. The GUI member list is drawn from it ([`spec.md`](spec.md) FR-15) |

### 5.3 Session State Machine

```text
IDLE
  | peer candidates received from the control plane
  v
PUNCHING  --- punch deadline --->  FAILED(HOLE_PUNCH_TIMEOUT)
  | one of got_ack or sent_ack is set (which one is not fixed)
  v
HANDSHAKING --- punch deadline --->  FAILED(PEER_HANDSHAKE_FAILED)
  | the remaining one is set
  v
CONNECTED
  | idle timeout (no packet received from the remote)
  v
FAILED(TUNNEL_DROPPED)
```

Success of UDP `sendto` does not guarantee delivery. Therefore both transitions are decided
**only by received packets.**

- `HANDSHAKING -> CONNECTED`: **two independent flags have to both be set.** `got_ack` (a
  `HELLO_ACK` echoing the nonce we sent was received; confirms the us -> remote path) and
  `sent_ack` (a `HELLO_ACK` was sent for the remote's valid `HELLO`; confirms the remote -> us
  path).
  - Which one is set first is not fixed. Assuming an order either misjudges a one-way path as
    connected or times out both sides in the normal order
- `CONNECTED -> FAILED`: decided not by keepalive send failure, but by receiving not a single
  valid packet from the remote for 50 seconds. Keepalive is at 15-second intervals and one is
  sent immediately on entering `CONNECTED`, so it tolerates 3 losses.
- The two transitions on the punch deadline use the same deadline, and the code differs **only
  by the number of flags set at that moment.** The basis of the decision is in chapter 8
  Failure Diagnosis.

**There is one backward transition not in the diagram.** When the remote starts a new attempt
(a `HELLO` with a different `session_epoch`), the session, even from `CONNECTED`, clears the
round-trip evidence and goes back to before `CONNECTED`. The procedure and the state decision
at that time are owned by [`protocol.md`](protocol.md) 9.5 Renegotiation. Implementing
transitions as one-way from this document alone misses that path.

The diagram above is the skeleton of the normal path. The transitions of the **three active
states** (`PUNCHING`, `HANDSHAKING`, `CONNECTED`) for every received packet are in
`protocol.md` 9.4 Transition Table, and receive handling in `IDLE` and the terminal states
(`FAILED`, `CLOSED`) is covered separately by 9.4.1. In particular, `HELLO_ACK` arriving first
in `PUNCHING` and answering `HELLO` again in `CONNECTED` are normal behavior, and missing them
times out both sides.

---

## 6. Control Plane Interface

### 6.1 Operations

There are five operations: `create_room`, `join_room`, `register_candidate`, `get_peers`,
`host_report`. Inputs, outputs, errors, and encoding are owned by
[`control_plane.md`](control_plane.md) chapter 4 Operations. **Only the host calls
`host_report`.** One request does three things: it renews the room lease, reclaims the slot of a
finished session, and confirms a pair as ready.

**There is no `register_peer` and no `leave_room` either.** The basis is at the head of
`control_plane.md` chapter 4.

**Metric reporting is not here.** It is the telemetry service operation `report` and belongs
to 6.3 Telemetry Service Interface. The connection result is the first row of the chapter 9
metrics table (`connection success/failure + failure stage`), so it goes to the same place as
the metrics.

### 6.2 Connection Establishment Sequence

```text
Host                 AWS (coordination / telemetry)     Player
 |                         |                          |
 |--- create_room -------->|                          |
 |<-- room_id, 10.100.0.1--|                          |
 |                         |<------- join_room -------|
 |                         |-- room_id, 10.100.0.2 -->|
 |                         |                          |
 |-- STUN Binding Req ->(public STUN server)<- STUN Binding Req --|
 |<- XOR-MAPPED-ADDRESS -                - XOR-MAPPED-ADDRESS ->|
 |                         |                          |
 |-- register_candidate -->|<-- register_candidate ---|
 |                         |                          |
 |--- host_report -------->|<-------- get_peers ------|
 |<-- peers (no candidates)|--- ready: false -------->|
 |                         |                          |
 | a person accepts        |                          |
 |--- host_report(confirm)>|                          |
 |<-- pair ready ----------|                          |
 |                         |<-------- get_peers ------|
 |                         |-- peer endpoint -------->|
 |                         |                          |
 |=========== simultaneous UDP HELLO (hole punching) ===|
 |=========== Direct P2P Tunnel established ==========|
 |                         |                          |
 |--- host_report (period)>|                          |
 |--- report(establish) -->|<--- report(establish) ---|
```

**Only `report` on the last line has a different destination.** It goes to the
telemetry service, not the coordination server. AWS is drawn as one box because the two services
are on the same instance, not because they are the same service.

### 6.3 Telemetry Service Interface

**There is one operation, `report`.** One request carries one record. Transport is set by the input limits of 3.4 Telemetry Service. The success response is
`{"ok": true}` with no other fields. The client checks the response with checks 1~6 of [`control_plane.md`](control_plane.md) 3.5 Checks the Client Makes. Records come in three kinds by `kind`. When they are sent is set by chapter 9 Telemetry Upload.

| `kind` | Meaning |
|--------|-----|
| `establish` | Establishment of one attempt has ended. The same moment as the establishment line of the chapter 9 local record file |
| `interval` | One interval during `CONNECTED` |
| `end` | A session that reached `CONNECTED` has ended. The same moment as the end line of the local record file |

**Fields of every record.**

| Field | Type | Value |
|------|----|-----|
| `v` | Integer | Format version. Currently `1` |
| `kind` | String | The table above |
| `instance_id` | 32 hex chars | Made once with a CSPRNG when a process with telemetry on starts (3.5 Startup Inputs). The format is the same as [`control_plane.md`](control_plane.md) 2.4 `client_nonce`. If the random source fails, that is a startup failure |
| `attempt` | Integer | The attempt number of the chapter 9 local record file |
| `seq` | Integer | Send sequence number within that attempt. `establish` is 0 and it grows by 1 per record. A missing number is a lost record |
| `role` | String | `host` or `player` |
| `room_id` | String or `null` | The room of that attempt. `null` before it is received |
| `peer_id` | Integer or `null` | Own `peer_id` received in that room. `null` before it is received |
| `peer` | Integer or `null` | The counterpart's `peer_id`. The same as "Counterpart" in the local record file |
| `os` | String | `windows` or `linux` |
| `ui` | String | `gui` or `console` |
| `build_kind` | String | `release` or `test`. Decided by the test build CMake option |

**Fields only in `establish`.**

| Field | Type | Value |
|------|----|-----|
| `result` | String | The result value of the establishment line in the local record file |
| `setup_ms` | Integer or `null` | The setup time of the local record file. Has a value only when `result` is `OK` |
| `local_differs_public` | bool or `null` | `true` if none of own local addresses equals the public IP. `null` if the STUN phase did not succeed |
| `stun_same_endpoint` | bool or `null` | Whether the two STUN servers saw the same public IP:port ([`spec.md`](spec.md) supported network conditions). `null` if the STUN phase did not succeed |
| `same_lan` | bool or `null` | `true` if any server-reflexive candidate the counterpart registered has an IP equal to own public IP. `false` if the counterpart has no reflexive candidate. `null` if own STUN phase did not succeed or before the counterpart's candidates are received |

- The public IP is the mapped address of the first successful response the STUN phase received
- The local addresses are the IPs of the local candidates chosen by that attempt's [`protocol.md`](protocol.md) 10.1 candidate gathering,
  before the deduplication and cap of the registration list. Deduplication merges a local candidate equal to the public IP into the reflexive candidate and removes it
- The host runs STUN once when it creates the room, so the host's two STUN fields are the values from then

**Interval fields in `interval` and `end`.** Values are for that interval. Intervals are set by chapter 9 Telemetry Upload.

| Field | Type | Value |
|------|----|-----|
| `interval_ms` | Integer | Length of the interval |
| `rtt_us` | Integer array | RTT samples obtained in that interval. The same values as `session.rtt` in chapter 9 Log Output. At most 16 |
| `rtt_overflow` | Integer | Number of samples dropped beyond 16 |
| `jitter_us` | Integer or `null` | Smoothed jitter at the end of the interval. The jitter of the chapter 9 metrics table. `null` if the session has fewer than two samples |
| `expected`, `accepted` | Integer | Interval difference of the session values in [`protocol.md`](protocol.md) 4.5. Neither decreases, so both are 0 or more. The interval difference of loss can be negative, so it is not carried |
| `bytes_out`, `bytes_in` | Integer | Interval difference of the bytes sent and received on that session. The session bytes of chapter 9 Telemetry Upload |

**Fields only in `end`.**

| Field | Type | Value |
|------|----|-----|
| `result` | String | The result value of the end line in the local record file |
| `duration_ms` | Integer | From when the session first entered `CONNECTED` until it ended. Monotonic clock |
| `total_expected`, `total_accepted` | Integer | All of the 4.5 session values |
| `total_bytes_out`, `total_bytes_in` | Integer | All bytes of that session |
| `total_tx_err_send` | Integer | `tx_err_send` of that session's table |

**Not carried.** Addresses, candidates, display names, network information, device identifiers. The decision is [ADR 0039](decisions/0039-decisions-before-phase-9.md).

**Server checks.** If any of the following fails, it is `bad_request` and nothing is stored. Unknown keys are ignored.

- Every field in the tables for that `kind` is present with the right type. `null` in a field whose type does not include `null` is a wrong type
- `v` is `1`. A string value is one of those listed in the tables. `result` accepts only values for that line kind in the result value table of the local record file
- Integers are from 0 to 2^53-1. `attempt` is 1 or more. `peer_id` and `peer` are from 1 to 4294967295
- `room_id` is `null` or the canonical form of [`control_plane.md`](control_plane.md) 2.1 `room_id` (6 alphabet characters, upper case). The server does not upper-case it. A normal client sends only the canonical form, and the server stores the received value unchanged
- `rtt_us` has at most 16 entries. In `end`, `total_accepted` is at most `total_expected`

**The client does not retry `report` on failure.** The basis is [`spec.md`](spec.md) NFR-3 and the chapter 9 local record contract. What is used for the decision
is the local record, not this upload. Losing one `interval` loses that interval's values, and what was lost shows as a missing number
in `seq`. Only losses followed by a later record show as missing numbers. Losing the last record of an attempt, or a whole attempt,
does not show.

**Failures are not swallowed.** When an upload fails, `[telemetry]` increments the counter
`telemetry_upload_failed` and leaves one `telemetry.upload_failed` line in the log (chapter 9 Log Output). A response with `ok` `false` is also a failure. This is a different counter from
dropping because the queue is full (`telemetry_queue_dropped`,
[`concurrency.md`](concurrency.md) chapter 6 Telemetry Isolation).

> **Why.** The former is the remote not receiving; the latter is dropping before sending.
> Counting both under one name makes a telemetry service outage indistinguishable from client
> overload.

**This failure is not written to the local record file.** The chapter 9 local record is a
contract of one line per connection attempt, and an upload failure is not a connection
attempt.

---

## 7. Virtual Network Design

- Range: `10.100.0.0/24`
- `10.100.0.1`: the room creator (host). The game server runs here.
- `10.100.0.2` through `10.100.0.10`: nine participants. The control plane picks one of the free addresses at random ([`control_plane.md`](control_plane.md) 2.5).
- A virtual IP is valid per room. All of them are reclaimed when the room disappears, and while
  the room is alive a slot is also reclaimed when the host reports that a peer's session is over,
  so the next participant uses it. The reclamation rules and when a room disappears are owned by
  [`control_plane.md`](control_plane.md) 2.5 Virtual IP Pool and 5.1 Room.
- **The seat of a departed peer is not kept for that peer.** Address assignment on coming back in is decided by `control_plane.md` 4.3 `join_room`.

Players enter `10.100.0.1:25565` in the Minecraft server address field. They need not know any
public IP or port.

Windows routing is handled by attaching a `10.100.0.0/24` route to the virtual adapter. The
client sets and removes the address and route directly through the Windows IP Helper API. Wintun
does not configure addresses or routes.

**Adapter lifetime.** There is one adapter per process and it lives as long as the process. The address is attached and removed per room. Starting with `--no-adapter` (3.5 Startup Inputs) skips all of the below.

| When | What | On failure |
|----|---------|----------|
| Startup. After argument checks, before `[loop]` starts | Check that `wintun.dll`, `Test-SubnetOverlap.ps1` and `Initialize-FirewallRules.ps1` exist as regular files next to the executable. Put every missing one in one `adapter.error reason=missing_file` line, and when stdout is a console write one guide line naming the files to keep in the same folder | Startup failure |
| Same | Check administrator rights ([`windows-prereq.md`](windows-prereq.md) 1) | Startup failure |
| Same | Check for subnet conflicts (same document, 7). Call `Test-SubnetOverlap.ps1` next to the executable with our adapter's GUID and name and judge by its exit code | Startup failure if not 0 |
| Same | Compare the SHA-256 of `wintun.dll` with the expected value and load it (same document, 4) | Startup failure |
| Same | Create the adapter. Its name and GUID are client constants (same document, 3). Set the interface MTU to the default of [`protocol.md`](protocol.md) chapter 12 and the IPv4 DAD transmit count to 0 (same document, 9), delete any remaining IPv4 addresses, then open the session | Startup failure |
| Same | Verify the inbound firewall rules for our adapter. If they are missing, create them and verify again. The same document, 2, owns the rules and the checks | Startup failure |
| `create_room`, `join_room` success response | Attach the received virtual IP as `/24`. Create the on-link route for that range only if this adapter does not have it (same document, 8). Wait until the address is `Preferred` (same document, 9) | One `ERROR` line, then signal the shutdown event |
| Leaving the room ([`concurrency.md`](concurrency.md) chapter 7 Lobby) | Delete the attached address and any route created | One `WARN` line. The next room's address setup first deletes the same adapter's address |
| Shutdown (steps 5 and 6 of `concurrency.md` chapter 7 Shutdown) | Close the session, delete the address and route, close the adapter. Wintun deletes the adapter on close. The firewall rules are not removed (same document, 2) | One `WARN` line if the address or route cannot be deleted. The adapter is closed anyway |

The exit code and `ERROR` line of a startup failure are the same as "Argument error behavior" in 3.5 Startup Inputs. The steps run in the order of the table above.

`windows-prereq.md` 7 says to run the section 3 cleanup before the subnet check. What that cleanup targets is an address and route left on our live adapter. Our adapter was seen not to remain after the process ends (same document, 3), so our adapter does not exist at the subnet check. An address stored against the same GUID may remain, but without the adapter there is no route for it either. That is why that address is deleted right after the adapter is created.

**Adapter lifetime of the Linux console client.** The order of the table above is the same; what each step uses differs. The values and procedure of each step are in [`linux-prereq.md`](linux-prereq.md).

| Step of the table above | Linux |
|-------------------------|-------|
| Check the files next to the executable | There are no files to check |
| Administrator rights | Check that `CAP_NET_ADMIN` is held (`linux-prereq.md` 2) |
| Subnet conflict check | The client decides by itself (same document, 4) |
| `wintun.dll` hash check | None |
| Create the adapter | Open the TUN device, set its MTU and bring it up (same document, 3) |
| Firewall rule verification | Not done (same document, 5) |
| Attaching and deleting the address, shutdown | The same. The kernel creates the on-link route when the device is up. The client creates it only when it is missing |

**Players do not talk to each other over the virtual IP either** ([`spec.md`](spec.md) FR-4).
The route setup above sends all of `10.100.0.0/24` to the virtual adapter, so a packet a player
sends to another player's address still enters the adapter. What drops that packet is not the
operating system but the client's routing table, and [`protocol.md`](protocol.md) 8.5
Transmit-Side Validation owns the decision.

---

## 8. Failure Diagnosis

Connection failures are recorded classified by stage, without exception. "Could not connect"
is not accepted as a record.

| Code | Stage | Decision basis |
|------|------|-----------|
| `STUN_DISCOVERY_FAILED` | Public endpoint discovery | Responses from two different servers not obtained after using up the list. The conditions are owned by "Server selection" in 3.5 Startup Inputs |
| `CONTROL_PLANE_EXCHANGE_FAILED` | Candidate exchange | `get_peers` polling deadline exceeded, control plane error, or `peer_id` collision. The list of conditions is owned by [`protocol.md`](protocol.md) 9.6 Failure Transitions |
| `HOLE_PUNCH_TIMEOUT` | Hole punching | `got_ack` and `sent_ack` **both unset** at the punch deadline |
| `PEER_HANDSHAKE_FAILED` | Handshake | **Only one of the two set** at the punch deadline |
| `TUNNEL_DROPPED` | Maintenance | No remote packet received for the idle timeout after establishment |

**The failure sentence table below owns the sentence a person sees.** The code is not shown to people. It is only in the records,
the log, telemetry, and the `FAIL` line of redirected standard output. Where the sentence goes is set by the standard output part of 3.5
Startup Inputs and the GUI table. The sentences are in English (3.5 Lobby guide).

**Failure sentence table.** `CONTROL_PLANE_EXCHANGE_FAILED` splits its sentence by cause. The cause is the control plane error code the
client received ([`control_plane.md`](control_plane.md) 4.1) and the operation that received it, or a lobby deadline. `<counterpart>` is the
value of the `<counterpart>` table in 3.5, and when it is `-` the sentence carries no name.

| Code | Cause | Human-readable sentence |
|------|------|------------------|
| `STUN_DISCOVERY_FAILED` | | Could not find this computer's internet address. Check the network. |
| `CONTROL_PLANE_EXCHANGE_FAILED` | `room_not_found` from `join_room` | Room not found. |
| `CONTROL_PLANE_EXCHANGE_FAILED` | `room_expired`. `room_not_found` from another operation. A settled host's room ended on the server (first row of the `control_plane.md` 4.6 error table) | This room has ended. |
| `CONTROL_PLANE_EXCHANGE_FAILED` | `room_full` | Room is full. |
| `CONTROL_PLANE_EXCHANGE_FAILED` | `name_taken` | Name already taken in this room. |
| `CONTROL_PLANE_EXCHANGE_FAILED` | `room_locked` | Room is locked. |
| `CONTROL_PLANE_EXCHANGE_FAILED` | `unauthorized` from `get_peers` | The host did not accept you. |
| `CONTROL_PLANE_EXCHANGE_FAILED` | `get_peers` polling deadline | Timed out waiting for the host. |
| `CONTROL_PLANE_EXCHANGE_FAILED` | Transport error, `internal`, `unavailable` | Could not reach the server. |
| `CONTROL_PLANE_EXCHANGE_FAILED` | `rate_limited` | Too many tries. Wait a moment. |
| `CONTROL_PLANE_EXCHANGE_FAILED` | Anything else | Could not exchange room information. |
| `HOLE_PUNCH_TIMEOUT` | | Could not connect directly to `<counterpart>`. |
| `PEER_HANDSHAKE_FAILED` | | Connection to `<counterpart>` opened one way only. Check the firewall. |
| `TUNNEL_DROPPED` | | Connection to `<counterpart>` was lost. |

**A cause the server reported is stated as is.** A failure that has only our observation does not assert a cause and says what to do
next. The decision basis table is what we observed, and that observation is not itself the cause.

- A waiting player's `get_peers` getting `unauthorized` means the host rejected it or the approval window passed. Both are the same
  rejection on the server, so the player cannot tell them apart (`control_plane.md` 4.6 Accept and reject). So one sentence covers both
- When the host responds, the approval window ends before the player's deadline and arrives as a rejection (`protocol.md` chapter 11
  Approval window). So the `get_peers` polling deadline is usually a host that does not respond

The decision and the rejected alternatives are [ADR 0049](decisions/0049-failures-show-a-cause-sentence-without-the-code.md).

**Only the code stays in the log.** The chapter 9 log contract does not carry the sentence. The
sentence goes out only on the paths a person sees.

**The last two codes are split by the number of flags set, not by packet type.** The meaning
of the two flags, and that which one is set first is not fixed, are in 5.3 Session State
Machine; the source of the decision rule is `protocol.md` 9.6 Failure Transitions.

> **Why.** Splitting by "was the remote `HELLO` received" records a session that hit the
> deadline with only `got_ack` set, on the normal path where `HELLO_ACK` arrives first, as
> `HOLE_PUNCH_TIMEOUT`. That session already proved our packet reached the remote, so hole
> punching did not fail. If the code is wrong, the Phase 9 failure stage distribution is wrong
> by that much.

Each failure is recorded with the NAT environment information that can be obtained (local
range, public endpoint, per-STUN-server mapping differences). `STUN_DISCOVERY_FAILED` is the
case where discovery itself failed, so there is no public endpoint. Do not require every field;
record only what exists.

**Do not assert a NAT type.** RFC 5389 Binding results and port changes alone cannot determine
NAT type or filtering behavior. The Phase 9 analysis classifies not by "NAT type" but by
observed mapping behavior (does the public port change with destination) and connection
success. If type determination becomes necessary, an RFC 5780-capable server or a controlled
multi-destination test is needed in addition, and that is outside the initial scope.

---

## 9. Telemetry and Records

| Metric | Collection point | Use |
|------|-----------|------|
| Connection success/failure + failure stage | At the end of session establishment | Reliability analysis |
| Connection establishment time | From the start point to `CONNECTED`. The start point is set by setup time in the local record file below | Perceived-latency analysis |
| RTT | Periodic `PING`/`PONG` measurement | Latency analysis |
| Packet loss rate | Count of gaps in `sequence` | Quality analysis |
| Jitter | Smoothed differences between consecutive RTT samples. See Telemetry Upload below | Quality analysis |
| Keepalive local send errors | `[loop]` send path. The counter is `tx_err_send` ([`protocol.md`](protocol.md) chapter 6) | Stability analysis. Counts only local `sendto` errors and is not evidence of delivery failure. That is why disconnection is decided by idle timeout |
| Idle timeout occurrences | Receive path | Stability analysis |
| Direct connection hold time | Duration in `CONNECTED` | Stability analysis |
| Tunnel throughput | Session bytes. See Telemetry Upload below | Performance analysis |
| Session duration | Whole game session | Minecraft stability |

The client accumulates into a local ring buffer first, and a dedicated thread periodically
sends to the **telemetry service**. Upload is fully separated from the data plane, so a
telemetry service outage does not affect the tunnel. The isolation structure is in
[`concurrency.md`](concurrency.md) chapter 6 Telemetry Isolation.

### Telemetry Upload

**`[loop]` builds records and puts them in the telemetry queue, and `[telemetry]` sends them one at a time.** The record format belongs to
6.3 Telemetry Service Interface. If telemetry was turned off in 3.5 Startup Inputs, no records are built.

| Record | When built |
|--------|-----------|
| `establish` | When the establishment line is written to the local record file below. Every attempt |
| `interval` | Every `TELEMETRY_INTERVAL_S` (60 seconds) from when the session first entered `CONNECTED`. It runs until the session ends. It does not stop when renegotiation leaves `CONNECTED`. A session left in a terminal state does not emit it |
| `end` | When the end line is written to the local record file. Carries the remaining interval after the last `interval` |

- Interval values are the difference from when the previous record was built until now. The first interval starts when the session first entered `CONNECTED`
- The next interval is 60 seconds from when the previous `interval` was built. The interval slips and lengthens by however late the loop processed it. The actual length is carried in `interval_ms`.
  Where the timer lives is [`concurrency.md`](concurrency.md) chapter 4 Timers
- While in the lobby there is no attempt, so there are no records
- On process shutdown, step (3) of [`concurrency.md`](concurrency.md) chapter 7 Shutdown puts the `end` along with the end line. Whether that record
  gets uploaded is set by the join limit of the same section

**Session bytes.** `[loop]` counts two per session. They are telemetry-only values that do not appear in the counter table.

- Bytes sent: UDP payload bytes for which `sendto` to that session's counterpart succeeded
- Bytes received: UDP payload bytes of datagrams that passed check 7 of [`protocol.md`](protocol.md) 8.1 Common Checks and were assigned to that session

> **Why not use the counters.** `tx_bytes` and `rx_bytes` are process-wide and do not distinguish counterparts ([`concurrency.md`](concurrency.md)
> chapter 3). The host has several sessions, so it cannot split those values per session.

**Jitter.** Each session holds one. From the session's second RTT sample on, it is updated as below each time a sample arrives. The initial value is 0. `R` is
an RTT sample in microseconds.

```text
J = J + (|R_i - R_(i-1)| - J) / 16
```

This applies the RFC 3550 interarrival jitter formula to differences of consecutive RTT samples. The original formula is applied to differences of one-way delay. This value is not
compared with RFC 3550 jitter.

`J` is held as a real number. The record's `jitter_us` carries it rounded to the nearest integer. Integer division would lose differences
smaller than 16.

**Up to 16 RTT samples are carried per interval.** The `PING` interval is 5 seconds, so a 60-second interval has a dozen or so at most. Any beyond that are dropped and
counted in `rtt_overflow`.

### Local Record File

**Separate from upload, there is a local record file.** This is what [`spec.md`](spec.md) M-6
requires, not control plane storage. The contract has four items.

| Item | Contract |
|------|------|
| Content | Per connection attempt, the result (success, a failure code from `spec.md` FR-13, or an abort or a failure notice from the other side; the result values below) and RTT, plus the setup time of a successful establishment. **RTT is left empty for attempts where it could not be measured** |
| Timing | Twice. One line **when establishment ends** (success, failure, and abort alike), and one more line when the session ends |
| Method | Append-only. Earlier lines are not modified |
| Independence | Does not depend on the telemetry queue or the upload path. The record is written even when the control plane and the telemetry service are **both** absent |

**Some attempts have no RTT.** `PING` sending starts on entering `CONNECTED` (chapter 11), so
before that no `PING` has been sent, and therefore `pending_pings` has no entries. If a `PONG`
arrives in that span, the lookup fails per [`protocol.md`](protocol.md) 5.5 `PING` / `PONG` and
it is dropped as `drop_unmatched_pong`.

**That is, no RTT sample is produced before `CONNECTED`.** This does not contradict
`protocol.md` 9.4 Transition Table answering `PING` in that span and feeding `PONG` into the
matching procedure. So attempts that ended before then (`STUN_DISCOVERY_FAILED`,
`CONTROL_PLANE_EXCHANGE_FAILED`, `HOLE_PUNCH_TIMEOUT`, `PEER_HANDSHAKE_FAILED`) have no value.

**What is absent is not written as 0.** Write it empty. The notation is set by the line format
below.

> **Why.** 0ms looks like a measured value and pollutes the Phase 9 aggregation.

A `TUNNEL_DROPPED` line carries the last RTT sample before the disconnection, and **if there is
not a single sample, that line is empty too.** Being cut right after `CONNECTED`, before the
first `PONG`, is that case. There is one rule. If absent, leave it empty. No exceptions.

**Why two lines.** `TUNNEL_DROPPED` is a code that appears **after** establishment has ended
(chapter 8). With a single timing at the end of establishment, there is no place to write that
line, and rewriting an already written line breaks the append-only contract above.

**RTT needs two lines for the same reason.** `PING` sending starts on entering `CONNECTED`
(chapter 11), so **at the moment establishment ends there is no RTT sample yet.** The RTT of
the first line is therefore usually empty. The second line is written when the session ends, so
that is where the value goes.

> **Why.** The establishment line is not delayed until the first sample, because if the process
> dies in between, no record is left at all.

- **Establishment line**: written for every attempt. The result is a result value of the line
  format below. RTT is written if a sample exists at that moment, empty otherwise
- **End line**: **written only for attempts that reached `CONNECTED`.** The end code and the
  last RTT sample, empty if none. The end code is the end-line one among the result values of
  the line format below
  - `TUNNEL_DROPPED` is the common case. If renegotiation goes back to before `CONNECTED` and
    then the punch deadline is hit, `HOLE_PUNCH_TIMEOUT` or `PEER_HANDSHAKE_FAILED` comes to
    the end line (`protocol.md` 9.5 Renegotiation, 9.6 Failure Transitions). Pinning the code
    set to two values leaves nothing to write in that case

**An attempt that failed establishment or was aborted has one line.** `STUN_DISCOVERY_FAILED`,
`CONTROL_PLANE_EXCHANGE_FAILED`, `HOLE_PUNCH_TIMEOUT`, `PEER_HANDSHAKE_FAILED`, and `ABORTED` and
`PEER_FAILED` below never reached `CONNECTED`, so there is no session to end. The establishment line is that attempt's
last line. **Whether it got there can be read from the line count.** One line means it ended
before establishment; two lines mean it connected and then ended.

**One process records several attempts.** Leaving a room returns to the lobby and allows joining
again ([`concurrency.md`](concurrency.md) chapter 7 Lobby), so every line has an attempt number.
The two lines of one attempt are tied together by that number. The file is append-only and is not
reopened per attempt.

#### Path

**It is `records\` under the folder that holds the executable. Each process creates one new
file.**

```text
<executable folder>\records\<UTC startup time>-<PID>.log
e.g. C:\Sangtachi\records\20261007T123456Z-4812.log
```

- The executable folder is the path of the running executable as returned by the OS
  (`GetModuleFileNameW`) with its last component removed. Links are not resolved and the path is
  not normalized; it is used as received. The current working folder is not used
- Linux reads `/proc/self/exe`. The kernel gives a path with links already resolved, so when started
  through a symbolic link it is the folder of the executable the link points to. The path separator is `/`
- Windows handles the path with wide-character APIs. Linux uses the bytes it receives as is. A path containing Korean is used as is. If the
  full path cannot be obtained (including truncation because the buffer is too small), it is the
  same as the open failure below
- If the `records` folder does not exist, it is created
- The startup time is UTC in the form `YYYYMMDDTHHMMSSZ`. The PID is decimal
- If a file with the same name already exists, no new file is created and it is a startup failure.
  The record of another process is not overwritten or appended to
- Files are not deleted or rotated. Accumulated files are deleted by a person
- There is no startup argument that changes the path

**It is opened at startup after the argument check and before `[loop]` starts.** After opening,
one `record.open` line is written to the log (the fixed key table in Log Output below). That line
carries only the file name, because the full path can contain spaces and would break under the log
value rule. A test finds the file from the executable folder and the PID.

> **Why a new file per process.** There are tests that start several processes on one machine.
> Sharing one file would need a guarantee that concurrent appends do not interleave, and that has
> not been confirmed.

> **Why next to the executable.** The repository owner decided it ([ADR 0016](decisions/0016-local-record-file-path-and-line-format.md)). It is easy for a person to find. The cost is that the
> executable folder must be writable. That precondition is owned by
> [`windows-prereq.md`](windows-prereq.md) section 4 Distribution packaging.

#### Line Format

**A line is `<name>=<value>` pairs joined by a single space.** The fields and their order are fixed
by the table below, and both kinds of line use the same fields. The file is UTF-8, and in practice
only ASCII appears. A line ends with a single LF.

| Order | Field | Value |
|:--:|------|-----|
| 1 | `v` | Format version. Currently `1` |
| 2 | `kind` | `establish` (establishment line) or `end` (end line) |
| 3 | `ts` | The time the line was written. UTC wall clock in milliseconds. Of the form `2026-10-07T12:34:56.789Z` |
| 4 | `attempt` | Attempt number. See "Attempt number" below |
| 5 | `role` | `host` or `player` |
| 6 | `peer` | The counterpart's `peer_id` in decimal. See "Counterpart" below |
| 7 | `result` | See "Result values" below |
| 8 | `rtt_us` | The last RTT sample. Integer microseconds |
| 9 | `setup_ms` | Setup time. Integer milliseconds. See "Setup time" below |

**An absent value is `-`.** Neither an empty string nor `0` is used. 0 is a measured value.

```text
v=1 kind=establish ts=2026-10-07T12:34:56.789Z attempt=1 role=player peer=3021551877 result=OK rtt_us=- setup_ms=2410
v=1 kind=end ts=2026-10-07T13:02:10.004Z attempt=1 role=player peer=3021551877 result=CLOSED rtt_us=23410 setup_ms=-
v=1 kind=establish ts=2026-10-07T13:05:01.120Z attempt=2 role=player peer=- result=STUN_DISCOVERY_FAILED rtt_us=- setup_ms=-
```

> **Why RTT is written in microseconds.** RTT on the same LAN is below 1ms. Rounded down to integer
> milliseconds it becomes 0, which mixes a measured value with the rule that an absent value is not
> written as 0.

> **Why the name is not written.** This file is the input to the M-6 verdict. The verdict uses
> `peer_id`, a machine identifier. The display name is for display only ([`spec.md`](spec.md) FR-16).

**Result values.**

| Line | `result` |
|----|----------|
| Establishment line | `OK`, a failure code from `spec.md` FR-13, `ABORTED`, or `PEER_FAILED` |
| End line | `CLOSED`, a failure code from FR-13, or `PEER_FAILED` |

`ABORTED` and `PEER_FAILED` are not failure codes of FR-13. This side did not observe a failure; it gave
up, or it received a notice from the other side that the attempt ended.

**An attempt ended by the other side's `CLOSE` is split by that `reason`** ([`protocol.md`](protocol.md) 5.6 CLOSE).

| `reason` | Establishment line (before `CONNECTED`) | End line (after `CONNECTED`) |
|----------|--------------------------|--------------------------|
| `0x00` graceful shutdown, `0x01` user cancel | `ABORTED` | `CLOSED` |
| `0x02` configuration error, `0x03` establishment failure | `PEER_FAILED` | `PEER_FAILED` |

**An attempt this side gave up uses the same two values.** If it ends by `leave`, or the shutdown event
(`quit`, closing the window, Ctrl+C; `concurrency.md` chapter 7 Shutdown), it is `ABORTED` before
`CONNECTED` and `CLOSED` after.

An attempt that reached `CONNECTED` even once ends with an end line, even if it was renegotiating
afterwards.

> **Why have `ABORTED`.** Writing no line makes an exception to the rule "an establishment line for
> every attempt". Writing a failure code aggregates a person giving up as a NAT failure.

> **Why have `PEER_FAILED` separately.** `protocol.md` 5.6 split `reason` so that Phase 9 counts a person
> turning it off (`0x01`) and a failure (`0x03`) separately. Writing both as one `ABORTED` makes that
> distinction disappear from this file. The cause code of the failure is in the other side's record file.

**Attempt number.** Assigned from 1, incrementing by one, when the establishment line is written.
The end line uses the number of that session's establishment line. Files are separate per
process, so it is unique within a file.

**Counterpart.** If the `peer_id` of the attempt's counterpart has already been received, it is
that value; if the attempt ended before that, it is `-`. A player knows the host's `peer_id` once it
has received even one `get_peers` response. That response carries `peer_id` even before ready
([`control_plane.md`](control_plane.md) 4.5 get_peers).

**Setup time.** It has a value only when the `result` of the establishment line is `OK`. It is
measured with a monotonic clock from the start point to the moment that session entered
`CONNECTED`. The end line is always `-`.

| Side | Start point |
|----|----|
| Player | The start of the STUN stage of that attempt (step 5 of `control_plane.md` 8.4 From Launch to Punch) |
| Host | When that player first appeared in `peers` of a `host_report` response |

> **Why the host's start point differs.** The host's STUN runs once when the room is created, and
> players come in at any time after that. Measuring the host side from STUN would mix the time a
> person waited for someone to join into the setup time. So the values of the two sides are not
> compared with each other.

#### What Counts as One Attempt

**An attempt is one session, or one join or room creation that ended before a session existed.**
The line-count verdict follows this table.

| Case | Lines |
|------|----|
| A player connects and later ends | Establishment `OK`; the end line takes an end-line value from the result-value table above |
| A player's STUN, join, or polling failure (including `name_taken` and `room_full`) | One establishment line. Failure code |
| A player's punch or handshake failure | One establishment line. Failure code |
| A host failure before the room is set up (`create_room`, STUN, `register_candidate`) | One establishment line. `peer=-`. The room is set up when `register_candidate` succeeds (`concurrency.md` chapter 7 Lobby) |
| One host pair | Each pair is counted separately. Four players means four attempts. A pair's attempt comes into being when the host sees that pair ready and opens its session. It is an attempt even if it ends during the punch delay |
| A player seen by the host disappears from `peers` before ready (reclaim) | No host-side line. It is before the pair's attempt exists. That attempt remains in that player's record |
| The host created a room and nobody came | No line. There was no connection attempt |
| The host's room ended on the server and the session continues | No line. It is neither establishment nor end of a session. The end line is written when the session ends later |
| An attempt that never reached `CONNECTED` is given up by this side or ended by the other side's `CLOSE` | One establishment line. `ABORTED` or `PEER_FAILED` per the result value table above. The host writes one line for each pair that was establishing at that moment, and one line with `peer=-` if the room was not yet set up |
| Given up during renegotiation after reaching `CONNECTED`, or ended by the other side's `CLOSE` | End line. `CLOSED` or `PEER_FAILED` per the result value table above |
| After connecting, renegotiation hits the punch deadline | The same attempt. That failure code in the end line |
| The process is killed forcibly | Only the lines already written remain |

#### Writing and Failure

- **Each line is written to the OS immediately.** It is not accumulated in the runtime library's
  buffer. That way the written lines survive even if the process dies. No call that flushes the
  disk cache is made. Power loss is not covered
- The writer is `[loop]` (`concurrency.md` chapter 5 State Ownership). With two lines per attempt,
  the time it blocks the loop is small
- **If the folder or file cannot be created at startup, it is a startup failure.** One `ERROR` line
  is written and the process exits with a nonzero exit code. A run without a record cannot be judged
  by M-6
- **One line is one write call.** Everything up to the trailing LF is handed over at once
- **If a write fails while running, the tunnel is left as is.** One `WARN` line, and the counter
  `record_write_failed` is incremented. A partial write is also a failure. **After that nothing
  more is written to that file.** Appending the next line where half a line remains would join two
  lines into one. It is not reopened in the same process
- The reader drops a last line that does not end with LF

**The runs that can be judged are fixed.** The M-6 verdict by line count applies only to a run in
which the process ended by `quit` or closing the window, went through the whole shutdown procedure
(`concurrency.md` chapter 7 Shutdown), and has `record_write_failed` at 0. Any other run cannot be
judged and is neither pass nor fail. For a process killed forcibly or a run with a write failure,
the written lines are not all of its attempts.

### Log Output

The Phase 2~3 verification items use "`STUN_DISCOVERY_FAILED` recorded" and "confirm in the log"
as their means of decision ([`roadmap.md`](roadmap.md)). Without what is emitted, where, and in
what shape, whether that verification passed cannot be decided. **The "record" those items refer
to is this log.** The local record file is a Phase 4 deliverable and does not exist yet in Phase
2~3. The minimum contract has four items.

| Item | Contract |
|------|------|
| Destination | The log file and standard error (stderr). "Log file" below splits the share of the two. One line is one write call, so it is not trapped in buffering and the line just before a crash survives |
| Levels | Three: `INFO`, `WARN`, `ERROR`. No finer split |
| Unit | One event per line. **A value carries no space and no control character.** Both become a single underscore. No escape notation and no quoting |
| Failure notation | The chapter 8 failure code strings **as is**. Not translated or reworded. This rule applies to the log only. The sentence a person sees is owned by the chapter 8 failure sentence table and carried by the `FAIL` line of 3.5 Startup Inputs, the guide line, and the GUI status line |

**Log file.** One per process under `logs\` in the executable's folder. Its name is the same as
the local record file of the same process. How the path is obtained, creating the folder, the
failure when the same name exists, and the wide-character path are the same as "Path" under
Local Record File below. Only the folder name differs.

- **It is opened right after the local record file is opened.** If it cannot be opened, one
  `socket.error` line is left and startup fails. Lines before that (argument errors, record file
  open failure) go to standard error only
- Every line after it is opened is written to the log file
- **Standard error gets every line if redirected, and only the `ERROR` lines during startup if
  it is a console.** Startup ends when `[loop]` starts running
- If a file write fails, the line is not redirected elsewhere

> **Why split in two.** If diagnostic lines mix into the window a human looks at, the lobby guide (3.5) gets buried. Scripts and the field
> test procedure that take standard error still take all of it, as before. The `ERROR` lines during startup stay in the window because the 3.5 startup failure window points to that line.

The reason for three levels is that the only axes used for decisions are "normal progress /
abnormal but can continue / that attempt failed". A finer split makes the boundaries differ per
implementation, while the verification items still look for a single string.

> **Why an underscore.** Replacing with a space removes the `name=value` boundary. A field
> carries a user-supplied string as is, so that actually happens. Quoting restores the boundary
> but then a value containing a quote needs escaping, and the reader has to interpret it.

**The replacement applies to values only and cannot be undone.** A decision that needs the
original text is not made from the log. The log is a diagnostic for people to read, and the
input to a decision is the local record file.

**The guarantee is at byte level.** What changes is the ASCII space (`0x20`) and the control
bytes (`0x00`~`0x1F`, `0x7F`) only. `0x80` and above go in as they are. Those bytes do not break
the line and do not blur the `name=value` boundary.

> **Limit.** A Unicode line separator (such as U+2028) is not changed. A tool that splits the log
> on Unicode line breaks is not used for decisions. Decisions split on `0x0A`.

**Events that verification looks for get fixed keys.** The contract above alone does not settle
what a "confirm in the log" verification item should look for. A line has the shape
`<level> <event key> <name>=<value> ...`, and the event keys and fields used by verification are fixed
below. Value formats are not fixed. Verification searches by key and field name.

| Event key | Required fields | Which verification uses it |
|----------|-----------|--------------------|
| `socket.bind` | `local` (the actual bound endpoint), `rcvbuf_requested`, `rcvbuf_applied` | Phase 1 bind contract, applied `SO_RCVBUF` value, [`spec.md`](spec.md) M-1 startup decision |
| `stun.result` | `server`, `mapped` (the observed public endpoint) | Phase 2, M-2 |
| `session.state` | `from`, `to` (the state name strings from [`protocol.md`](protocol.md) 9.1 States as is), `peer_id` | Phase 4 transition check |
| `session.failed` | `code` (chapter 8 string). A failure of a session also carries `peer_id` | Phase 2~5 failure code check |
| `session.endpoint` | `peer_id`, `endpoint` (`IPv4:port` of the learned `peer_endpoint`). Each time the value changes ([`protocol.md`](protocol.md) 10.4) | Phase 4 check that the learned address on the same LAN is a local candidate |
| `session.rtt` | `peer_id`, `rtt_us` (one sample from a `PONG`, in microseconds) | Phase 4 RTT baseline |
| `counter` | `name`, `value`. Lines of a session table also carry `peer_id`, `peer_name` | Every item that looks at drop counters |
| `socket.error` | `op` (call name), `code` (Winsock error code) | Phase 1: the process does not die on socket errors |
| `control.result` | `op`, `ok`, `error` (failure code string, `-` on success) | Phase 3 operation verification, `CONTROL_PLANE_EXCHANGE_FAILED` cause check. **Does not carry `room_id` or `peer_token`** (3.5) |
| `control.peers` | `peer_id`, `virtual_ip`, `candidates` (remote candidates as `ip:port` joined by commas) | `spec.md` M-3, Phase 3 `get_peers` verification |
| `timer.tick` | `name`, `elapsed_ms` (milliseconds actually elapsed since the previous expiry) | Phase 1 drain budget, Phase 3 `[loop]` survival while the control plane is dead |
| `record.open` | `file` (the name of the local record file, without the folder) | Phase 4 record check, `spec.md` M-6 |
| `adapter.firewall` | `verdict` (`pass`. On Linux it is `skipped` and `created` below is absent), `created` (names of the rules created this time joined with commas, `-` if none) | Phase 7 creation and reuse of the firewall rules ([`windows-prereq.md`](windows-prereq.md) 2) |
| `adapter.error` | `reason`. With `reason=missing_file`: `file` (missing file names joined with commas). With `reason=firewall`: `verdict` (`fail` or `unknown`), `exit_code`, `failed` (`<rule name or policy>:<check>` joined with commas), `unknown` (undecidable items of the same shape), `op`, `code` | Phase 7 startup failure of firewall rule verification (same section) |
| `data.tx` | `to` (destination virtual IP), `len`, `sha256` (the inner packet just before encapsulation). **Test build only** | Phase 4-5 `DATA` round-trip match (M-5) |
| `data.rx` | `from` (peer virtual IP), `len`, `sha256` (the byte string the payload hook received). **Test build only** | Phase 4-5 `DATA` round-trip match (M-5) |
| `data.echo` | `rtt_ms` (from the send time at offset 32 of a returned echo to its arrival, in milliseconds). **Test build only** | Phase 4 RTT baseline |
| `roster` | `generation`, `members` (per member `<peer_id>/<virtual IP>/<bit 0>/<name>`, joined with commas) | Phase 4 `ROSTER` receive check ([`protocol.md`](protocol.md) 5.7) |
| `session.loss` | `peer_id`, `expected`, `accepted`, `lost` (the session values of [`protocol.md`](protocol.md) 4.5, including the totals of renegotiation segments) | Phase 5 loss and reordering accounting |
| `telemetry.off` | None. The level is `INFO`. Emitted once during startup when telemetry is off per 3.5 Startup Inputs | Phase 9 startup with telemetry off |
| `telemetry.upload_failed` | `reason` (cause of the failure), `kind` (the 6.3 `kind`). The level is `WARN`. Emitted each time one upload fails (6.3 "Failures are not swallowed") | Phase 9 checking upload failures |
| `session_end.cleanup` | `elapsed_ms` (milliseconds from receiving `WM_ENDSESSION` to when preparing the cleanup-complete signal of (7) in [`concurrency.md`](concurrency.md) chapter 7 Shutdown begins. The time to write this line and the signal itself are not included. Only the GUI build emits it) | Phase 8 whether host shutdown fits inside the OS grace period |

Events not listed here may be added freely. **Only these twenty-two keys and their field names do not
change.** Changing them makes the verification items stale with them.

**`timer.tick` is emitted by every timer that expires.** `name` tells which timer it was. From
Phase 2 onward the STUN retries and deadlines enter the same `[loop]` timer set, so this line
goes out in the product build too ([`protocol.md`](protocol.md) chapter 11 Timers). **The test
build adds one 200ms periodic timer (`name=probe200`) to that set.** That timer is not in the
product build. **`elapsed_ms` is there so that the interval can
be decided even though the log line carries no timestamp.** That is the only value verification
looks at, so the timestamp format of the line itself does not have to be fixed. It is turned on
by the same CMake option as the echo responder (`roadmap.md` Phase 4), and a build with it on
leaves one `WARN` line at startup.

**Fields whose values verification compares also have a fixed format.** Without a format, the verifier ends up deciding which of `256KB`, `262144`, and `0x40000` to compare.

| Field | Format |
|------|------|
| `rcvbuf_requested`, `rcvbuf_applied` | Decimal byte count. No unit suffix |
| `local`, `mapped` | `IPv4:port` in decimal notation |
| `virtual_ip` | Dotted-decimal IPv4 |
| `candidates` | `IPv4:port` joined by commas. No spaces |
| `code` | A chapter 8 failure code string, or in `socket.error` a decimal error code |
| `error` (`control.result`) | An error code string from [`control_plane.md`](control_plane.md) 4.1 Common Envelope, `transport` for a transport error, `unknown_code` for a code not in the 4.1 table, `self_in_peers` if the response's peer list contains its own `peer_id`, `-` on success. When the code the server sent is not in the table, that string is not carried as is |
| `value` (`counter`) | Decimal integer |
| `peer_id` (`counter`) | Decimal integer |
| `peer_name` (`counter`) | The format of [`control_plane.md`](control_plane.md) 2.7 `name`. `-` if unknown |
| `peer_id`, `expected`, `accepted`, `lost` (`session.loss`) | Decimal integer |
| `elapsed_ms` (`session_end.cleanup`) | Decimal milliseconds |

The value formats of the remaining fields are not fixed. They are human-read diagnostics.

**Counter tables come in two scopes.** One process table and one table per session. **Which table a counter rises in is
decided by the place where it rises, not by its name.**

- A place where the session is known uses that session's table. That is every receive decision after check 7 of
  [`protocol.md`](protocol.md) 8.1 Common Checks, and the session's sends, timers, renegotiation, and endpoint learning
- A place where the session is not known uses the process table. That is source hygiene and classification, checks 1-7 of 8.1,
  STUN sends, the queues, and the send-side checks before a session is chosen
- So the same name can exist in both tables. `drop_type_length` goes to the process table when check 6 of 8.1 catches it, and to
  the session table when check 2 of the 5.7 `ROSTER` receive validation catches it. `tx_err_send` goes to the process table for a
  STUN send
- No total line for the two tables is emitted. The whole is the sum of the two scopes

> **Why.** To check afterwards, from the log alone, which peer had a bad connection. With one table, a host with several sessions
> cannot tell whose drops they were. Deciding the scope by the place of the increment avoids inventing a session where none is known. The decision
> and the rejected alternatives are in [ADR 0022](decisions/0022-counters-keep-a-table-per-session.md).

**When the `counter` event is emitted is also fixed.** Without a timing, a verification item that looks at
counters cannot know what to wait for. There are three moments.

- When a session reaches a terminal state (`FAILED`, `CLOSED`), all of that session's table
- In the process shutdown procedure ([`concurrency.md`](concurrency.md) chapter 7 Shutdown),
  all of the process table, and for every remaining session (including those kept in a terminal state) all of its table
- Immediately, when requested by a `[console]` command, the same scope as just above

**`session.loss` is emitted as one line per session, at the same moments as the session tables.** A session
that never entered `CONNECTED` has all values 0. The reader computes the loss rate: `lost / expected` if `expected` is greater than 0, otherwise 0.

**One session's table can appear twice.** When the shutdown procedure closes a `CONNECTED` session, that
session appears once when it reaches the terminal state and once more right after, in the scope of the
shutdown procedure. A session kept in a terminal state can still rise afterwards (`drop_terminal_state`),
so the shutdown procedure emits it again. Analysis uses the last table of that session. The decision is
[ADR 0024](decisions/0024-decisions-after-field-tests.md).

**Lines of a session table carry `peer_id` and `peer_name`.** Lines of the process table do not. When a session object is
deleted, its table goes with it. It was already emitted when the session reached a terminal state.

**Not on every increment.** Drop counters can rise thousands of times per second under attack traffic,
and writing a log line each time makes the log a load on the data plane. Counters with value 0 are emitted too. Distinguishing
absent from zero is what lets verification decide "it did not rise".

**The log is a different thing from the local record file above.** The log is a human-read
diagnostic, so lines may be added and wording may change; the record file is the input to the
`spec.md` M-6 decision and keeps the contract above.

**The M-6 decision is not read from the log, and diagnostics are not added to the record
file.** Mixing the two makes the M-6 decision shake every time a diagnostic wording is fixed.

**Phase 1~3 verification reading the fixed event keys above is a different matter.** The record
file does not exist yet in those Phases, which is why the keys and field names are fixed.

---

## 10. Repository Structure

### Target Structure

Under `client/src/` every source is listed, including the `.hpp` files used only inside a directory. Other directories list only the main items.

```text
Sangtachi/
+-- client/
|   +-- include/         adapter.hpp holds the adapter constants and the face the loop sees (chapter 7 Adapter lifetime)
|   +-- src/
|   |   +-- main.cpp     console executable
|   |   +-- client_process.cpp startup through cleanup. The console and GUI executables each compile it
|   |   +-- args.cpp     startup argument parsing (3.5)
|   |   +-- loop.cpp     event loop and console commands (concurrency.md chapters 2 and 3)
|   |   +-- timer.cpp    timer set (concurrency.md chapter 4)
|   |   +-- console.cpp  [console] line queue (concurrency.md chapter 6)
|   |   +-- log.cpp      log line format (chapter 9)
|   |   +-- counters.cpp counter table (chapter 9)
|   |   +-- record.cpp   local record file lines and writes (chapter 9)
|   |   +-- platform/    source files including OS headers go only here (ADR 0010)
|   |   |   +-- win32/   wsa, udp_socket, tcp, wait, console_ctrl, session_end, hash, random, resolve, interfaces, stdout, record_file, tun
|   |   |   +-- posix/   What Linux and macOS can share. wait, udp_socket, tcp, wsa (empty implementation), console_ctrl, session_end, hash, random, resolve, stdout, record_file, exe_dir, fd_handle
|   |   |   +-- linux/   clock, exe_path, interfaces, netlink, subnet_check, tun (ADR 0035)
|   |   +-- network/     endpoint, stun, stun_client
|   |   +-- peer/        session, epoch, candidates
|   |   +-- tunnel/      packet, crypto, tunnel, router, replay, data_sender, roster_publisher
|   |   +-- testbuild/   instrument (test build only)
|   |   +-- telemetry/   telemetry (records and session values), uploader ([telemetry] thread) (chapter 9 Telemetry Upload)
|   |   +-- ui/          view, gui_ui, main_window, gui_main (GUI executable)
|   |   +-- control/     channel, exchange, http, json, lobby, ops, runner
|   +-- CMakeLists.txt
+-- control-server/
|   +-- controlplane/    module responsibilities are in control_plane.md 7.1
|   |   +-- __main__.py
|   |   +-- server.py
|   |   +-- ops.py
|   |   +-- ids.py
|   |   +-- candidates.py
|   |   +-- clock.py
|   |   +-- constants.py
|   |   +-- errors.py
|   |   +-- log.py
|   |   +-- store.py
|   +-- tests/
+-- telemetry-server/
|   +-- telemetry/       module responsibilities are in 3.4. Imports controlplane
|   |   +-- __main__.py
|   |   +-- server.py
|   |   +-- ingest.py
|   |   +-- metrics.py
|   +-- tests/
+-- tests/
+-- scripts/
+-- cmake/               expected values and download of the Wintun distribution, compiler warning settings
+-- field-test/          field test procedures and field test status (required-test.md)
+-- tools/
|   +-- cp-deploy/       deployment and checks for the control server and the telemetry service
|   +-- docgate/         document gate
|   +-- nat-lifetime/    measures the UDP mapping lifetime of a NAT
|   +-- nat-probe/       measures NAT mapping behavior and UDP hole punching
|   +-- phase4-capture/  packet capture verdict procedure of roadmap.md Phase 4
|   +-- platformgate/    decides whether OS headers sit outside platform/ (ADR 0010)
|   +-- tm-analysis/     builds the experiments.md tables from the telemetry table (roadmap.md Phase 9)
|   +-- tm-plot/         draws the graphs of experiments.md chapter 6
|   +-- transfer/        file transfer check between virtual IPs
|   +-- winprereq/       verdict scripts of windows-prereq.md
+-- docs/
|   +-- kor/                 Korean documents
|   |   +-- architecture.md      this document
|   |   +-- spec.md              requirements and success criteria
|   |   +-- roadmap.md           phased development plan
|   |   +-- plan.md              handover for the next session
|   |   +-- protocol.md          confirmed tunnel protocol
|   |   +-- control_plane.md     confirmed control plane
|   |   +-- concurrency.md       confirmed concurrency model
|   |   +-- experiments.md       measured results and their limits
|   |   +-- windows-prereq.md    Windows execution prerequisites
|   |   +-- linux-prereq.md      execution prerequisites of the Linux console client
|   |   +-- audit-history/       archive of full design audit records
|   |   +-- decisions/           design decision records. ADRs and first_design.md
|   |   +-- commit_history/      per-commit change records
|   |   +-- issue_history/       records of defects and environment problems that needed investigation
|   +-- eng/                 English documents, same structure (this tree)
|   +-- assets/              figures used by the documents
+-- README.md
```

The two language trees hold the same files. When editing a document, modify both sides in the same commit. **The one exception is `plan.md`.** It is the handover document for the next session, so a translation would leave a stale state in two places. The document gate fixes that exception as a case.

---

## 11. External Dependencies

| Dependency | Scope provided | Approval status |
|--------|-----------|-----------|
| Wintun | Windows virtual network interface access only. Adapter creation, packet read/inject | **Approved** |
| Windows IP Helper / NetIO API | IP address and route configuration of the virtual adapter. **Wintun does not provide this.** Interface enumeration and default route lookup for local candidates (`platform/interfaces`) | OS built-in |
| Winsock2 | Windows standard socket API | OS built-in |
| Windows CNG (`BCryptHash`) | The `wintun.dll` hash check and the SHA-256 of chapter 9 `data.tx` and `data.rx` | OS built-in |
| POSIX, Linux TUN (`/dev/net/tun`), rtnetlink | Sockets, waits, the virtual adapter, address and route setup, and interface and route lookup of the Linux console client. SHA-256 is implemented directly ([ADR 0035](decisions/0035-linux-console-client.md)) | OS built-in |
| Public STUN servers | Binding Response. The server is not implemented, only used | External public service |
| Python standard library | `asyncio`, `json`, `ssl` (TLS of the two servers) | Standard library |
| AWS SDK for Python (`boto3`) | DynamoDB access for the control server and the telemetry service, CloudWatch metric sending for the telemetry service | **Approved** |
| Catch2 v3 | Test case registration, execution, failure reporting. Linked only into the test executable | **Approved.** [`spec.md`](spec.md) NFR-5 owns who approves |
| pytest | Test execution and failure reporting for the control server. The deployed server process does not import it | **Approved.** Test only ([ADR 0014](decisions/0014-control-server-tests-pytest-and-docker.md)) |
| DynamoDB local | Store for local tests of the control server. Run as a Docker container | **Approved.** Test only (ADR 0014) |
| Qt | Window, widgets, and event loop of the minimum GUI. `spec.md` FR-15 owns the scope | **Approved.** It is a product dependency, so the instructor approves |
| OpenSSL | The client's control-plane TLS and the crypto primitives of tunnel encryption (AEAD, key exchange, key derivation). We do not implement crypto algorithms ourselves (the [`spec.md`](spec.md) exclusion list). Where it is used is items 4 and 5 of the order table in [`roadmap.md`](roadmap.md) Stretch goals | **Approved.** It is a product dependency, so the instructor approves |
| matplotlib | Drawing the `experiments.md` graphs. Only `tools/tm-plot` uses it, and the deployed processes do not import it | **Approved.** Analysis only ([ADR 0042](decisions/0042-experiment-graphs-drawn-by-analysis-tool.md)) |
| mineflayer | Minecraft bot load for the larger-room measurement. Only the measurement tools use it; the product does not | **Approved.** Test only ([ADR 0044](decisions/0044-host-cost-measurement-and-criteria-for-larger-rooms.md)) |
| Amazon DynamoDB | Persistent storage of room/peer state and metrics | External managed service |
| Amazon CloudWatch | Aggregation and dashboards for telemetry metrics (3.4 Telemetry Service) | External managed service |

Be clear about what Wintun does **not** provide. Peer discovery, STUN, NAT traversal, hole
punching, the tunnel protocol, routing decisions, session management, monitoring, and diagnostics
are all implemented directly by this project. Wintun is only a means of access to a kernel-mode
virtual NIC driver.

---

## 12. Out of Initial Scope

The following are deliberately left out of the initial architecture. When they become necessary, leave a decision record in [`decisions/`](decisions/) and adopt them.

- **Relay fallback (TURN-like)**: no alternative path when direct connection fails. Stretch goal.
- **Full ICE**: only the minimum connection establishment procedure.
- **11 or more members and a player-to-player mesh**: a room holds at most 10 members and tunnels
  are established only between the host and each player ([`spec.md`](spec.md) FR-4). 11 or more
  is a stretch goal.
- **macOS / mobile**: not supported. They are stretch goals ([`roadmap.md`](roadmap.md) Stretch Goals). Linux supports the console client only ([ADR 0035](decisions/0035-linux-console-client.md)).
  **The places rewritten when porting are fixed as five seams**
  ([ADR 0010](decisions/0010-platform-porting-seams.md)).
