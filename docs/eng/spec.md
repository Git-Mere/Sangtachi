# Spec

**Project:** Direct-First P2P Virtual Network for Multiplayer Games
**Design detail:** [`architecture.md`](architecture.md) / **Fixed protocol:** [`protocol.md`](protocol.md)
**Development plan:** [`roadmap.md`](roadmap.md)

> Korean version: [`../kor/spec.md`](../kor/spec.md)

---

## Purpose

Hosting a multiplayer game server normally requires router port forwarding, an understanding of public and private IP addresses, and firewall rule changes. For an ordinary user, that alone is the barrier to entry.

This project builds a lightweight virtual network that runs in user space, so that participants reach each other's game servers using only a virtual IP address, **with no manual port forwarding**. It discovers public endpoints with STUN, traverses NAT with UDP hole punching, and carries game traffic on a direct peer-to-peer path. AWS is used only for coordination and telemetry and is not placed on the game traffic path.

One-sentence definition:

> A direct-first P2P virtual networking system for Windows that uses STUN-based NAT traversal and UDP hole punching to let players reach multiplayer servers through a virtual IP without manual port forwarding, and uses AWS only for coordination and telemetry.

---

## Scope

### Included

- **C++20 Windows client**: Winsock2-based UDP socket, endpoint representation, logging
- **Linux console client**: an Ubuntu x64 console executable from the same sources. It includes the virtual adapter and mixes with Windows clients in one room. The GUI is Windows only ([ADR 0035](decisions/0035-linux-console-client.md))
- **Own STUN client**: Binding Request construction, transaction ID, response parsing, `XOR-MAPPED-ADDRESS` decoding, timeout handling
- **Python control plane (AWS EC2)**: room create/join, peer registration, virtual IP assignment, display name registration, candidate endpoint exchange
- **Python telemetry service (AWS EC2)**: receives and stores connection results and performance metrics, and sends CloudWatch metrics. **It is a separate service from the control plane.** The boundary contract is in [`architecture.md`](architecture.md) 3.4 Telemetry Service
- **UDP hole punching**: simultaneous bidirectional transmission, retries, keepalive, failure reason classification
- **Own tunnel protocol**: 20-byte wire header, `HELLO`/`HELLO_ACK`/`KEEPALIVE`/`DATA`/`PING`/`PONG`/`CLOSE`/`ROSTER`, serialization and corrupt packet validation
- **Windows virtual network adapter integration**: adapter creation and packet read/inject through Wintun, virtual IP address and route configuration through the Windows IP Helper API
- **Virtual IP routing**: peer session selection by destination virtual IP, encapsulation and decapsulation
- **Telemetry and diagnostics**: connection success rate, establishment time, RTT, packet loss, jitter, session duration, per-stage failure codes
- **Experiments and analysis**: repeated measurements across multiple network environments, comparison of successful and failed NAT cases, result visualization
- **Minecraft Java Edition validation**: a real multiplayer session over the virtual IP
- **Minimum GUI**: create and join a room, a list of member names and connection status, failure cause display, quit by closing the window. FR-15 owns the scope

### Excluded

- Full replacement of a commercial VPN product
- Large-scale public deployment
- Development of our own cryptographic algorithms
- Advanced GUI
- Full ICE implementation
- Guaranteed connectivity across all NAT configurations
- Own STUN **server** implementation (client only; public servers are used)

### Stretch goals

When to start is held by [`roadmap.md`](roadmap.md) Stretch Goals. Not pursued at the expense of the core P2P goals.

- Relay fallback for peers whose direct connection fails
- Encrypted and authenticated peer sessions (FR-18)
- TLS and caller authentication for control plane calls
- Windows installer
- Automatic reconnection
- Eleven or more people in one virtual network
- Room admission control: host accept/reject and room lock (FR-17)
- Validation with a UDP-based game
- macOS client
- Mobile client

---

## Requirements

### Functional requirements

