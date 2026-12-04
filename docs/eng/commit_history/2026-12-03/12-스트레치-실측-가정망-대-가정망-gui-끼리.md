# Stretch field batch: home-to-home 10 trials, Windows GUI-to-GUI admission flow

## What was done

- The remaining two items of `required-test.md` were run in one session with a friend. The friend's PC `F` (friend's home network) hosted and this PC (my home Wi-Fi) was the player
- The friend's kit is the `Release-p9` (`3f17618`) console executable plus `host.cmd` (passes the server and telemetry addresses), `collect.cmd` (bundles the logs),
  five VC++ runtime DLLs, and the GUI package. The console build carries only the server pin and links the VC++ runtime dynamically. The kit lives outside the repo at `C:\me\build\s5-field-temp\`
- The home-to-home 10 trials ran with the git-ignored `.prime/p9-field/field_pc_join.py`. The friend started the host once and ran `approve` for every request.
  The batch line `home-home` was added to `tools/tm-analysis/local/batches-s5.txt`
- Reports and raw data are in the git-ignored `field-test/2026-12-03/` (`home-home-s5.md`, `gui-accept.md`)
- Finished items were removed from `required-test.md`, and `plan.md` now leaves only the telemetry verdict

## Results

**Home-to-home 10 trials (2026-12-04 04:56~05:14 UTC).** 10/10 `CONNECTED`, every endpoint was the peer's public address. Telemetry upload failures
were 0 on both sides. The verdict values come from telemetry. The preliminary values seen in the logs are below.

| Side | RTT median (IQR) | Loss |
|------|------------------|------|
| This PC (player) | 65.5 ms (37.8~94.5), n = 57 | 0/348 |
| Friend (host) | 45.7 ms (34.1~83.9), n = 58 | 0/163 |

- This PC's RTT is higher than its log value of 25.3 ms in the same environment on 2026-11-23. The cause was not examined
- Time to connect (10.6~36.0 s) includes the friend's approval wait and is not compared
- The friend first ran the executable directly and it stopped with `args.invalid reason=missing_server`. It was restarted with `host.cmd`

**Windows GUI-to-GUI admission flow (05:17~05:20 UTC).** Pass. The friend's GUI hosted and this PC's GUI was the player. The friend saw the remaining seconds
of the join request row count down and pressed `Accept`, and the owner saw their own row in the member list. The player log shows `CONNECTED` and a `roster` line with two members,
and the local record is `establish` `OK`, `end` `CLOSED`. No screenshots were taken. The player's waiting-for-approval status line was not reported

## Review

- Cross-model review (GPT-6.1 Sol; numbers against raw logs, Korean-English parity, consistency with `plan.md`, `required-test.md`, `roadmap.md`, and the analysis tool README, public repo exposure)
  - Round 1 warn: `--load` in `plan.md` lacked `--batches`, so records would be assigned with the default batch file. Applied
  - Round 2: LGTM
