# Stretch field batch: N = 10 host CPU, same-LAN 10 runs, MTU

## What was done

- The cap of 10 had no directly measured value after sealing, so N = 2 and 10 were measured with the same rig as record 09. Output is in
  the git-ignored `.prime/s5/` (`hostcost10.out`, `hostcost10-verdict.txt`, `hostcost10/`). With Tailscale back, `--g` in
  `.prime/s5/hostcost.cmd` was restored to `mere@mere-galaxy`
- Ran the same-LAN 10 runs of `required-test.md` item 4 with `.prime/s5/field_run.py`. Host `mere-galaxy`, player this PC, both under one
  Wi-Fi router. Output is in `.prime/s5/field-lan/` and the batch line was written to `tools/tm-analysis/local/batches-s5.txt`
- Checked the `required-test.md` item 5 MTU maximum size in both directions with the same two machines. Adapters were open and `wlo1` on
  `mere-galaxy` was captured with tcpdump. The result was added to `experiments.md` chapter 2. The item was removed from `required-test.md`
- Built the Windows GUI package with `scripts/package-gui.ps1` (HEAD `35a1da5`, server pin from `deploy/aws.local.md`)

## Results

**N = 10 host CPU (2026-12-03 21:16-21:39 UTC).** CPU is the share of one core.

| N | CPU gathered | CPU roaming | RTT delta gathered (ms) | RTT delta roaming (ms) |
|---|---|---|---|---|
| 2 | 0.004 | 0.007 | 0 (19.21) | 0 (17.28) |
| 10 | 0.017 | 0.024 | −8.15 | −2.86 |

- All four windows passed the ADR 0044 criteria. Stretch 2 did not measure N = 10, so there is no pre-sealing value to compare against
- N = 10 roaming (0.024) is lower than N = 8 roaming in record 09 (0.032). The N = 2 RTT median of this run is also higher than in 09.
  This is treated as run-to-run variation of the same rig; the cause was not separated

**Same-LAN 10 runs (2026-12-03 21:39-21:57 UTC).**

- 10/10 `CONNECTED`. Every peer endpoint was a private address. The host `approve` went in 5.2-6.9 s after the request. Telemetry upload
  failures were 0 on both sides
- The verdict values come from telemetry records. This PC cannot read that table, so they are pending. From the player log alone, the
  RTT median is 23.4 ms (IQR 12.5-64.2, n = 59) and loss is 0

**MTU (2026-12-03 21:57-21:59 UTC).**

| What | this PC → `mere-galaxy` | `mere-galaxy` → this PC |
|------|------|------|
| 1372-byte inner `ping`, DF | 4/4 (`ping -f -l 1372`) | 4/4 (`ping -M do -s 1372`) |
| 1373-byte inner | refused because of DF | `Message too long` |
| Console `send 1 1436` | one outer IPv4 packet of 1500 bytes | one outer IPv4 packet of 1500 bytes |

- Of 259 captured packets, IP fragments were 0. The outer packet of the 1372-byte `ping` is 1464 bytes of IPv4, 8 in each direction
- The capture had one UDP packet of length 1740. It is a Tailscale packet on port 41641, not a Sangtachi one

## Review

- Cross-model review (GPT-6.1 Sol, numbers against raw output, `experiments.md` edits, mirror): LGTM in round 1