| ID | Requirement |
|----|----------|
| FR-1 | The client can open a UDP socket with Winsock2 and send to and receive from a specified remote endpoint in both directions. |
| FR-2 | The client sends a Binding Request to a public STUN server with its own STUN client implementation and decodes `XOR-MAPPED-ADDRESS` to learn its public IP and UDP port. |
| FR-3 | If the STUN response is missing or malformed, the client does not wait forever; after a timeout it records `STUN_DISCOVERY_FAILED`. |
| FR-4 | The control plane supports room creation and joining, and assigns each joining peer a unique virtual IP in the `10.100.0.0/24` range. One room holds at most 10 people, and tunnels are formed only between the host and each player. Players do not communicate with each other even over the virtual IP ([ADR 0006](decisions/0006-star-topology-no-relay.md)). |
| FR-5 | The control plane accepts each peer's candidate endpoints (local, public) and delivers them to the other peers in the same room. The local candidate is used when two peers are on the same LAN. |
| FR-6 | Clients attempt UDP hole punching toward the exchanged endpoints and establish a direct UDP path without manual port forwarding. Connection establishment is confirmed by **evidence in both directions**. The definition of that evidence is below. |
| FR-7 | An established session keeps the NAT mapping alive with keepalives and measures RTT with `PING`/`PONG`. Disconnection is judged by an idle timeout (no packets received from the peer), not by transmission failure. |
| FR-8 | The tunnel protocol uses the 20-byte wire header fixed by [`protocol.md`](protocol.md) (magic, version, type, payload_length, peer_id, session_epoch, sequence), serializes it field by field, and discards packets that fail the receive validation pipeline. |
| FR-9 | The client creates a virtual adapter with Wintun and configures the assigned virtual IP and the `10.100.0.0/24` route with the Windows IP Helper API. The Linux console client does the same with a TUN device and rtnetlink ([`linux-prereq.md`](linux-prereq.md)). |
| FR-10 | The client routes IP packets read from the virtual adapter by destination virtual IP, encapsulates them in `DATA` packets, and sends them over the direct UDP path. |
| FR-11 | The receiver decapsulates `DATA` packets and injects the original IP packet into the virtual adapter. Before injection it validates inner IPv4 validity, that the inner source IP matches the sending peer's virtual IP, and that the inner destination IP is its own virtual IP. |
| FR-12 | When a player enters `10.100.0.1:25565` in the Minecraft server address field, the client connects to the server on the remote host. |
| FR-13 | Every connection attempt records success or failure and, on failure, a per-stage code (`STUN_DISCOVERY_FAILED`, `CONTROL_PLANE_EXCHANGE_FAILED`, `HOLE_PUNCH_TIMEOUT`, `PEER_HANDSHAKE_FAILED`, `TUNNEL_DROPPED`). |
| FR-14 | The client collects connection establishment time, RTT, packet loss, jitter, transfer volume, and session duration and reports them to the **telemetry service**. It does not report them to the control plane. The telemetry service stores what it receives and emits metrics for aggregation to Amazon CloudWatch. The metrics are viewed in a CloudWatch dashboard. The graphs of the field measurement report are drawn by an analysis tool ([ADR 0042](decisions/0042-experiment-graphs-drawn-by-analysis-tool.md)). |
| FR-15 | The client provides five actions through a GUI: create a room under a chosen name and show the room code, join by entering a name and a room code, a member list with each member's name and connection status, on failure a sentence stating the cause (the FR-13 per-stage code stays only in the records and is not shown on screen), and quit by closing the window. Apart from the FR-17 admission-control screen, any other screen is out of scope. |
| FR-16 | A peer that creates or joins a room chooses a display name. The name is unique within the room. Places a person sees (the failure line, the member list) refer to a member by this name. The name is used only for display and for commands in which a person points at a member (FR-17), not for peer identification or packet validation. A name in a command is turned into a `peer_id` when the command is received. [`control_plane.md`](control_plane.md) 2.7 `name` owns the format ([ADR 0015](decisions/0015-refer-to-members-by-display-name.md)). |
| FR-17 | The host accepts or rejects join requests. Before acceptance the participant does not receive the host's candidates. A request not answered within the approval window is treated as rejected. The host can lock the room, and no new join enters a locked room. The Windows GUI and the console provide the same controls. [`control_plane.md`](control_plane.md) 4.6 `host_report` owns the rules and [`protocol.md`](protocol.md) Chapter 11 Timers owns the approval window ([ADR 0043](decisions/0043-room-admission-control.md)). This is a stretch goal. |
| FR-18 | Every tunnel packet is sealed with authenticated encryption. A packet made by a side without the pair keys is not accepted. A key pair is made fresh for each join, and public keys are exchanged through the control plane. [`protocol.md`](protocol.md) 4.6 Keys and Sealing and 8.1 Common Checks own the rules, and Chapter 2 Security Model of that document owns the remaining limits ([ADR 0051](decisions/0051-stretch-5-encrypt-and-authenticate-the-tunnel-with-x25519-and-chacha20-poly1305.md)). This is a stretch goal. |

