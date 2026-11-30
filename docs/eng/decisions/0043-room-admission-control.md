# 0043. Room admission control: host accept/reject and room lock

- Status: Accepted
- Date: 2026-11-30
- Related: [`../spec.md`](../spec.md) FR-15·FR-16·FR-17, [`../roadmap.md`](../roadmap.md) Stretch goals, [`../control_plane.md`](../control_plane.md) 1.2·4.3·4.6·5.1·6.3·6.4, [`../protocol.md`](../protocol.md) 5.7·Chapter 11, [`../architecture.md`](../architecture.md) 3.5·Chapter 8, [ADR 0006](0006-star-topology-no-relay.md), [ADR 0012](0012-server-reclaims-candidateless-peers.md), [ADR 0015](0015-refer-to-members-by-display-name.md)

## Context

Under the `control_plane.md` 1.2 trust assumptions, the only thing needed to enter a room is the `room_id`. A caller who knows or
guesses it joins, receives the host's candidates and becomes a game peer. The real participant gets `room_full`.

The existing defences only slow guessing.

- The room code space is 2^30 (2.1). That is small enough for online guessing
- The 6.4 rate limit is per source IP. Many IPs split it, and once the table is full new sources pass without a limit
- The control path is plaintext, so an observer on the same network simply reads the room code. A code leaked over a messenger is the same

Slowing guessing further does not cover a leaked code. So the goal is "even with the code, nobody gets in without the host's consent".

**The gate that already exists.** A participant does not receive the host's candidates before that pair's `PAIR#` exists (4.5). Only
the host's `host_report` `confirm` writes `PAIR#`, and it needs the host token (4.6). Today the host client automatically puts every
peer whose `ready` is false into the next `confirm`. Replacing that automatic step with a human acceptance turns a gate the server
already enforces into admission control.

## Decision

The repository owner chose the following for each point.

| Point | Choice |
|-------|--------|
| Accept | The host puts only peers a human accepted into `confirm`. On accept it calls `host_report` once immediately instead of waiting for the next period |
| Lifetime of an accept | An accepted peer stays in every `confirm` until it appears in the response's `confirmed` or is seen with `ready` true. Step 3 of the 4.6 processing order skips pairs without candidates yet, without an error |
| Reject | A new array `reject` in `host_report`. The server deletes that peer's seat with the same items as `departed`. It does not delete it if the pair's `PAIR#` already exists |
| Approval window | 45 seconds. Counted from when the host first sees that peer in a `host_report` response. If neither accept nor reject happens, the host rejects. The value lives in `protocol.md` Chapter 11 Timers |
| Room lock | A `lock` boolean in `host_report`. The host sends the current state on every call. A new `join_room` into a locked room does not reserve a seat and gets `room_locked` |
| `room_locked` and 6.4 | Not counted. Same reason as `room_full` and `name_taken`: it is only answered for a correct room code |
| Rate limit | Unchanged |
| "Waiting for acceptance" on the player side | No server change. The `CONTROL_PLANE_EXCHANGE_FAILED` sentence gains a note that the host may not have accepted or may have locked the room |
| Human controls | Console commands `approve <name>`, `reject <name>`, `lock`, `unlock`. The Windows GUI sends the same commands from buttons. The host may be a Linux console (`spec.md` C-1) |

The following were decided while moving the above into the documents.

- **The name in a command is turned into a `peer_id` when the command is received.** The table for that is the `peers` of the last
  `host_report` response. Names are unique in a room (`control_plane.md` 2.7). Everything after that uses the `peer_id`. FR-16's "names
  are not used to identify peers" is a rule for the protocol and validation. Where a human points at a member, names are used, as in
  the FR-15 display
- **Peers not accepted are not put in the roster (`ROSTER`).** Otherwise an unknown name appears in other players' member lists. The host
  screen shows join requests separately from the roster
- **While a `departed`, accept, or reject is unreported, or a peer with `ready` false exists, `host_report` uses the `HOST_REPORT_OPEN_S` interval
  even when the room is full.** The current rule is 30 seconds when full. If the accept of the peer that filled the last seat fails to
  report once, 30 seconds are lost and the calculation below breaks. If the response to a `departed` report is lost, the server has a free seat while the host's last response is full, so a request taking that seat would be seen only 30 seconds later
