# 0047. Raise the room limit to 10

- Status: Accepted
- Date: 2026-12-01
- Related: [`../spec.md`](../spec.md) FR-4, [`../protocol.md`](../protocol.md) chapter 3, [`../control_plane.md`](../control_plane.md) 3.5, 7.6, [`../architecture.md`](../architecture.md) 3.4, [`../roadmap.md`](../roadmap.md) stretch goals, [ADR 0006](0006-star-topology-no-relay.md), [ADR 0044](0044-host-cost-measurement-and-criteria-for-larger-rooms.md), [ADR 0045](0045-larger-rooms-join-criterion-change-and-join-contention.md), [ADR 0046](0046-host-report-writes-only-what-changed.md)

## Context

Every N measured by the host cost measurement of ADR 0044 (2, 3, 4, 5, 6, 8, 12, 16) passed both the CPU and the RTT criteria. By
that rule the candidate is 16. With the criterion of ADR 0045 (players join at random moments within 10 seconds), 16 concurrent joins
also passed all ten rounds on the real table.

After that, the capacity of one room was measured on the real table. The measurement is in the
[2026-12-01 record](../commit_history/2026-12-01/01-스트레치-2-재측정과-host-report-쓰기-줄이기.md). The repository owner decided to
keep DynamoDB within the Always Free allowance. This table is RCU 20, WCU 20 (`control_plane.md` 7.6).

| Size | The worst minute, where every player waits for acceptance and polls every 0.5 seconds |
|------|------|
| 16 | About 57 RCU per second of reads. One `get_peers` costs 2 RCU (the room is over 4KB) |
| 10 | About 18.7 RCU per second of reads. One `get_peers` of a player with two candidates costs 1 RCU |

A 16-person room goes over the allowance at about 31 RCU per second in the worst case even with a 1-second polling interval. ADR 0044
set the `Query` RCU of one room to "record it, and raise RCU if it goes over". Once the owner chose to keep the allowance, capacity
became a criterion that limits the room size.

## Decision

The repository owner chose.

1. **`MAX_PEERS` is 10.** Change `protocol.md` chapter 3 first, then its copies and the text that follows from it
2. **Add a capacity criterion to the criteria of ADR 0044.** The reads of the worst case (`M - 1` players all waiting for acceptance
   and polling) must fit within the table RCU. 10 is not in the list of measured N. The CPU and RTT criteria passed at 8 and 12, so
   10 between them counts as a pass. Joins and capacity were measured directly with 10 on the real table
3. **Separate the limit on the response body the client receives from the limit on the request body.** A calculation showed that in
   a 10-person room where all nine peers have 8 candidates and 16-letter names, the `host_report` response is about 5.8KB and goes
   over `MAX_BODY_BYTES` (4096). The value was counted the same way the server serializes, not measured. The response limit is 8192.
   The limit on the requests the server receives stays as it is
4. **Raise the per-source budget of the telemetry service to 54.** The current rationale is five people behind one public IP. With ten
   people there are eighteen sessions, so 18 records per minute normally and 36 in a burst, and the budget is three times the normal count and 1.5 times the burst.
   The server-wide limit (5 per second) stays, so this does not touch the write capacity of the telemetry table
5. **Hole punching is claimed only up to the size measured on real machines.** 10 people is claimed by host cost and the control plane
   (`roadmap.md` stretch 2 verification)

## Alternatives

| Option | What | Why rejected |
|----|------|-----------|
| A | 16 by the ADR 0044 rule, and add RCU | The repository owner chose to keep the Always Free allowance |
| B | 16 with 1-second polling, or auto scaling | Same as alternatives B and C of ADR 0046 |
| C | 8, the measured N that keeps capacity | 10 was measured directly on the real table and stayed within the allowance |
| D | Keep the response limit | If devices with many candidates gather, the host's report keeps failing as a transport error and the room ends |
| E | Keep the telemetry budget | If ten people are behind one IP, records are lost in a burst. Raising it still leaves the server-wide limit to protect the table |

## Consequences

**What we get.** A room holds ten people within the free allowance.

**What it costs.**

- The worst-case reads sit close to the allowance (about 18.7 RCU per second with two candidates). If devices with many candidates
  are mixed in, one `get_peers` costs 2 RCU and goes over, and that part relies on burst capacity
- The N list and the function that picks M in the measurement tool (`tools/host-cost`) are as in ADR 0044, so they do not produce 10.
  That tool stays as a measurement record
- Hole punching on real machines was measured only for 4 to 5 people