**The tunnel carries the FR-15 connection status.** The host sends the room roster and each
member's name and connection status to every player as a `ROSTER` ([`protocol.md`](protocol.md) 5.7). The
control plane does not hold this information. Its peer states are only `joined` and `registered`,
and neither one tells whether the connection is up
([`control_plane.md`](control_plane.md) 5.3).

**There is no connection status between players.** In the no-relay star, players do not form
tunnels with each other ([ADR 0006](decisions/0006-star-topology-no-relay.md)), so what is shown
for each member is **the status between that member and the host**. The last condition of T-7 is
judged with that meaning too.

**Evidence in both directions for FR-6.** Both must hold.

- A `HELLO_ACK` echoing the nonce we sent was received. That is evidence for the self -> peer path
- A `HELLO_ACK` was sent in reply to a valid `HELLO` from the peer. That is evidence for the peer -> self path

Evidence from one side alone, or our own successful transmission alone, is not a verdict. The
decision formula is set by `protocol.md` 9.2 `CONNECTED` Condition.

### Non-functional requirements

| ID | Requirement |
|----|----------|
| NFR-1 | Game traffic does not pass through AWS on the normal path. AWS is for coordination and telemetry only. |
| NFR-2 | The tunnel layer contains no Minecraft-specific logic. Replacing Minecraft with another IP-based application does not change the tunnel code. |
| NFR-3 | A control plane failure does not tear down an already established P2P tunnel. Telemetry transmission failures are ignored. **Failed records are not resent.** The next period sends that period's new metrics. The basis for verdicts is the local record file, not the upload ([`architecture.md`](architecture.md) chapter 9). |
| NFR-4 | STUN, NAT traversal, hole punching, the tunnel protocol, routing, and session management are implemented directly. Wintun provides virtual interface access only. |
| NFR-5 | Non-basic third-party dependencies receive approval **before** integration, and the scope each library provides is documented. The kind of dependency decides who approves it, and that split is below. Nine are approved: Wintun, `boto3`, Catch2, pytest, DynamoDB local, Qt, matplotlib, mineflayer, and OpenSSL. |
| NFR-6 | The virtual adapter MTU is set with the tunnel header overhead in mind, and no IP fragmentation occurs for normal game traffic. |
| NFR-7 | Failures are not hidden. NAT environments that cannot be traversed are explicitly marked as out of support scope and recorded. |
| NFR-8 | Source control and weekly development records are maintained. Where AI tools contributed to code or documents, the contribution is verified and attributed according to course policy. |
| NFR-9 | STUN, hole punching, and tunnel traffic all use the same local UDP socket. A different socket gets a different NAT mapping, which invalidates the discovered endpoint. |
| NFR-10 | The telemetry service is a separate deployment unit from the control plane, and there is **no call dependency** between the two services. If the telemetry service process stops, the control plane's operations and the data plane are not blocked by it. The limits of this scope are below. |

