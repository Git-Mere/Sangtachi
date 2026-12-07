# Experiments

**This document holds measured results and their limits.** [`roadmap.md`](roadmap.md) owns what is measured when and the pass
conditions. [`field-test/required-test.md`](../../field-test/required-test.md) owns the measurements a human still has to do. The raw logs
are not published.

## 1. Notation

- Networks are written as pseudonyms. Public addresses and ports are not included. Times are written only to the date. The rationale is [ADR 0001](decisions/0001-no-direct-connection-fallback.md)
- Machines are written as `A`, `B`, `C`, `F`, and `G`. `A` is the repository owner's Windows machine, `B` the Windows machine of the friend who measured with the owner in chapter 2 and 3.1 (whether it is the same machine as `F` was not recorded), `G` the owner's Linux machine (`linux-prereq.md`), `C` the demo player's Windows machine, and `F` the Windows machine of the owner's friend
- In chapters 3 and 4, tunnel RTT is the `session.rtt` line of the client log ([`architecture.md`](architecture.md) chapter 9 Log Output). It is the `PING`/`PONG` round trip
- In chapters 3 and 4, loss is the `session.loss` line of the log. It is the value counted by the receiving side
- The values of 6.2~6.4 were produced by the analysis script from telemetry records, and figure 1 is a CloudWatch metric. 6.5 is from the client logs of the two machines. What is counted from which record belongs to [`tools/tm-analysis`](../../tools/tm-analysis/README.md)
- Medians and quartiles are computed by sorting the samples and interpolating linearly

## 2. Adapter MTU

The measurement that fixed the adapter MTU 1400 of [`protocol.md`](protocol.md) chapter 12.

| Item | Value |
|------|-----|
| Path | One path between two homes' Wi-Fi and home routers |
| Inner maximum size | `ping -f -l 1372` succeeded 4/4. `-l 1373` was refused because of DF. 1372 is the adapter MTU 1400 minus the IPv4 header 20 and the ICMP header 8 |
| Tunnel maximum size | Console `send 1 1452` arrived from B to A as one outer IPv4 packet of 1500 bytes. There were no IP fragments in the whole capture |
| Re-measured after sealing | Two machines under one Wi-Fi router (same LAN), both directions. A 1372-byte inner `ping` with DF set succeeded 4/4 and 1373 was refused. Its outer packet is 1464 bytes of IPv4. Console `send 1 1436` went as one outer IPv4 packet of 1500 bytes. There were no IP fragments in the whole capture |

**Paths this value does not cover.**

- The path between two homes was measured in only one direction (B to A), before the tag existed. Since the tag, only the same-LAN path was measured
- The outer packet is at most 1464 bytes (adapter MTU 1400 plus the tunnel header, tag, and UDP and IPv4 headers). If the path MTU is smaller than that, it goes as IP fragments because DF is not set. Whether fragments pass middleboxes and NATs was not measured
- Runs over a VPN and enterprise networks were not measured. Mobile tethering carried the chapter 3 session below, but its maximum size was not measured separately

## 3. Minecraft Session

### 3.1 First Session

The record of the first run of part of the [`roadmap.md`](roadmap.md) Phase 8 verification. The build is `field-kit-p7b`, the same tunnel build as the Phase 7 file transfer test.

| Item | Value |
|------|-----|
| Date | 2026-10-28 |
| Networks | A on network P (mobile hotspot), B on network L (school library wired LAN). The configuration of network L is unknown |
| Roles | A was the host and ran the Minecraft server. B was the player |
| NAT | On both sides the local address and the public address differed. On both sides the two STUN servers saw the same public endpoint |
| Establishment | Succeeded. Establishment time A 6484ms, B 7016ms (`setup_ms` of the local record file) |
| Session length | About 3 minutes 51 seconds from entering `CONNECTED` to `CLOSED`. Both sides ended by ending the process (`attempt.end reason=shutdown`) |
| Tunnel RTT | A 46 samples, median 82.4ms, interquartile range 65.7~126.9ms. B 45 samples, median 83.1ms, interquartile range 59.5~99.1ms |
| RTT maximum | Once on both sides at the same time, about 2.3 seconds. The other samples were below 300ms |
| Loss | Received by A 34/17303 (0.20%), received by B 25/18000 (0.14%) |
| Traffic | On the tunnel socket, A sent about 12.1MB and A received about 1.1MB |
| Human observation | Login and world entry succeeded. No delay or stutter was felt during play |

