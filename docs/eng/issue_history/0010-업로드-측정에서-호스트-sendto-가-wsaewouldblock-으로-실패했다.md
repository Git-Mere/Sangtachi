# 0010. The host's `sendto` failed with `WSAEWOULDBLOCK` in the upload measurement

- Status: Unresolved
- Found: 2026-12-04
- Related: [`../experiments.md`](../experiments.md) 7.3 Sent bytes and loss, [`../protocol.md`](../protocol.md) chapter 6, [ADR 0054](../decisions/0054-extend-the-upload-measurement-to-16-and-compare-sent-and-delivered-bytes-directly.md), [`../commit_history/2026-12-05/01-스트레치-6-호스트-업로드-측정-결과.md`](../commit_history/2026-12-05/01-스트레치-6-호스트-업로드-측정-결과.md), [`../commit_history/2026-12-06/01-호스트-송신-실패-재측정.md`](../commit_history/2026-12-06/01-호스트-송신-실패-재측정.md)

## Symptom

In the stretch 6 upload measurement (2026-12-04, 12-05), `sendto` on host `A` (Windows, Wi-Fi) failed with `socket.error op=sendto code=10035` (`WSAEWOULDBLOCK`) and dropped the datagram. Over the whole run this was 0.2% at N = 4, 1.8% at N = 12, and 1.7% at N = 16. The loss counted by players nearly matched these failures in number.

The same error also appeared when sending a large file through the tunnel ([`../experiments.md`](../experiments.md) 3.2 Second Session). This document covers only the failures in the upload measurement.

## Investigation

| Suspected | Observed | Verdict |
|-----------|-------|------|
| The host's Wi-Fi could not drain the upload | The 1-second maximum in the measurement windows was 9.5 Mbps at N = 16, which looked like headroom. But aligning the failure times in the host log with `G`'s 1-second upload samples showed that most failures happened outside the measurement windows, while players and bots were joining (about 30 seconds before the gather window). That is 9,483 of 12,836 at N = 16. In that phase the upload was 16 to 25 Mbps and 1,900 to 3,400 packets per second for about 20 seconds, and 200 to 700 sends failed in each of those seconds. Failures in the gather window were 0 at every N | The measurement windows alone could not decide it |
| Failures come in bursts | At N = 16 up to 93 failure lines carry the same 1 ms log time. The log time is what the run script added to each line. The median upload of 1-second sample intervals (between two adjacent samples) containing failures was 8.7 Mbps, and of intervals without failures 1.8 Mbps | They happen at moments of high upload |
| The default send buffer is small | The client does not set `SO_SNDBUF`. The applied value on 2026-12-06 was 65,536. On 2026-12-06 a measurement build ran 1 MiB (1,048,576) and the default back to back on the same day at N = 10 and 16. Table below | Failures did not reproduce even with the default. Buffer size alone does not explain them, and the effect of a larger buffer cannot be separated |

These are the 2026-12-06 runs. The client and control-server code is the same as the commit of the 12-04 measurement (`67c0f5b`). The measurement build is a copy that changes `MAX_PEERS` to 16, sets `SO_SNDBUF` only when the environment variable `SANGTACHI_SNDBUF` is present, and logs the applied value. The rig and windows are the same as [`../experiments.md`](../experiments.md) 7.1 Setup.

| Applied `SO_SNDBUF` | N | Sum of `tx_err_send` | Datagrams the host sent | Roam 1-second max (Mbps) | Joining-phase 1-second max (Mbps) | Median RTT gather / roam (ms) |
|---|---|---|---|---|---|---|
| 1,048,576 | 10 | 0 | 445,977 | 10.1 | 29.8 | 6.0 / 6.2 |
| 1,048,576 | 16 | 0 | 893,526 | 18.6 | 49.2 | 5.1 / 6.5 |
| 65,536 | 10 | 0 | 458,097 | 9.9 | 28.3 | 5.0 / 7.4 |
| 65,536 | 16 | 0 | 816,072 | 12.3 | 41.2 | 5.4 / 8.4 |

- In the default runs, the loss counted by players was 0/458,058 at N = 10 and 1/816,009 at N = 16. The player logs of the 1 MiB runs did not survive, because the later runs overwrote the same folder
- That day `A` was on 5 GHz, channel 157, 802.11ac, link 866.7 Mbps, signal 89%. `A`'s link state on 12-04 was not recorded

## Cause

**Confirmed.** The failures are `WSAEWOULDBLOCK` returned by `sendto` when the send buffer of the non-blocking socket was full. With the same code, runs that did not set `SO_SNDBUF` had no failures on 2026-12-06 even with a larger upload. The applied value that day was 65,536. The applied value on 12-04 and 12-05 was not recorded.

**Inferred.** On 12-04 and 12-05, network conditions on the host side (`A`'s Wi-Fi link or channel congestion) probably drained the buffer more slowly. On 12-04 `G`'s Wi-Fi moved to 2.4 GHz for about 5 minutes ([`../experiments.md`](../experiments.md) 7.1). The link state of that day is missing, so this was not confirmed.

## Handling

The repository owner decided to record it and stop investigating. The specification is unchanged. `SO_SNDBUF` uses the default, and a failure is counted as `tx_err_send` and dropped ([`../protocol.md`](../protocol.md) chapter 6). The measurement build was not committed. The raw data is in the git-ignored `.prime/s6/` and `.prime/s7/`.

## Result

It did not reproduce and the cause was not determined. If the same symptom appears again, record `A`'s Wi-Fi state (band, channel, link rate, signal) for that run.