**The scope of NFR-2.** "A different IP-based application" means a client-server one. An
application whose peers talk to each other is not judged by this requirement. The basis is the
tunnel topology FR-4 fixes, and the test that judges this requirement is designed for that scope.

**The two kinds under NFR-5.** They differ in who approves.

| Kind | What it is | Who approves | Today |
|------|------------|--------------|-------|
| Product dependency | The product needs it to run, client or server | The instructor | Wintun, `boto3`, Qt, and OpenSSL are approved |
| Test- and analysis-only dependency | Only running the tests or analyzing field data needs it | The repository owner | Catch2, pytest, DynamoDB local, matplotlib, and mineflayer are approved |

The reason for the split is what this requirement blocks: replacing the list NFR-4 requires us to
implement ourselves with an outside library. Test runners and analysis tools are not on that list.

**The judgement is whether the shipped artifact runs without it.** On the C++ side the library
must be absent from the link list of the product targets. On the Python side the deployed process
must not import it.

**The professor accepted the split between product and test-only dependencies.** [ADR 0005](decisions/0005-test-framework-catch2.md) owns the
reasoning and its cost. The professor also allowed putting analysis tools in the same kind ([ADR 0042](decisions/0042-experiment-graphs-drawn-by-analysis-tool.md)).

**What NFR-10 does not cover.** Resource isolation is not part of this requirement. While the
two services share one instance, shared resource exhaustion **remains a risk.** The isolation mechanisms only lower the bound on
that risk. They do not remove it. The boundary contract and the isolation mechanisms are in
`architecture.md` 3.4 Telemetry Service.

### Constraints

| ID | Constraint |
|----|------|
| C-1 | The client targets are Windows 10 / 11 x64 and Ubuntu 24.04 or later x64. Ubuntu is the console executable only. In the demonstration, players join with the Windows GUI. The host may be a Linux console ([ADR 0038](decisions/0038-put-the-demo-host-on-home-wi-fi.md)). |
| C-2 | The client language is C++20, built with CMake. Each OS's native APIs are used instead of a high-level networking framework (Windows API, POSIX and Linux API). |
| C-3 | The control server and telemetry service are written in Python. The deployment target is **two processes on a single AWS EC2 instance** (separate ports), Amazon DynamoDB, and Amazon CloudWatch. Beyond the standard library, the AWS SDK (`boto3`) is used. `boto3` was approved under NFR-5. |
| C-4 | Must be completable within one semester. **Phases are not pinned to specific weeks.** Progress speed decides, so fixing a week allocation in the document soon diverges from fact. |
| C-5 | If scope is exceeded, **remove from the lowest priority first.** The tiers and their cost are set by "Cost of priority removal" below. |

#### Cost of priority removal

C-5 has five tiers.

| Tier | What it holds | Phase |
|------|---------|-------|
| P0 | UDP + STUN + endpoint exchange + hole punching + tunnel header + minimal `DATA` round trip + local record | 1-4 |
| P1 | Protocol robustness. Loss and reordering aggregation, fuzz defense, long-run stability | 5 |
| P2 | Wintun + virtual IP + Minecraft + minimum GUI | 6-8 |
| P3 | Telemetry + diagnostics + analysis | 9 |
| P4 | Encryption + relay + additional platforms | Stretch |

The priority block in [`roadmap.md`](roadmap.md) **must have the same tier contents.** It need
not match word for word. One is prose and the other is a code block.

This records which success criteria disappear when a tier is dropped.

> **Why.** Without this, "remove from the lowest first" becomes an instruction that breaks the
> minimum deliverable.