**What this session does not judge.**

- 30 minutes of continuous play (T-5). The session is shorter than 4 minutes
- The difference between the game-displayed latency and the tunnel RTT. The game-displayed value was not recorded
- The propagation time of block placement and chat
- The cause of the RTT of about 2.3 seconds. There is no data to tell which of the two networks it was

### 3.2 Second Session

The record of the part of the `roadmap.md` Phase 8 verification that two machines can do, run in one session. The owner ran it alone with A and G.

| Item | Value |
|------|-----|
| Date | 2026-11-01 |
| Build | `field-kit-p8` ([ADR 0036](decisions/0036-phase-8-minecraft-verification-kit.md)). G ran the Linux Release console and A the GUI distribution. A's distribution was built from the commit just before; the only difference between them is one Linux platform file |
| Networks | G on network P (mobile hotspot), A on network H (home Wi-Fi) |
| Roles | G was the host and ran the Minecraft server and a client. A was the player |
| NAT | On both sides the local address and the public address differed. On both sides the two STUN servers saw the same public endpoint |
| Establishment | Succeeded. Establishment time G 6266ms, A 7172ms (`setup_ms` of the local record file) |
| Session length | About 41 minutes 17 seconds from entering `CONNECTED`. Both sides ended with `TUNNEL_DROPPED` from the 60-second Wi-Fi cut below |
| Tunnel RTT | G 480 samples, median 83.1ms, interquartile range 66.8~144.0ms, maximum about 3.5 seconds. A 470 samples, median 80.1ms, interquartile range 64.3~136.2ms, maximum about 1.2 seconds |
| Loss | Received by G 2927/155959 (1.88%), received by A 222/124680 (0.18%). Includes what was lost during the two Wi-Fi cuts |

**Results.**

| Verification | Result |
|------|------|
| File transfer (NFR-2) | Passed. Before Minecraft, with the same build, 16 MiB went from A to G and both SHA-256 values matched. The receiver was a Python receiver with the same wire as `Test-Transfer.ps1` |
| 30 minutes of continuous play (T-5) | Passed. For about 34 minutes after both accounts joined, the server log had no disconnect and both sessions were `CONNECTED`. Then the Wi-Fi cut test followed |
| Game-displayed latency and tunnel RTT | Passed. Game-displayed latency 21 readings, median 72ms, interquartile range 71~74ms. Tunnel RTT over the same window of about 2 minutes 46 seconds, 33 samples, median 68.2ms, interquartile range 64.3~78.7ms. The verdict compares the two medians. The difference (game − tunnel) has median +3.3ms and interquartile range +0.6~+8.1ms. Each reading was paired with the single tunnel sample nearest in time (at most 2.1 seconds apart) |
| Block placement and chat | Passed. The owner saw them appear on both screens without noticeable delay |

**Wi-Fi cut behavior.** Recorded, not judged. A's Wi-Fi connection was dropped with `netsh wlan disconnect` and reconnected after the set time.
The connection was dropped; the radio was not turned off. Times were aligned by comparing both clocks against the same NTP server.

| Cut | Behavior |
|-----------|------|
| About 10 seconds | `ping` from G to A stopped for about 10.8 seconds. On A the tunnel came back about 0.7 seconds after reconnecting. Both sessions stayed `CONNECTED`. Minecraft paused briefly and then continued |
| About 60 seconds | About 20 seconds in, the Minecraft server dropped A's player with `Timed out` and A's screen showed a disconnect. About 50 seconds after the cut both sides wrote `session.failed code=TUNNEL_DROPPED`, matching the 50-second idle timeout ([`protocol.md`](protocol.md) chapter 11 Timers). A's GUI went to the lobby and showed `FAIL TUNNEL_DROPPED galaxyhost The connection to the other player was lost. They may have left, or the network is unstable.`. G stayed in the room. It does not rejoin after Wi-Fi returns; the player has to join again |

**Limits of this session.**

- The game-displayed latency was read as the avg of the min/avg/max that F3's Ping chart shows. It is an average over the chart window, not an instantaneous value, and the windows of neighboring readings overlap, so they are not independent
- The tunnel RTT window was cut from G's log. A's log lines carry no times. It is the round trip of the same session
- During the file transfer A wrote `socket.error op=sendto code=10035` (`WSAEWOULDBLOCK`) 265 times. The send buffer was full and those datagrams were dropped (`tx_err_send` 266), and TCP resent them. There were none during Minecraft play
- One session and one network pair. It is not the network pair between the demo player and the host. These two networks are used, with roles swapped, between the host and the owner in the demo of [ADR 0038](decisions/0038-put-the-demo-host-on-home-wi-fi.md)

