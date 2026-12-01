# 0046. `host_report` writes only what changed

- Status: Accepted
- Date: 2026-12-01
- Related: [`../control_plane.md`](../control_plane.md) 4.6, 5.1, 6.3, 6.5, 7.5, 7.6, [ADR 0009](0009-room-host-lease.md), [ADR 0043](0043-room-admission-control.md), [ADR 0044](0044-host-cost-measurement-and-criteria-for-larger-rooms.md), [ADR 0045](0045-larger-rooms-join-criterion-change-and-join-contention.md)

## Context

The candidates for larger rooms (ADR 0044) were measured on the real table. A measurement copy of the server ran on the loopback of
the EC2 instance, and it imitated the flow where the host accepts a join request 1 to 3 seconds after seeing it and sends
`host_report` right away on every acceptance (4.6 accept and reject). Players come in at random moments within 10 seconds. The
repository owner decided to keep DynamoDB within the Always Free allowance (7.6 capacity; this table is RCU 20, WCU 20).

| Measurement (CloudWatch one-minute sum of rounds started on a minute boundary) | Writes | `internal` on `join_room` |
|------|------|------|
| 16-person room, 1-second polling, five rounds | 1,399 to 1,487 WCU. The allowance is 1,200 per minute | 7 of 97 |
| 10-person room, 0.5-second polling, five rounds | 777 to 831 WCU | 10 of 45 |
| 10-person room, ten rounds of concurrent joins with no host acceptance | 194 WCU | 0 of 90 |

**Most of the writes are the lease renewal of `host_report`.** On every call the renewal writes `ttl` again to `ROOM` and to every
other item of the room (6.3 renewal row). In a 16-person room one call writes 50 to 60 items. The measurement window for 16 people
had 7,570 `UpdateItem`s, which matches the number of calls times the number of items.

**Joins conflict when acceptances bunch up.** The `internal`s above are transaction cancellations, because the server's
`internal_error` counter was 0. A new join transaction does a ConditionCheck on `ROOM` (6.3), and the `host_report` sent on every
acceptance writes `ROOM`. Rounds with no acceptance had no conflict. That the two collide is an inference from this comparison. The
cancellation reasons were not read directly. This time every player got in through the client retry (8.3).

**Burst cannot be relied on.** In another measurement on the same day, one `TransactWriteItems` throttle occurred in a minute whose
one-minute sum was 913 WCU, and that request ended as `internal`. There was also a minute with a sum of 1,487 that passed with no
throttle. A one-minute sum within the allowance does not show that there is no throttle.

**The `ttl` does not need to be pushed every time.** Expiry is decided with `ROOM.expires_at_ms` (Storage 4), and an item's `ttl` is
only used to clear storage `STORAGE_GRACE_S` (one day) after expiry (6.5). Even if an item's `ttl` is pushed hours later than the
room's, the item is not deleted while the room lives.

## Decision

The repository owner chose this. The lease renewal of `host_report` (step 4 of the 4.6 processing order) writes only what changed.

| Place | Before | Changed |
|------|------|---------|
| `ROOM` | Every call writes the lease, `ttl` and `locked` | Written only when the request's `lock` differs from the stored lock, or the lease left is at most `ROOM_LEASE_S - HOST_REPORT_FULL_S` (90 seconds). The values written are the same |
| Other room items | Every call pushes the `ttl` of every item | Only items whose `ttl` read by the first `Query` has less than half of `STORAGE_GRACE_S` (12 hours) left are pushed. Items whose `ttl` could not be read are pushed too. They are pushed even on a call that does not write `ROOM` |
| `expires_in_s` in the response | Always `ROOM_LEASE_S` | The lease left after that call. Normally 90 to 120 seconds |
| `room.renewed` | Every call | Only a call that wrote `ROOM` |

**Why 90 seconds.** The upper bound of the call interval of a full room is `HOST_REPORT_FULL_S` (30 seconds). Once 30 seconds have
passed after the lease was pushed, the next call pushes it again. So `ROOM` is written at most once every 30 seconds, and the calls
sent right away while acceptances bunch up mostly do not write `ROOM`.

**Why 12 hours.** It is half of the one-day slack. Even if a room lives longer than a day, its items are pushed once every 12
hours, and the slack left in between is 12 hours. It is taken from `STORAGE_GRACE_S` so that no new constant is added.

## Alternatives

| Option | Content | Reason rejected |
|----|------|-----------|
| A | Raise the table capacity | The repository owner decided to stay within the Always Free allowance |
| B | DynamoDB auto scaling | It rises a few minutes later through alarms and does not absorb a join peak of a minute or so. Rising above the allowance is billed, and pinning it to the allowance leaves it nothing to do. This behaviour was not checked again against the AWS documentation |
| C | Make the `get_peers` polling interval 1 second | Only reads drop and writes stay. The worst case of a 16-person room (everyone waiting for acceptance) goes over even at 1 second, about 31 RCU per second. The polling interval stays at 0.5 seconds |
| D | The client batches acceptances and reports them at once | The connection after acceptance gets later, and the approval window calculation (ADR 0043) has to be redone |
| E | Reduce only the item `ttl` writes and keep writing `ROOM` every time | Writes drop, but the join conflicts while acceptances bunch up remain |
| F | `join_room` does not ConditionCheck `ROOM` | It reopens the race of joining a room locked between the pre-read and the write (ADR 0043) |

## Consequences

**Gained (estimated; checked with the same measurement after deployment).**

- The writes of the minute when a 10-person room fills drop from about 800 WCU to about 250 to 350. What remains are the writes for
  joining, candidate registration, pair confirmation and reclaim
- While acceptances bunch up, `host_report` hardly writes `ROOM`, so join conflicts drop
- The time one `host_report` spent writing item after item disappears, so the response gets faster

**Paid.**

- After the host dies, the room expires 90 to 120 seconds after the last call. Before, it was 120 seconds. "Within `ROOM_LEASE_S`
  after it stops signalling" still holds (5.1)
- The consecutive failures a full room tolerates after the last success are two in the worst case. Before, three. If the last success
  was a call that did not push the lease, the third call after it comes just before expiry, and if that one fails too the room ends
- Items of the same room can have different `ttl`s. "The same `ttl` after a renewal" of 6.5 goes away
- The worst-case reads stay. When nine in a 10-person room wait for acceptance together it was about 19 RCU per second (0.5-second
  polling, two candidates). It goes over if devices with many candidates are mixed in. That part relies on burst

**Not confirmed.**

- That the cause of the join conflicts is the `ROOM` write of `host_report`. Whether the conflicts drop in the same measurement after
  deployment shows it