| Tier dropped | What disappears | Can it be dropped |
|-------------|-------------|----------------|
| P4 (stretch) | Nothing. It was never in the calculation | Yes |
| P3 (Phase 9) | A-1 ~ A-3, T-6, FR-14, verification of NFR-7 (per-environment failure records and aggregation), verification of NFR-10 | Yes. But **the analysis success the course requires disappears.** Minimum success remains |
| P2 (Phase 6-8) | T-1 ~ T-5, T-7, FR-9 ~ FR-12, FR-15, verification of NFR-2 (Phase 7 file transfer test), documenting the Wintun and Qt scope of NFR-5, NFR-6 (MTU fixed) | Yes. Minimum success remains |
| P1 (Phase 5) | FR-8 loss and reordering aggregation, completion of the FR-13 failure code set (`TUNNEL_DROPPED`), verification of NFR-3. **No M/T/A success criterion disappears** | Yes. Drop it knowing that requirement verification shrinks |
| P0 (Phase 1-4) | All of M-1 ~ M-6 | **No.** Minimum success disappears |

**Minimum success M-1 ~ M-6 holds with P0 alone.** That is the definition of P0. It is why the
minimal `DATA` round trip (M-5) and the local record (M-6) are placed in P0.

---

## Success criteria

### Supported network conditions (defined in advance)

The "supported NAT environment" of M-4 is not decided after the fact. The following is fixed **before** the success verdict.

| Item | Definition |
|------|------|
| Supported condition | Each peer, when querying two different STUN servers, observes the same public IP:Port for itself. That is, the mapping does not change with the destination (endpoint-independent mapping) |
| Required test topologies | (1) same LAN, (2) two different home networks. M-4 must hold in both for minimum success to be recognized |
| Best-effort topologies | Mobile hotspot, campus network. Failure does not affect the minimum success verdict, but the failure is recorded |
| Unsupported condition | A mapping whose public port changes per destination (symmetric behavior). The classification criterion is observed behavior, not carrier configuration. CGNAT is by definition classified not as unsupported but as a topology that may be difficult. Some CGNATs use endpoint-independent mapping and hole punching works. Direct connection failure is treated as normal behavior and only recorded |

### Minimum success (Minimum)

All must be met.

| # | Criterion |
|---|------|
| M-1 | The client runs on two Windows machines on different networks |
| M-2 | Both machines discover a usable public endpoint with their own STUN client |
| M-3 | The two peers exchange connection information through the AWS control plane |
| M-4 | A direct UDP connection is established in a supported NAT environment without manual port forwarding |
| M-5 | Inner IP packets are transferred over the direct tunnel |
| M-6 | Connection state and basic performance data are recorded |

How each criterion is judged is right below. Putting the criterion and the verdict on one line
takes the table cell past 400 characters.

#### How M is judged

**M-1.** There are two verdicts.

- Normal startup. Each machine's log shows the actual local endpoint that was bound, and the
  process does not exit afterwards. That value is the contract in
  [`protocol.md`](protocol.md) chapter 6 Socket Ownership (bind to `INADDR_ANY` and port 0,
  read the actual port with `getsockname`)
- Different networks. The public IPs in the M-2 logs differ between the two machines. If the
  public IP is the same, this criterion does not recognize them as different networks

Even with the same public IP we do not assert "behind the same NAT". Different networks behind a
shared CGNAT can appear with the same public IP.

> **Why.** The startup verdict does not use the STUN result because M-1 would then become a
> subset of M-2. Then "it started but STUN does not work" would be visible in no criterion.

**M-2.** Each machine's log prints the local endpoint and the public endpoint. The public
endpoint is confirmed by **querying two different STUN servers from the same UDP socket** and
observing the same IP:Port. That is the same verdict as the supported condition above.

- HTTPS-based IP check services are recorded for reference only. They are a TCP path that may
  differ from the UDP transmission path
- That the discovered IP:Port is actually reachable is confirmed in M-4 and M-5

**M-3.** Both machines receive, in the `get_peers` ready response, the peer's virtual IP and
**the public endpoint printed in the peer machine's M-2 log**.