### 3.3 Demo Rehearsal

The pre-demo rehearsal of the `roadmap.md` Phase 8 tasks ([ADR 0037](decisions/0037-one-rehearsal-before-the-demo.md)). It is the demo network pair set at that time. The demo networks changed afterwards ([ADR 0038](decisions/0038-put-the-demo-host-on-home-wi-fi.md)).

| Item | Value |
|------|-----|
| Date | 2026-11-02 |
| Build | `field-kit-p8`. The same two executables as 3.2. C used the same GUI distribution as A. The kit did not change, so the file transfer was not run again ([ADR 0036](decisions/0036-phase-8-minecraft-verification-kit.md)) |
| Networks | G on network P (the owner's mobile hotspot at school), C on network R (the demo player's home Wi-Fi). A was on network S (school wired LAN) and on the Wi-Fi of network P at the same time |
| Roles | G was the host and ran the Minecraft server. C and A were players |
| NAT | For both G and C the local and public addresses differed and the port changed too. On both sides the two STUN servers saw the same public endpoint |
| Setup | Succeeded. Setup time of the G–C session: G 6159ms, C 9204ms (`setup_ms` of the local record file) |
| Session length | About 10 minutes 14 seconds from entering `CONNECTED` for the G–C session. It ended `CLOSED` when C closed the window |
| Tunnel RTT | G 118 samples, median 199.0ms, interquartile range 192.3–209.3ms, max 319.0ms. C 122 samples, median 198.9ms, interquartile range 191.2–207.1ms, max 330.7ms |
| Loss | Received by G 0/29106, received by C 7/27069 (0.03%) |
| Human observation | C and A logged in to the Minecraft server and entered the world. C stayed about 5 minutes |

**Result.** The rehearsal passed. Creating a room, joining, and connecting to Minecraft all worked.

**Limits of this session.**

- The network state on the demo day is not judged. If conditions change in between, it first shows in the demo (ADR 0037)
- It is not 30 minutes of continuous play. C played about 5 minutes
- While A was on two networks at once, G switched A's endpoint between two addresses 27 times in about the first minute (`session.endpoint`). After that it stayed on one, and the loss on A's session was 9/33717. The cause was not examined

### 3.4 Rehearsal on the New Demo Networks

The rehearsal on the demo networks of [ADR 0038](decisions/0038-put-the-demo-host-on-home-wi-fi.md).

