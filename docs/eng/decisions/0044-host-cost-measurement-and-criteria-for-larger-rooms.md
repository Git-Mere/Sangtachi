# 0044. Host cost measurement and criteria for larger rooms

- Status: Accepted
- Date: 2026-11-30
- Related: [`../spec.md`](../spec.md) FR-4·NFR-5, [`../roadmap.md`](../roadmap.md) Stretch Goals, [`../protocol.md`](../protocol.md) chapter 3, [`../control_plane.md`](../control_plane.md) 7.6·8.3, [`../architecture.md`](../architecture.md) 3.5·chapter 9, [`../experiments.md`](../experiments.md) chapter 1, [ADR 0006](0006-star-topology-no-relay.md), [ADR 0035](0035-linux-console-client.md)

## Context

The room cap `MAX_PEERS` is 5 (`protocol.md` chapter 3). It is a policy value set by ADR 0006, not a performance limit. The protocol
and code have room to spare. The virtual IP range is a `/24`, one `ROSTER` datagram fits more than 50 members, and the client's arrays
and routing slots follow the constant.

What actually bounds the head count is the host. In the no-relay star the host holds every session, and one `[loop]` thread handles
them all. That cost has never been measured. `experiments.md` has only RTT and success rates.

So the new `MAX_PEERS` is not set in advance. Measure the host's cost and decide from it. The criteria are written in this ADR before
measuring, so they are not fitted to the results afterwards.

## Decision

The repository owner chose the following.

### Criteria

N is the room's head count including the host. Each N has two windows: the gathered and the scattered windows in "Load" below.

| Criterion | Measure | Pass |
|------|------|------|
| CPU | Growth of the host Sangtachi process's CPU time (user plus kernel) divided by the window's wall-clock time | At most 0.10. 10% of one core |
| RTT | Median of the host log `session.rtt` samples (`architecture.md` chapter 9) pooled over every session in the window, minus the N = 2 median of the same window kind | At most 10 ms |
| Concurrent join | N − 1 players call `join_room` at once, following the client retry of `control_plane.md` 8.3 (same `client_nonce`, 1 second apart, 3 attempts in total including the first). Run ten times | Every join succeeds within the retries |

- An N passes on CPU and RTT only if both windows pass
- **CPU and RTT are measured against the measurement server (DynamoDB Local).** Concurrent join is judged on the real table, because
  nothing guarantees that DynamoDB Local's transaction conflict behavior matches the real table
- If one session has fewer than 30 RTT samples in a window, that window cannot be judged. With a 5 second `PING` interval a 5 minute
  window yields about 60

**Rule for choosing M.** Read the table from the top.

| Result | M |
|------|---|
| Some N of 5 or less fails or cannot be judged | 5. Do not raise it. First find out why the criteria do not hold even at the current cap |
| N = 6 fails on CPU or RTT | 5. Do not raise it. Record that result in an ADR |
| Some N fails first | The measured N just below it |
| Every measured N passes | The largest measured N. Record it as the rig's limit |
| Some N could not be started or judged | Look only at the measured N below it |

Take the value chosen above as the candidate and measure concurrent join on the real table. If it fails, step down one measured N at a
time and measure again.

### Recorded only

| What | Why it is not a criterion |
|------|------------------|
| Total host upload (Mbps) | Mostly game traffic. Used as guidance: "this head count needs this much host upload" |
| Share of bytes Sangtachi adds | The outer IP/UDP header and tunnel header are added per datagram, so the share barely depends on N. It does not separate head counts |
| `Query` RCU for one room | If it exceeds the 7.6 provisioned capacity of RCU 20, raise the RCU. The cost is small and reversible. The owner approves on the day it is measured |

### Measurement rig

| Part | Choice |
|------|---------|
| Host | Device `A` (`experiments.md` chapter 1). Runs the Sangtachi console host and the Minecraft server |
| Players | N − 1 Linux network namespaces on one device `G`. Each namespace has one Linux console player and one Minecraft bot. Traffic to `A` is routed without NAT; everything else leaves through `G`'s NAT |
| Load | Minecraft bots (mineflayer). For each N, one 5 minute gathered window (everyone stands near spawn) and one 5 minute scattered window (each walks a different direction and loads chunks) |
| N | 2, 3, 4, 5, 6, 8, 12, 16. The top end is as far as `G` holds |
| CPU | Product code is not changed. An external sampler records the OS-provided process CPU time every second |
| Control plane | A measurement control server on DynamoDB Local runs on `A`. The deployed server and table are not touched |
| Build | A measurement build that changes only `MAX_PEERS` and the `ROSTER` size check tied to it, for both client and server. The constant is not committed. Nothing is uploaded to the telemetry service |
| Tools | Namespace setup, bots, CPU sampler, and the judging script are committed under `tools/` |

- The Minecraft server turns account authentication off (`online-mode=false`). The bots have no Minecraft accounts. The server is for measurement only
- mineflayer is a test and analysis dependency under NFR-5. The repository owner approved it
- Every join needs the host's acceptance (ADR 0043). The measurement script sends `approve`

## Alternatives

| Option | Description | Reason rejected |
|----|------|-----------|
| A | Set a target head count (for example 8) first and raise to it | The cost that would justify it was never measured |
| B | Judge Sangtachi's added upload as at most 5% of game traffic | The share barely depends on N. With many small packets it could fail even at N = 2 |
| C | Put the host on `G` too | Players and bots share the same device's CPU and contaminate the host measurement |
| D | Replay Phase 9's per-player traffic as synthetic UDP instead of bots | It is not a real game session. Kept only as a fallback if the bots cannot run |
| E | Add CPU instrumentation to the client | Product code changes. The OS already provides process CPU time |
| F | Judge concurrent join on DynamoDB Local only | Nothing guarantees its conflict behavior matches the real table |

## Consequences

**Gained.** M comes from measurement, and its criteria are fixed before measuring.

**Accepted limits.**

- The namespace players reach `A` directly from one device on the same LAN, because `A`'s Windows firewall blocks a NATed source as unsolicited inbound (`windows-prereq.md` section 2). They do not show the variety of hole punching. Hole punching is claimed only up to
  the N measured with real devices, and above that only the host cost is added
- Many namespaces on one device had not been run before. An N that could not be started is not claimed
- The host cost is device `A`'s value. A slower host may differ
- RTT includes the LAN path between `A` and `G`. `G`'s Wi-Fi noise is mixed in. Wi-Fi power saving is turned off before measuring
