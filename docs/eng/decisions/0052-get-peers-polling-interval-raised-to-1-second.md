# 0052. Raise the `get_peers` polling interval to 1 second

- Status: Accepted
- Date: 2026-12-03
- Related: [`../protocol.md`](../protocol.md) 10.2, chapter 11, [`../control_plane.md`](../control_plane.md) 7.6, [`../concurrency.md`](../concurrency.md) chapter 8, [ADR 0046](0046-host-report-writes-only-what-changed.md), [ADR 0047](0047-room-limit-raised-to-10.md), [ADR 0051](0051-stretch-5-encrypt-and-authenticate-the-tunnel-with-x25519-and-chacha20-poly1305.md)

## Context

ADR 0047 set the room limit to 10 and added a capacity criterion. In the worst minute, when `M - 1` players all wait for acceptance and
poll, the reads must stay within the table RCU (20). The value measured then was about 18.7 RCU per second. One `get_peers` of a
10-person room with two candidates was 1 RCU.

ADR 0051 added `public_key` to `PEER#`. The same worst case was measured again on the real table. The measurement is in the
[2026-12-03 record](../commit_history/2026-12-03/06-10명-방-실제-테이블-재측정.md).

| Measurement | Value |
|-------------|-------|
| One `Query` of a 10-person room | 2 RCU with two candidates, 3 RCU with 8 |
| Worst minute with 0.5-second polling, two rounds | 2,200 and 2,197 RCU. About 36.7 per second. No throttles |

The one-minute average is almost twice the provisioning, so it fails the capacity criterion of ADR 0047. There were no throttles
because burst covered it, and burst cannot be relied on (ADR 0046 context).

## Decision

The repository owner chose it. **Raise the `get_peers` polling interval from 500 ms to 1 second.** The value belongs to the
`protocol.md` chapter 11 timers. The deadline (60 seconds), the polling start point, and arming the next poll after the response stay
the same.

Computed value. Nine players polling every second for 60 seconds make 61 polls each including the first, 549 in total, and at 2 RCU
each that is 1,098 RCU (about 18.3 per second). Reads outside polling (join, candidate registration, `host_report`, release) were about
120 RCU per round in the 0.5-second measurement. That is the sum of the three minutes spanning a round, 2,297 to 2,298, minus 2,178
for the 1,089 polls counted at 2 RCU each. One-minute sums cannot show how those reads split across minute boundaries. So the computed
worst minute is from about 18.3 per second (polling only) to about 20.3 (all 120 in the same minute), and the upper end is a little
over the table RCU. The same measurement on the real table decides it.

This decision reopens alternative C of ADR 0046. It was rejected then because a 16-person room went over even at 1 second and writes
were the problem. Now the limit is 10, ADR 0046 reduced the writes, and what goes over is reads.

## Alternatives

| Option | Content | Reason rejected |
|--------|---------|-----------------|
| A | Raise the table RCU | The repository owner decided to stay within the Always Free limit |
| B | Lower the room limit | 10 players is the result of stretch 2. The owner decided to keep the limit |
| C | Keep 0.5 seconds and leave the excess to burst | The one-minute average is twice the limit, so it fails the criterion. Burst is not guaranteed (ADR 0046) |

## Consequences

**Gains.** The worst-case polling reads are halved. Polling alone in a 10-person room with two candidates is within the capacity
criterion (computed).

**Costs.**

- The player sees readiness later. From the host's confirmation to the next poll is at most about 1 second, instead of about 0.5
  seconds. That is about the size of the punch delay (`punch_delay_ms`, 1 second), so players may more often pass the scheduled time
  and start punching at once
- The bound on the punch start difference is `polling interval + one round trip of a poll request + the difference in delivery delay
  of the two responses`, so it becomes a little over 1 second (`protocol.md` 10.2). That is within the 10-second punch interval and the 200 ms retransmission
- While waiting for acceptance, the polls within the 60-second deadline go from about 120 to about 60
- If peers with many candidates are mixed in and one poll costs 3 RCU, it goes over even at 1 second. That part relies on burst

**Not confirmed.** The worst-minute reads with 1-second polling. The upper end of the computation is a little over the criterion. The
same measurement on the real table checks it.