| Item | Value |
|------|-----|
| Date | 2026-11-02 |
| Build | `field-kit-p8`. The same executables as 3.3 |
| Networks | G on network H (the owner's home Wi-Fi), A on network P (mobile hotspot), C on network R, F on network W |
| Roles | G was the host and ran the Minecraft server. A, C, and F were players that joined with the GUI |
| Setup | Direct connection on all three pairs. Setup time at the host: F 5978ms, A 6654ms, C 6082ms (`setup_ms` of the local record file) |
| Session length | About 8 to 11 minutes. All three players ended with leave or by closing the window, and the host received `CLOSED` |
| Member list | All four members appeared as Connected in A's window. The rosters of C and F also carried all four members with connection bit 1 |
| Human observation | The three players logged in to the Minecraft server and entered the world. The server log has no player dropped by a timeout |

| Player | Tunnel RTT, G side | Tunnel RTT, player side | Loss, received by G | Loss, received by the player |
|--------|--------------------|-------------------------|---------------------|------------------------------|
| F | 129 samples, median 17.9ms, interquartile range 14.8–24.1ms, max 194.1ms | 129 samples, median 18.1ms, interquartile range 14.4–24.2ms, max 246.8ms | 0/42042 | 41/43426 (0.09%) |
| A | 117 samples, median 117.9ms, interquartile range 93.4–209.6ms, max 866.7ms | 119 samples, median 131.3ms, interquartile range 101.4–231.1ms, max 894.8ms | 35/42686 (0.08%) | 650/37610 (1.73%) |
| C | 98 samples, median 181.2ms, interquartile range 172.4–212.1ms, max 321.5ms | 98 samples, median 185.4ms, interquartile range 171.3–235.8ms, max 320.2ms | 1/18604 | 1/17637 |

**Result.** The rehearsal passed. Creating a room, joining, and connecting to Minecraft all worked.

**Limits of this session.**

- The network state on the demo day is not judged (ADR 0037)
- A's mobile hotspot at school had the widest RTT spread and the most loss. The signal on the demo day may differ
- Just before C entered Minecraft, G wrote `socket.error op=sendto code=11` (`EAGAIN`) 40 times. The send buffer was full and those datagrams were dropped. It is the same kind as `10035` in 3.2
- C's first start ended with a timeout of the subnet-overlap check ([Issue 0007](issue_history/0007-첫-기동의-서브넷-검사가-상한을-넘겼다.md)). C joined with the process started again

## 4. Member List and Disconnection

T-7 of the `roadmap.md` Phase 8 verification.

### 4.1 Three Machines

Same day, machines, and networks as 3.3. The host was a console started from the command line, so "with the GUI only" of `spec.md` T-7 is judged by 4.2.

| Item | Value |
|------|-----|
| Date | 2026-11-02 |
| Roles | G is the host (Linux console), C the player watching the member list (GUI), and A the player that is disconnected (GUI) |
| Deadline | The time the host learns of the disconnection plus one roster period (`roadmap.md` Phase 8 verification) |
| Times | The time the host learned is the receive time attached to G's log lines. C's log lines carry no times. The time C received the roster was bounded to a 5-second window by counting the 5-second `PING` timer lines after `CONNECTED` in C's log. For the same setup, the record-file times of C and G differed by 0.02 seconds |

| How A is disconnected | Host | C's member list | Verdict |
|-----------------------|------|-----------------|---------|
| Close A's window | Receives `CLOSE`, `CLOSED` | Within 1.9 seconds after the host learned, A changed to disconnected (connection bit 0). The line was removed in the next roster. A person saw it as "almost immediately" | Pass |
| End A with `taskkill /F` | `session.failed code=TUNNEL_DROPPED` on the idle timeout | Within 5 seconds after the host learned, A changed to disconnected. A person saw about 47 seconds after the kill | Pass |
| End the host | Normal shutdown | `CLOSED` 0.12 seconds later, `attempt.end reason=closed`. The window returned to the lobby | Pass |

**Limits of this measurement.**

- The first attempt, ended from the "Processes" tab of Task Manager, sent a close signal to the window and took the normal shutdown path. It is not counted
- The 47 seconds of the forced kill were counted by a person from the kill. The kill time is not in any log

### 4.2 GUI-Only Flow

The record of running the pass conditions of `spec.md` T-7 in one flow with two GUI machines. Both machines were started without command-line arguments.

| Item | Value |
|------|-----|
| Date | 2026-11-02 |
| Build | The `field-kit-p8` GUI distribution. Both machines used the same distribution |
| Networks | A on network P (mobile hotspot), F on network W (the friend's home Wi-Fi) |
| Roles | A is the host and F the player |
| Setup | Succeeded. Direct connection. On both sides the local and public addresses differed |

| Condition | Evidence | Verdict |
|-----------|----------|---------|
| The host creates a room and reads the code | The room code appeared in A's window | Pass |
| The player joins with that code | F entered `CONNECTED` | Pass |
| Both lists show the other's name | F's roster carried both members with connection bit 1. F appeared as Connected in A's window and A in F's window (the owner's observation, and F's observation relayed by the owner) | Pass |
| Disconnecting one side changes the other's list to disconnected | F closed the window (`attempt.end reason=shutdown`). A received `CLOSE`, went to `CLOSED`, and F's row was removed from A's list | Pass |
| A failure code is shown | F joined with a nonexistent room code. It received `room_not_found` and the window's status line showed `FAIL CONTROL_PLANE_EXCHANGE_FAILED` with the guidance sentence | Pass |

**Result.** T-7 passed. Together with 4.1, all T-7 conditions of the `roadmap.md` Phase 8 verification have been run.

**Also seen.** With the same two machines a room was created again, and A's Minecraft opened a single-player world to LAN. F joined at A's virtual IP and that port and stayed about 48 seconds. It connected over the tunnel without a separately started server.

**Limits of this measurement.**

- A's list was captured only after F's row was removed. The intermediate display with connection bit 0 was not recorded
- One network pair

## 5. Limits of the Telemetry Tables

These are the limits for reading the tables produced by the analysis script of `roadmap.md` Phase 9 ([`tools/tm-analysis`](../../tools/tm-analysis/README.md)). What is
counted and how belongs to that README. The results are in chapter 6.

**The `room_known` filter.**

- An attempt that is `OK` but whose `room_known` is not `true` drops out of both the successes and the denominator. Genuine records that arrived after the room item was deleted and
  records whose check read failed fall here ([`architecture.md`](architecture.md) 3.4 Room Check). Their count is written separately as "excluded OK"
- Failures are counted regardless of `room_known`, because a failure before establishment has no room to check. So fake failure records are not filtered and can raise the failure rate
- The check only sees whether the room exists. Fake records sent by someone who knows a live room code enter both the successes and the session values

**Lost records.**

- An attempt whose `establish` (send sequence number 0) was lost while later records arrived drops out of the attempt denominator. That attempt's loss count is at least 1, and any other gaps are added to it
- Losing the last record of an attempt or a whole attempt does not show in the loss count either
- If a session ends without an `end`, that session drops out of loss and session duration

**Jitter.** A record's `jitter_us` is one smoothed jitter value at the end of the interval (`architecture.md` chapter 9 Telemetry Upload). The jitter median in the tables is
"the median of end-of-interval smoothed jitters". It is not the median of differences of consecutive RTT samples. It is not compared with RFC 3550 jitter.

## 6. Connection Setup and Session Quality

These are the `roadmap.md` Phase 9 field measurements. The numbers in the tables are the values the analysis script ([`tools/tm-analysis`](../../tools/tm-analysis/README.md)) produced from the telemetry table. How to read them and their limits are in chapter 5. The graphs were drawn by [`tools/tm-plot`](../../tools/tm-plot/README.md) ([ADR 0042](decisions/0042-experiment-graphs-drawn-by-analysis-tool.md)).

### 6.1 Setup

| Item | Value |
|------|-----|
| Dates | 2026-11-19, 2026-11-23. The two controlled failures are 2026-11-17 |
| Build | Release console of commit `6e6f5e4`. The two controlled failures used commit `5f9f710`. Both ran without the virtual adapter (`--no-adapter`) |
| Trial | Start the player fresh and watch until `CONNECTED` or a failure code. When connected, hold 30 seconds, end, and rest 60 seconds. The statistical design belongs to `roadmap.md` Phase 9 |
| Loss | Only batches measured with the build that fixed the loss accounting are listed ([ADR 0041](decisions/0041-loss-accounting-starts-at-peer-connected-signal.md)). Batches measured before it were removed from the tables |

| Environment | Host | Player | Batches |
|------|--------|----------|------|
| Same LAN | G, network H | A, network H | 10 trials |
| Home network vs home network | F, network W | A, network H | 10 trials. The host was started once and kept for all 10 |
| Campus network vs home network | G, network H | A, network S | Two batches of 10 |
| Home network vs hotspot | G, network P | A, network H | 10 trials |
| Emulated destination-dependent mapping | A, network P | A network namespace on G, over network H ([ADR 0040](decisions/0040-emulated-destination-dependent-mapping.md)) | 10 trials |

### 6.2 Real Environments

| Environment | Successes/attempts | Player setup time median (interquartile range) | Host setup time median | RTT median (interquartile range) | Jitter median | Loss |
|------|-----------|------------------------------------------|-------------------------|--------------------------|-------------|------|
| Same LAN | 10/10, Wilson 95% 72.2~100.0% | 10641.0ms (10512.2~10730.5) | 6015.5ms | 18.7ms (10.5~40.6), n=120 | 9.6ms | 0/330 |
| Home network vs home network | 10/10, Wilson 95% 72.2~100.0% | 10945.5ms (10820.8~11059.0) | 6188.0ms | 25.3ms (18.7~57.4), n=120 | 7.7ms | 0/330 |
| Campus network vs home network | 19/20, Wilson 95% 76.4~99.1% | 10797.0ms (10718.5~10906.0) | 6170.0ms | 23.5ms (19.0~33.2), n=225 | 3.1ms | 1/623 (0.16%) |
| Home network vs hotspot | 10/10, Wilson 95% 72.2~100.0% | 10110.0ms (10070.0~10168.0) | 6259.0ms, n=9 | 79.7ms (65.9~106.4), n=113 | 8.6ms | 0/314 |
| Combined | 49/50, Wilson 95% 89.5~99.6% | 10750.0ms (10422.0~10875.0) | 6188.0ms | 27.7ms (18.9~65.8), n=578 | 6.6ms | 1/1597 (0.06%) |

- All 49 successes ended with `CLOSED`. The session duration median is 30.2 seconds
- Player and host setup times have different starting points and are not compared with each other ([`architecture.md`](architecture.md) chapter 9)
- The one gap seen as an empty seq is in home network vs hotspot. That trial's host `establish` did not arrive, so the host setup time has n=9

![Per-minute RTT by environment](../assets/phase9/rtt-per-minute.png)

Figure 1. Per-minute tunnel RTT by environment. The line is the per-minute median of the CloudWatch 1-minute resolution `Rtt` metric and the band is the interquartile range. It holds the samples of both devices. The horizontal axis is elapsed time in the batch, and the two campus batches are joined. The vertical axis is logarithmic.

![Player setup time by environment](../assets/phase9/player-setup-time.png)

Figure 2. Player setup time by environment. The box is the interquartile range, the middle line the median, and the whiskers the minimum and maximum. One dot is one successful attempt. Failed attempts have no setup time and are not included.

![Success rate by environment](../assets/phase9/success-rate.png)

Figure 3. Player success rate by environment with the Wilson 95% interval.

### 6.3 Comparison by Mapping Behavior

Attempts are split by observed mapping behavior, not by NAT type. `stun_same_endpoint` is whether the two STUN servers saw the same public endpoint. The host value is paired from the host `establish` of the same room.

| Batch kind | Player `stun_same_endpoint` | Host `stun_same_endpoint` | Successes/attempts |
|-----------|-------------------------------|-----------------------------|-----------|
| Real | true | true | 48/48 |
| Real | true | no pair | 1/1 |
| Real | false | true | 0/1 |
| Emulation | false | true | 0/10 |

- The one real failure is in campus network vs home network and is `HOLE_PUNCH_TIMEOUT`. In that attempt A got different public ports from the two STUN servers. Network S may have given a different mapping per destination, or changed the mapping between the two requests. These records cannot tell which. In the other 19 trials on the same network both servers gave the same port
- In the failed attempt, neither device confirmed any candidate address of the peer
- In all 50 real attempts the player's local address differed from its public address (`local_differs_public`). Same LAN (`same_lan`) is `true` only for the 10 same LAN trials
- The emulation is a controlled condition and is not counted in the real success rate (ADR 0040). In all 10 trials the player's two STUN ports differed, and neither side received a datagram from the peer

### 6.4 Controlled Failures

These are evidence of the failure handling path, not a failure rate ([`spec.md`](spec.md) A-2).

| Scenario | Result |
|----------|------|
| On G, block that user's outbound UDP except DNS, then join as the player | `STUN_DISCOVERY_FAILED`. Upload failures 0 |
| Create a fake host through the control-plane API, register one unresponsive documentation address as its candidate, then join from A | `HOLE_PUNCH_TIMEOUT`. Upload failures 0 |

### 6.5 Control Plane Outage

On 2026-11-17, with the commit `5f9f710` build, the control server and the telemetry service were stopped together for about 10 minutes (613 seconds) while a same LAN tunnel was up (NFR-3). The tunnel did not drop. On both sides the only state transition after `CONNECTED` is the final close by `quit`. Over about 630 connected seconds the RTT samples were A 122 and G 123, matching the about 126 expected from the 5-second period.

### 6.6 Limits

- There are four networks: H, W, S, and P. Ten trials run back to back on the same network on the same day are repeated measurements, not independent trials (`roadmap.md` Phase 9 statistical design). The results are not generalized to other NAT environments
- No real network that looked like destination-dependent mapping was found. That condition was measured only by emulation
- Home network vs home network kept the host running. Its setup time is under a different condition from the other batches, which started the host fresh each trial
- One other batch on the same network pair as home network vs hotspot was removed. During it, the phone providing the hotspot was used to watch video. Its RTT median was about 200ms. It was not confirmed that the video was the cause
- In home network vs home network, A had Tailscale on
- With only one real failure, no failure rate per mapping behavior can be stated

## 7. Host upload

The upload the host sends for each party size. These are guidance values, not verdicts. [`tools/host-cost`](../../tools/host-cost/README.md) owns what is counted and how. The decisions and rejected alternatives are [ADR 0053](decisions/0053-measure-host-upload-every-second-on-the-player-side-interface.md) and [ADR 0054](decisions/0054-extend-the-upload-measurement-to-16-and-compare-sent-and-delivered-bytes-directly.md).

### 7.1 Setup

| Item | Value |
|------|-----|
| Rig | The stretch 2 host cost rig ([ADR 0044](decisions/0044-host-cost-measurement-and-criteria-for-larger-rooms.md)). The host is `A`; players and Minecraft bots are in network namespaces on `G`. Same LAN, and `G` is on 5 GHz Wi-Fi |
| Build | A measurement build of commit `67c0f5b` with `MAX_PEERS` changed to 16 and the `ROSTER` size check tied to it adjusted. The measurement control server ran on DynamoDB Local |
| Load | For each N, a 5-minute gather window (bots stand near spawn) and a 5-minute roam window (bots walk in different directions and load chunks) |
| Upload | The bridge-side veth transmit counters on `G`, read every second. Outer IP bytes |
| Date | N = 2, 4, 6, 8, 16 were measured on 2026-12-04, and N = 10, 12 were measured again on 2026-12-05 |

- In the first run N = 10 and 12 failed because the players could not join. Meanwhile `G`'s Wi-Fi had moved from 5 GHz to 2.4 GHz, and the players' control-plane connections timed out. After it returned to 5 GHz, only those two were run again
- The window files and records of the two runs were merged and analyzed at once. The RTT of N = 10 and 12 was also compared with N = 2 of the first run

### 7.2 Results

Upload values are in Mbps. CPU is the share of one core used by the host process.

| N | Window | Mean | 1-s p95 | 1-s max | Per-player mean (kbps) | Per-player p95 (kbps) | Added bytes | CPU | Median RTT (vs N = 2), ms |
|---|------|------|---------|----------|--------------------|-------------------|-------------|-----|------------------------------|
| 2 | gather | 0.08 | 0.13 | 0.16 | 84 | 132 | 33.5% | 0.5% | 11.6 (+0.0) |
| 2 | roam | 0.11 | 0.14 | 0.18 | 108 | 135 | 34.5% | 0.7% | 14.0 (+0.0) |
| 4 | gather | 0.22 | 0.34 | 0.49 | 75 | 112 | 34.0% | 1.1% | 8.4 (−3.2) |
| 4 | roam | 0.37 | 0.43 | 2.81 | 124 | 144 | 36.6% | 2.0% | 10.8 (−3.3) |
| 6 | gather | 0.40 | 0.54 | 0.79 | 79 | 107 | 33.3% | 1.4% | 24.9 (+13.3) |
| 6 | roam | 1.07 | 3.73 | 5.78 | 214 | 747 | 21.7% | 2.3% | 8.8 (−5.2) |
| 8 | gather | 0.52 | 0.83 | 1.09 | 74 | 119 | 33.9% | 1.4% | 6.8 (−4.8) |
| 8 | roam | 1.70 | 6.41 | 8.90 | 243 | 915 | 22.2% | 2.7% | 11.7 (−2.3) |
| 10 | gather | 0.67 | 1.01 | 1.49 | 74 | 112 | 33.9% | 1.6% | 10.2 (−1.4) |
| 10 | roam | 2.39 | 6.36 | 9.53 | 265 | 707 | 23.8% | 3.5% | 10.4 (−3.6) |
| 12 | gather | 0.79 | 1.23 | 1.88 | 72 | 112 | 34.2% | 2.0% | 7.7 (−3.9) |
| 12 | roam | 3.29 | 7.53 | 13.06 | 299 | 685 | 22.5% | 4.0% | 10.9 (−3.2) |
| 16 | gather | 1.11 | 1.67 | 2.89 | 74 | 112 | 33.6% | 2.3% | 12.7 (+1.1) |
| 16 | roam | 3.73 | 8.60 | 9.47 | 248 | 573 | 25.1% | 5.5% | 9.1 (−4.9) |

- **Standing still, it is about 75 kbps per player and nearly constant regardless of party size.** The 1-second p95 is about 110 kbps per player
- **Moving around, from N = 6 the per-player mean is 0.21–0.30 Mbps and the 1-second p95 jumps to 0.57–0.92 Mbps.** This is the moment chunks are loaded. At N = 2 and 4 the per-player mean is a small 0.11–0.12 Mbps and the p95 0.14 Mbps. With 16 people the whole host's 1-second p95 is 8.6 Mbps and its 1-second maximum 9.5 Mbps. The largest 1-second maximum was 13.1 Mbps at N = 12
- The per-player p95 drops a little after N = 8. This looks like each bot's burst not landing in the same second. It was not confirmed
- **The bytes Sangtachi adds are estimated at about 22–37% of the game bytes.** Computed as 64 bytes added per datagram. The share is high because datagrams are small. The gather window is about 33–34%. The roam window is about 35–37% at N = 2 and 4, and about 22–25% from N = 6, where many chunks are loaded. Only the fixed bytes are subtracted, so control packet payloads and non-tunnel packets passing the bridge mix into the game bytes
- CPU is 5.5% of one core in the 16-person roam window
- RTT was more than 10 ms above N = 2 only in the N = 6 gather window. The roam window of the same N and larger N were not, so this is taken as Wi-Fi noise. It was not confirmed

### 7.3 Sent bytes and loss

For each N, the host log and `G`'s counters were compared over the whole run. The host's sent datagrams and `tx_bytes` count only successful `sendto` calls. The veth bytes are the veth bytes
minus 14 Ethernet, 20 IPv4, and 8 UDP bytes per packet. TCP control-plane responses and broadcasts also pass the veth, so this is approximate. Host send failures are the sum of per-session
`tx_err_send`, and the loss counted by players is the sum of the last `session.loss` in `G`'s player logs.

| N | Datagrams the host sent | `G` veth packets | veth bytes vs host `tx_bytes` (approx.) | Host send failures `tx_err_send` | Loss counted by players |
|---|------|------|------|------|------|
| 2 | 35,538 | 35,667 | 100.12% | 0 | 0/35,531 (0.00%) |
| 4 | 114,637 | 114,933 | 100.06% | 243 | 243/114,857 (0.21%) |
| 6 | 205,302 | 205,588 | 100.02% | 1,027 | 1,103/206,260 (0.53%) |
| 8 | 314,072 | 314,593 | 100.05% | 2,313 | 2,313/316,325 (0.73%) |
| 10 | 443,543 | 444,212 | 100.04% | 4,282 | 4,282/447,786 (0.96%) |
| 12 | 580,439 | 581,319 | 100.05% | 10,655 | 10,655/591,013 (1.80%) |
| 16 | 744,449 | 745,501 | 100.04% | 12,836 | 12,875/757,209 (1.70%) |

- **The loss counted by players nearly matches the host's send failures in number.** The two numbers are equal at N = 2, 4, 8, 10, 12 and differ by 76 at N = 6 and 39 at N = 16. Every failure is `socket.error op=sendto code=10035` (`WSAEWOULDBLOCK`). The host socket's send buffer was full, so that datagram was not sent. Host `A` is on Wi-Fi
- The remaining difference (76 at N = 6, 39 at N = 16) is not an upper bound on connection loss. `session.loss` does not count gaps at the start and end of a session (`protocol.md` 4.5), while `tx_err_send` counts the whole session. The two counters only show they are consistent with send failures being most of the loss. The veth totals also roughly match what the host sent
- The upload values in 7.2 are what the host **succeeded** in sending. The number of datagrams the host tried to send is about 1.7% higher at N = 16 over the whole run. The sizes of the failed datagrams are unknown, so the attempted bytes and Mbps are left undetermined
- Send failures grow with party size (0.2% at N = 4, 1.8% at N = 12). Most happened outside the measurement windows, while players and bots were joining (about 30 seconds before the gather window). That is 9,483 of 12,836 at N = 16. In the gather window they were 0 at every N
- When N = 10 and 16 were run again on 2026-12-06 with the same code without setting `SO_SNDBUF`, there were no send failures. The cause was not determined ([issue 0010](issue_history/0010-업로드-측정에서-호스트-sendto-가-wsaewouldblock-으로-실패했다.md))

### 7.4 Limits

- The values are for the Minecraft bot load. Human play, other games, and heavily modded servers differ
- On one LAN there is no narrow limit like a home connection. How many people it takes for RTT and loss to worsen under a narrowed upload was not measured
- N above 10 is from the measurement build. The product limit is 10 ([ADR 0047](decisions/0047-room-limit-raised-to-10.md))
- 7.3 uses whole-run totals. It is not split per second
- The phase where players and bots join was not a window, so it is not in 7.2. In that phase the 1-second upload at N = 16 was 16 to 25 Mbps for about 20 seconds
- Loss and host send failures were compared only as totals. This is consistent with send failures being most of the loss, but cannot attribute each datagram. These values come from a rig whose host is on Wi-Fi, so a wired host may differ
