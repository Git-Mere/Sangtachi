# 0045. Larger rooms: change the join criterion and reduce join contention

- Status: Accepted
- Date: 2026-11-30
- Related: [ADR 0044](0044-host-cost-measurement-and-criteria-for-larger-rooms.md), [`../control_plane.md`](../control_plane.md) 2.5·6.3·7.6·8.3, [`../roadmap.md`](../roadmap.md) Stretch Goals

## Context

ADR 0044's host cost measurement passed every N up to 16. With that candidate, concurrent join was measured on the real table. A copy of
the measurement server ran on the EC2 instance's loopback, and the players called `join_room` at the same moment and followed the 8.3
retry (1 second apart, 3 attempts in total).

| Measurement | Result |
|------|------|
| N = 16, simultaneous (60 seconds between rounds) | All 10 rounds failed. 5 to 8 of 15 per round. Write throttling in that period was 0 |
| N = 12, simultaneous | All 10 rounds failed. 5 to 8 of 11 |
| N = 16, at random times within 10 seconds | Everyone joined in 9 of 10 rounds. The cause of the one failure (conflict or throttling) could not be told apart |

**The simultaneous failures are transaction conflicts.** The same happened while throttling was 0. Every new join does a ConditionCheck
on `ROOM` (6.3), so joins into the same room that overlap are canceled. The retry interval is fixed, so the failed joins crowd in
together again on the next attempt.

**One join consumes a lot of write capacity.** In the random-time measurement, one round (15 players) used about 1,400 to 1,670 WCU
per minute. The table has WCU 20, 1,200 per minute. During that run, 12 transactions were throttled across 7 minutes. The current
server walks the pool from the lowest address and sends one transaction per address (2.5). A join into a room that already has k
players enters after k transactions whose `VIP#` condition failed. Canceled transactions also consume write capacity. With 15 players
that is over 100 transactions. This explanation is an estimate that matches the consumption; the transactions were not counted directly.

The measurement throttled the production table. The first run, with no pause between rounds, used up the burst capacity, and the
random-time run above also throttled. Real joins on the deployed server may have failed in that time.

## Decision

The repository owner chose the following.

**1. Change the concurrent join criterion.** ADR 0044's "N − 1 players at the same moment" becomes the row below. The other criteria and
the rule for choosing M stay.

| Criterion | Measure | Pass |
|------|------|------|
| Join | N − 1 players each send their first `join_room` at a random time within 10 seconds. Retries follow 8.3 unchanged. Ten times on the real table, 60 seconds between rounds | Everyone joins in every round, and write throttling during the measurement is 0 |

**This criterion was changed after seeing results.** That is what ADR 0044 tried to avoid. The reason for the change is that N − 1 joins
at the same moment are not the shape of real arrivals. People get the room code and join over a few seconds. The old criterion's results
stay in the table above. The throttling condition is new. If the measurement throttles the production table, the head count cannot
be raised on that basis.

**2. Reduce join contention before measuring again.**

| Part | Change |
|------|----------|
| Server address assignment (2.5) | Read the room once with `Query(pk)` instead of a `ROOM` GetItem. Pick at random one of the free addresses (the pool minus the `VIP#` items in that result) and claim it. If it was claimed meanwhile, drop it and pick again at random. The attempt cap stays the pool size. With no free address, `room_full` |
| Client retry (8.3) | The retry interval of `create_room`, a new `join_room`, and `register_candidate` becomes a random value from 0.5 to 1 second. The three share one retry timer. The upper bound is the current 1 second, so time calculations that assume a 1-second interval still hold |

After the change, measure again with the criterion above. Decide M from that result.

## Alternatives

| Option | Description | Reason rejected |
|----|------|-----------|
| A | Keep the simultaneous criterion and step down | N = 12 also failed. Joins at the same moment are not the shape of real arrivals |
| B | Raise WCU temporarily during the measurement | The cost of one join stays, so the throttling risk in real use remains |
| C | Randomize only the starting address of the pool walk | When the room is nearly full it still walks several addresses |
| D | The server retries a conflicted transaction internally | One request gets longer and interacts with the client time limits in 8.2 |
| E | Spread the retry interval beyond 1 second | The upper-bound calculations that assume 1 second (4.6 "Why 90 seconds", ADR 0043's approval window) would have to be redone |

## Consequences

**Gained.** One join usually ends in one transaction. Failed retries crowd in together less.

**Paid.**

- The pre-read of `join_room` grows from a GetItem to a Query. The larger the room, the more read capacity it uses
- Addresses no longer come out in join order. They differ between runs even for the same room
- Conflicts from the `ROOM` ConditionCheck remain. Many joins at the same moment can still fail
