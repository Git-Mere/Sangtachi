# 0053. Measure the host upload every second on the player-side interface

- Status: Accepted
- Date: 2026-12-04
- Related: [`../roadmap.md`](../roadmap.md) Stretch goals, [`../experiments.md`](../experiments.md), [`../protocol.md`](../protocol.md) chapters 3·4, [ADR 0006](0006-star-topology-no-relay.md), [ADR 0044](0044-host-cost-measurement-and-criteria-for-larger-rooms.md), [ADR 0047](0047-room-limit-raised-to-10.md)

## Context

With the relay-free star, all game traffic between players also passes through the host (ADR 0006). More players mean more host upload,
and on a home connection the upload can run short before the CPU does.

ADR 0044 chose to record the total host upload without judging it. The only value left from that is `tx_bytes` divided by the process lifetime.
A mean cannot say whether a connection holds. A connection runs short in brief bursts, such as when chunks are first loaded. Telemetry
`bytes_out` uses 60-second intervals and flattens those moments.

## Decision

The repository owner chose the following.

| Item | Choice |
|------|---------|
| Claim | Guidance. Record "with N people the host upload is this much on average and this much in bursts". No pass or fail |
| Resolution | 1 second |
| Where to measure | The product code does not change. An external sampler reads the OS interface byte counters |
| Rig and load | The ADR 0044 rig as is (host on machine `A`, namespace players on machine `G`, the gather and roam windows of the Minecraft bots) |
| N | 2, 4, 6, 8, 10. The top is the current limit (ADR 0047) |

The following were decided while carrying out the above.

- **The sampler runs on `G`, not `A`.** It sums the transmit-side counters (the direction into the namespace) of the veths attached to `G`'s bridge.
  `A`'s NIC counters mix in the measurement script's SSH and Windows background traffic. Only traffic for that namespace passes a veth
- **Bytes are datagram sizes counted from the outer IP header.** Subtract the 14-byte Ethernet header per packet from the veth `tx_bytes`. This is
  the same layer as connection speed ratings
- **Three values for each N and window.** The mean, the 95th percentile of the 1-second values, and the maximum of the 1-second values. A 1-second value is the byte difference of two neighboring samples divided by their time difference.
  The percentile is chosen by nearest rank
- **When no value can be given.** When there is no sample within 2 seconds of either window edge, the time does not increase, or a counter decreases. This is the same rule as the ADR 0044 CPU samples.
  One more is added. If two neighboring samples are more than 2 seconds apart, the resolution is not 1 second, so no value is given
- **Check that the sampler started.** If two samples are not written within 15 seconds after the players start, that N fails. If the file collected after the measurement has fewer than two samples, that N's upload values are recorded as missing
- **Results go in [`experiments.md`](../experiments.md).** The CPU and RTT of the same run are recorded too, using the ADR 0044 judging tool, and the tunnel loss from `A` to `G` from the player logs
- **The build is the current product build.** With the limit at 10, the ADR 0044 measurement build is not needed

## Alternatives

| Option | Description | Reason rejected |
|----|------|-----------|
| A | Keep the process-lifetime mean | It cannot see brief bursts |
| B | Use the 60-second telemetry `bytes_out` | The same. Bursts within 60 seconds are buried in the mean |
| C | Have the client print the byte counters every second | The product code changes. The same reason ADR 0044 did not add CPU instrumentation |
| D | Read `A`'s NIC counters | Traffic unrelated to the measurement mixes in |
| E | Set a pass criterion (for example, holds on a 10 Mbps connection) | There is no basis to set one before measuring. The owner chose guidance |

## Consequences

**Gains.** The host upload needed for each party size can be given as a mean and as bursts.

**Accepted limits.**

- The values are for the Minecraft bot load. Human play, other games, and heavily modded servers differ
- A little non-tunnel traffic also passes the veth: control-plane responses and STUN responses when a player joins, and broadcasts such as ARP that the bridge floods to every veth. Broadcasts are not IP datagrams, so subtracting the header does not make them right. Windows start after all players are connected and the bots have spawned, so this is taken as small, and the values are approximate
- Window times use `A`'s clock and sample times use `G`'s clock. Both machines are assumed to use NTP, and they are not aligned. Windows are 5 minutes, so sub-second skew barely changes the mean
- The rig is on one LAN, so there is no narrow limit like a home connection. The sampler counts what **reaches** `G`. If the same run's tunnel loss from `A` to `G` (`session.loss` in the player logs on `G`) is near 0, this is taken as equal to what the host sent. On a real home connection narrower than this value, it shows up as delay and loss
