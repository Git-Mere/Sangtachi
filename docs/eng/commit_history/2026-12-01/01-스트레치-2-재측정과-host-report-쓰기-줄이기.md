# Stretch 2: re-measurement and fewer `host_report` writes (ADR 0046)

## What was done

- With the owner's approval the control server was deployed at commit `8ba1261` (ADR 0045). The smoke test and
  `tools/cp-deploy/verify.py` gave `VERDICT: pass`
- Measured again on the real table. A measurement copy of the server (only `MAX_PEERS` changed, bound to loopback only) ran briefly
  under `/tmp` on the instance
- The owner decided to keep DynamoDB within the Always Free allowance. A 16-person room does not fit in it, so `M` will be 10. The ADR
  for `M` and the constant change are the next commit
- The lease renewal of `host_report` writes only what changed (ADR 0046, `control_plane.md` 4.6 processing order step 4, 6.3 renewal
  row, 6.5 renewal targets)
  - `ROOM` is written only when the lock changed or the lease left is at most `ROOM_LEASE_S - HOST_REPORT_FULL_S` (90 seconds)
  - The other room items are pushed only when less than half of `STORAGE_GRACE_S` of `ttl` is left or the `ttl` could not be read
  - `expires_in_s` in the response is the lease left, and `room.renewed` is emitted only by a call that wrote `ROOM`

## Measurements (real table, CloudWatch one-minute sums)

| Measurement | Joins | Read RCU | Write WCU | Throttles |
|------|------|----------|----------|--------|
| 16 people, random join within 10 seconds, 10 rounds | Everyone in all 10 rounds, 1 retry | 35 to 85 | 314 to 469 | 0 |
| One `Query` of a 16-person room | - | 3 with 2 candidates, 4 with 8 (64 items, one page) | - | - |
| 16 people waiting for acceptance, 0.5-second polling for 60 seconds | 1,800 polls succeeded | 3,448 (about 57 per second) | 539 | 0 |
| 16 people, 1-second polling, near-real case, 5 rounds | Everyone. Median 3 to 4 seconds to `ready` | 274 to 285 | 1,399 to 1,487 | 0 |
| 16 people, 1-second polling, worst case | - | 1,893 (about 31.5 per second) | 798 | 0 |
| 10 people, random join within 10 seconds, 10 rounds | Everyone in all 10 rounds, 0 retries | 21 | 194 | 0 |
| 10 people, 0.5-second polling, near-real case, 5 rounds | Everyone. Median 3.5 to 4.5 seconds to `ready`, at most 8 | 189 to 202 | 777 to 831 | 0 |
| 10 people, 0.5-second polling, worst case, 2 rounds | - | 1,121 to 1,122 (about 18.7 per second) | 508 to 528 | 0 |
| One `Query` of an 8, 10 or 11-person room (before acceptance, 2 candidates) | - | 1 for 8, 1 for 10. 2 for 10 with 8 candidates | - | - |

"Near-real case" is the flow where players come in spread over 10 seconds, the host accepts 1 to 3 seconds after seeing a request,
and sends `host_report` right away on every acceptance. "Worst case" is every player polling for 60 seconds while waiting for
acceptance.

- Most of the writes were the per-item `ttl` renewal of `host_report` (7,570 `UpdateItem`s in the 16-person window)
- `internal` on `join_room` in the near-real case was 7 of 97 with 16 people and 10 of 45 with 10 people. Rounds without acceptance had
  0 of 90. The server's `internal_error` was 0, so they are transaction cancellations
- During one measurement, a minute with a one-minute sum of 913 WCU had one `TransactWriteItems` throttle, and that `host_report` ended
  as `internal`
- The measurement output and CloudWatch values are in `.prime/s2/`, which git ignores

## What was chosen and what was dropped

Options looked at with the owner. The decision and reasons are in ADR 0046.

- Raise the table RCU: dropped to keep the free tier
- Auto scaling: dropped because it reacts minutes late and above the allowance it is billed
- 1-second polling: it does not prevent the worst case, and the near-real case fits at 0.5 seconds too. 0.5 seconds stays
- Reduce only the item `ttl` writes: join conflicts would remain, so the `ROOM` writes were reduced too

## Changed tests

- Pure decision tables `RENEW_DUE`, `STALE` (`control-server/tests/test_host_report.py`)
- Operation rows `renew-not-due`, `renew-lock-change`, `renew-stale-only` (`test_ops.py`). Store row `renew-items-only` (`test_store.py`)
- Existing rows that looked at renewed items now first pull the item `ttl` down to a renewal target with the test harness's
  `age_ttls`
- 12 mutants added. 8 mutants that had gone stale after the ADR 0045 commit (`8ba1261`) changed `join_room` were updated to the current
  code. That commit's record says three mutants were killed, but the whole mutant runner was only run again this time.
  `pool-includes-host` was removed because the host's `VIP#` is always excluded from the free addresses, so it behaves like the original

## Verification

| What | Result |
|------|------|
| Server `pytest --store` | Pass |
| Server mutants `tests/mutate.py --store`, all | `VERDICT: pass` (606/606) |
| `scripts/test.ps1 -Full` | 0 failures |
| `docgate.py` | `VERDICT: pass` |

## Cross-model review

Codex (`gpt-6.1-sol`).

| Round | Lens | Result |
|------|------|------|
| 1 | The renewal rule (can a healthy room expire, can a lock be lost, can TTL delete a live room's items, races with join, confirm and reclaim), docs matching code, tests and mutants | 2 warnings |
| 2 | Check of the round 1 repair | 1 warning |
| 3 | Check of the round 2 repair | `LGTM - no blockers` |
| 4 | Final diff with this record added | 1 warning. The mutant count in the record is 12, not 13 |
| 5 | Check of the round 4 repair | `LGTM - no blockers` |

**Accepted.**

- The consecutive-failure sentence was wrong. Even if the last success was a call that did not push the lease, the third call after
  it is just before expiry and can still push. Changed to "if that one fails too, the next call comes after expiry" (4.6, ADR 0046)
- The deletion time in 6.5, "12 hours to one day after expiry", was inaccurate. An item at the boundary is deleted a little earlier
  than 12 hours after expiry, and an item pushed by a call that did not write `ROOM` a little later than one day. Changed to "about
  12 hours to a little over one day", and "more than 12 hours of `ttl` left" in "Why It Was Decided This Way" was fixed too
- That deletion time also covered `NONCE#`. `NONCE#` is not pushed, so it was narrowed to `PEER#`, `VIP#`, `NAME#` and `PAIR#`