- **`room_locked` is 409.** It is the same kind of answer as `room_full` and `name_taken`
- **The lock is the `locked` attribute of the `ROOM` item.** Absent means false. The `ROOM` ConditionCheck of `join_room` also checks the
  lock. It closes the race of entering a room that gets locked between the pre-read and the write
- **An omitted `lock` means false.** The host sends the current state on every call, so the next call corrects a report that failed once

**Why 45 seconds.** The player's deadline is the 60-second `get_peers` deadline, counted on the player's clock from the
`register_candidate` success response. Even if the host accepts at the end of its window, the player must see `ready` before that
deadline. Three things delay the host side.

| Delay | Size |
|-------|------|
| Until the host first sees the request | At most `HOST_REPORT_OPEN_S` (5 seconds). Before the request took a seat there was a free seat, so that interval applies |
| When the accept report fails once | The next period, 5 seconds. This follows from the interval rule above |
| Until the player sees `ready` after the accept | The 0.5-second `get_peers` polling interval and a control-plane round trip |

60 − 5 − 5 − 0.5 = 49.5 seconds. The remaining 4.5 seconds are the margin for control-plane round trips.

## Alternatives

| Option | Content | Reason rejected |
|--------|---------|-----------------|
| A | A new server peer state `pending` that the host's approval changes | The server's candidate-disclosure rule already does this with `PAIR#`. No reason for one more state and transition |
| B | Use the existing `departed` for rejects | `departed` means "a peer whose session ended" (4.6). A rejected peer never had a session. The log's `by` also could not tell them apart |
| C | No approval window | A participant who registered candidates is not a server reclaim target (ADR 0012). Without an answer the seat stays until the room ends |
| D | A 60-second approval window | The host sees the request later than the player starts counting. "The host accepted but the player had already given up" happens |
| E | The `get_peers` response says "not accepted yet" | A server change. At first only the sentence changes |
| F | Add a server-wide failure budget, or block new sources when the rate-limit table is full | The first also blocks normal users' failure responses during an attack. The second is an option 6.4 already rejected. With admission control, finding a room no longer lets one in |
| G | Lengthen the room code | 2.1's reason, a value humans type, still holds. Length does not cover a leaked code |

## Consequences

**Gained.** Someone who knows the room code still does not receive the host's candidates or become a game peer unless the host
accepts. The server has no new state. The server changes are three: `reject`, `lock`, `room_locked`.

**Accepted limits.**

- Someone who knows the code can still take a seat and raise a request on the host's screen. The host rejects or locks the room. An
  unanswered request is rejected after the approval window (45 seconds) regardless of candidates, which frees its seat. Server reclaim
  of candidateless peers (90 seconds) remains a fallback for when the host cannot report
- An observer on the plaintext path still reads the room code and tokens. Reading an accepted peer's token lets it impersonate that
  peer. Control-plane TLS is a separate row of the `roadmap.md` stretch goals
- The 45-second calculation assumes control-plane requests finish within a normal round trip. One request is bounded at 9 seconds
  (`control_plane.md` 8.2). If both a pending request and the accept report take that bound, the player reaches its deadline and ends
  with `CONTROL_PLANE_EXCHANGE_FAILED`. The pair's `PAIR#` is written, and the host-side session ends at the punch deadline and returns
  the seat through `departed`
- The player sees a reject and a control-plane failure as the same failure code. When rejected the next `get_peers` is `unauthorized`
  and ends at once. Without an answer it ends after the approval window
- The approval window counts from before the player registers candidates. If the retry after a lost `join_room` response, STUN, and `register_candidate` retries all reach their bounds (68 seconds in total, `control_plane.md` 4.6 "Why 90 seconds"), the window can end and reject before the player starts polling. The host cannot see whether candidates exist in an element with `ready` false, so it cannot count from registration. If a person accepts within the window, the accept waits for registration. On the normal path registration finishes within a few seconds of STUN
- Every join needs a human accept. Test harnesses and field scripts also send `approve` to the host
