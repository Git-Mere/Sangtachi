# `get_peers` polling interval to 1 second

## What changed

- [ADR 0052](../../decisions/0052-get-peers-polling-interval-raised-to-1-second.md). Owner approval (2026-12-03). The basis is the
  10-person room real-table measurement in the previous record (06) (the worst minute with 0.5-second polling was about 36.7 RCU per
  second)
- `protocol.md` 10.2 Rendezvous step 5 and the bound on the residual skew (polling interval 1 second, "a little over 1 second"), and the
  chapter 11 timer table to 1s
- `concurrency.md` chapter 8 outstanding requests and `control_plane.md` 4.5 drop the number and point to `protocol.md` chapter 11.
  4.5 already said "the numbers are not repeated here" while repeating them
- The polling row of the `control_plane.md` 7.6 capacity table (10 RCU/s) and the worst-case text (90 RCU/s). Added the measurement
  after `public_key` and the computed 1-second value (about 18.3 to 20.3 per second) to the
  measured values, and removed the line that was an unmeasured estimate
- The real-table items of the `roadmap.md` stretch 2 and 5 verification point to the polling interval instead of "every 0.5 seconds"
- Client `kGetPeersPollMs` 1000. The test that checks the value (`lobby: timer values match the documents`) checks 1000.
  One test that wrote 500 directly now uses the constant. Harness fake player `PEERS_POLL_S` 1.0. `tools/cp-deploy/verify.py --soak` polls every second, with
  its lower bound on polls adjusted to match
- The control server does not change. No deployment is needed

## Decisions

- The computed worst minute with 1-second polling is about 18.3 to 20.3 per second. 18.3 is polling alone (nine × 61 × 2 RCU =
  1,098). Reads outside polling were about 120 RCU per round in the 0.5-second measurement (the three-minute sum 2,297 to 2,298 minus
  2,178), and 20.3 is when all of them fall in the same minute. The upper end is a little over 20, so the remeasurement (`plan.md`)
  decides
- Added one round trip of a poll request to the punch start skew bound in `protocol.md` 10.2. The player waits the interval after a
  response before requesting, so seeing readiness takes the interval plus a round trip
- The old measurements in `control_plane.md` 7.6 (4-player soak, 10-player 18.7) stay as values from then, marked as 0.5-second and
  before `public_key`

## Verification

- `scripts/test.ps1 -Full`: 742 unit tests passed, 337 checks in `cli-check`, `e2e-check`, `lobby-check`, and `session-check` passed, 0 failed
- `control-server` `tests/test_harness.py` 187 passed, 9 skipped
- Document gate `VERDICT: pass`

## Review

- Cross-model review (GPT-6.1 Sol: changed numbers against the raw outputs, remaining 500 ms assumptions, the punch skew bound, mirrors)
  - Round 1 warn: the 22 RCU of reads outside polling subtracts the whole round's polls from one minute, so it is not a valid basis.
    Polls spill into the next minute. Fixed. Recomputed with the three minutes spanning a round and wrote 18.3 to 20.3
  - Round 1 warn: the punch skew bound left out the round trip of the poll request. Fixed
  - Round 1, two nits: 500ms in a test name, 0.5 seconds in a harness docstring. Fixed
  - Round 2: LGTM
