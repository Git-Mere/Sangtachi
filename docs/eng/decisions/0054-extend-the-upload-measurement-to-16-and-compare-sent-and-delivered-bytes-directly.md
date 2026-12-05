# 0054. Extend the upload measurement to 16 and compare sent and delivered bytes directly

- Status: Accepted
- Date: 2026-12-05
- Related: [`../roadmap.md`](../roadmap.md) Stretch 6, [`../experiments.md`](../experiments.md) chapter 7, [`../protocol.md`](../protocol.md) chapter 3, [ADR 0044](0044-host-cost-measurement-and-criteria-for-larger-rooms.md), [ADR 0047](0047-room-limit-raised-to-10.md), [ADR 0053](0053-measure-host-upload-every-second-on-the-player-side-interface.md)

## Context

ADR 0053 chose to measure the host upload at N 2–10 with the current product build. Before measuring, the repository owner chose to look past the limit to see how far upload grows.
Three more things were added to the measurement: per-player upload, the share of bytes Sangtachi adds, and confirming the upload from what the host sent, since the rig sits inside one home network.

While measuring, one premise of ADR 0053 did not hold. ADR 0053 said that if the tunnel loss from `A` to `G` in `G`'s player logs is near 0, what reached `G`
is taken as what the host sent. The actual loss was 0.2% at N = 4 and about 1.7–1.8% at N = 12 and 16. That loss nearly matched in number the host's send failures
(`tx_err_send`, `WSAEWOULDBLOCK`). This is consistent with most of the observed loss being datagrams the host could not send. Being totals, it cannot identify each missing datagram. The measurement is in [`experiments.md`](../experiments.md) chapter 7.

## Decision

The repository owner chose the following.

| Item | Choice |
|------|---------|
| N | 2, 4, 6, 8, 10, 12, 16 |
| Build | A measurement build of the current code with only `MAX_PEERS` and the `ROSTER` size check tied to it changed (16), made the same way as the ADR 0044 measurement build, for both the client and the measurement control server. This constant is not committed. The measurement server uses DynamoDB Local, so table capacity (ADR 0047) does not bind |
| Per-player values | Divide a window's mean and 1-second p95 by the number of players (N − 1) |
| Share Sangtachi adds | Take 64 bytes per datagram (outer IPv4 20, UDP 8, tunnel header 20, tag 16) as added bytes, and the outer IP bytes minus that as game bytes. The share is added bytes ÷ game bytes. This is an estimate. It is not measured inside the adapter, and control packet payloads and non-tunnel packets passing the bridge mix into the game bytes |
| Sent bytes and loss | Replaces the ADR 0053 loss condition. For each N, compare the loss counted by players (sum of the last `session.loss` in `G`'s player logs) with the host's send failures (sum of per-session `tx_err_send`). Record whether the two numbers agree. The difference is not an upper bound on connection loss, because `session.loss` does not count gaps at the start and end of a session. State that upload values are what the host succeeded in sending. Also record the host's `tx_datagrams` and `tx_bytes` with `G`'s veth counters over the whole run. Non-tunnel packets mix into the veth, so this is approximate |

## Alternatives

| Option | Description | Reason rejected |
|----|------|-----------|
| A | Stop at 10 as in ADR 0053 | The owner chose to see growth past the limit |
| B | Keep the loss condition | That loss nearly matches the host's send failures in number. It cannot be trusted as a measure of connection loss, so it is not used to filter the measurement |
| C | Add an inner adapter byte counter to the client | The product code changes (same as ADR 0053 alternative C). The bytes added per datagram are fixed by the protocol, so computing is enough |

## Consequences

**Gains.** Per-player upload up to 16 and the share Sangtachi adds come from the same run. The observed loss can be compared with the host's send failures.

**Accepted limits.**

- Comparing sent bytes and loss uses whole-run totals. It is not split per second
- Whether send failures come from bursts was not checked by aligning times
- N above 10 is from the measurement build. The product limit is 10 (ADR 0047)