- The response format is set by [`control_plane.md`](control_plane.md) 4.5 `get_peers`
- It is read from `virtual_ip` and `candidates` of the `control.peers` event
  ([`architecture.md`](architecture.md) chapter 9) in the client log. `candidates` must contain
  the peer's `stun.result` `mapped` value
- The verdict is made from the logs of both machines separately. Only one side receiving it is
  not an exchange

**M-4.** The session reaches `CONNECTED` with no router port forwarding rule. Packet capture
confirms the path does not go through AWS.

**M-5.** A `DATA` round trip succeeds in both directions and received bytes match sent bytes.

- The payload is a **complete inner IPv4 packet** as defined by `protocol.md` 5.4 `DATA`
- In Phase 4 the verdict uses synthesized packets without Wintun. Carrying real application
  traffic is confirmed in T-3

**M-6.** The client writes the connection result (success, an FR-13 failure code, an abort, or a failure notice
from the other side) and RTT to a local record file. The path, the line format, and what one attempt is are held by
`architecture.md` chapter 9 Local Record File. Two things are subject to the verdict.

- An attempt that does not reach `CONNECTED` is one line; an attempt that reaches `CONNECTED` is two
  lines, an establishment line and a termination line
- An empty RTT is normal when there is no sample. `PING` starts after `CONNECTED`, so the
  establishment line usually has no sample. An empty RTT is not judged a failure

Upload to the telemetry service and per-environment aggregation are FR-14 and Phase 9.

### Target success (Target)

All must be met in addition to minimum success.

| # | Criterion | Verification method |
|---|------|-----------|
| T-1 | A virtual adapter comes up on both Windows machines. | `ipconfig` shows the virtual adapter and the assigned virtual IP |
| T-2 | Virtual IPs are assigned. | Host `10.100.0.1`, player `10.100.0.2` confirmed |
| T-3 | IP packets are routed through the P2P tunnel. | `ping` to the peer's virtual IP succeeds, tunnel counters increase |
| T-4 | A real Minecraft Java Edition multiplayer session is established over the virtual network. | The player connects to `10.100.0.1:25565`, logs in, and enters the world |
| T-5 | Sustained gameplay is maintained beyond the initial connection. | No forced termination during 30 or more minutes of continuous play |
| T-6 | Latency, packet loss, connection time, and session stability are measured. | A dataset of RTT, loss rate, establishment time, and duration is obtained for whole sessions |
| T-7 | The five actions of FR-15 are performed end to end through the GUI alone. | The host creates a room and reads the code, the player joins with that code, each side sees the other's name in its member list, and when one side is cut the other side's list shows that member as disconnected. No command line arguments are used |

### Analysis success (CSP requirement)

| # | Criterion |
|---|------|
| A-1 | Repeated experiments are performed across multiple network environments |
| A-2 | Successful and failed NAT traversal cases are compared |
| A-3 | Experiment results are visualized and limitations are documented |

How each criterion is judged is right below.

#### How A is judged

**A-1.** Measurement results are produced for each of: same LAN, home network to home network,
home network to mobile hotspot, campus network to home network.

**A-2.** Each failure keeps its per-stage code and NAT environment information, aggregated by
observed mapping behavior. NAT type is not asserted. **Both controlled failure scenarios** are
run.

| Condition applied | Code that must be recorded |
|-----------|----------------------|
| UDP is blocked with the firewall | `STUN_DISCOVERY_FAILED` |
| An unresponsive endpoint is injected | `HOLE_PUNCH_TIMEOUT` |

Write down what each is evidence of, and keep them apart. A controlled failure is evidence that
the failure handling path works. It is not evidence about the failure rate or failure
distribution in real environments. The failure rate comes only from the repeated measurements of
A-1. If there are zero real failures, write zero. Do not substitute controlled failures.

**A-3.** [`experiments.md`](experiments.md) contains graphs and a statement of limitations.
