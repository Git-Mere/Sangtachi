# 0048. Stretch 3 does only the three admission control screens and the member count

- Status: Accepted
- Date: 2026-12-02
- Related: [`../spec.md`](../spec.md) FR-15, FR-17, [`../architecture.md`](../architecture.md) 3.5, [`../concurrency.md`](../concurrency.md) chapter 6, [`../roadmap.md`](../roadmap.md) Stretch goals, [ADR 0007](0007-gui-core-scope-qt.md), [ADR 0043](0043-room-admission-control.md)

## Context

The third item of the `roadmap.md` stretch goals, "GUI polish", must set its boundary with "advanced GUI" in the `spec.md` exclusion list before it starts.

Using the GUI after stretch 1 showed the following.

- While a player waits for the host to accept, the window shows only an empty member list and no explanation
- On the host screen, join requests sit in a box apart from the member list. The accept and reject buttons in that box fill the table cell and do not look like buttons
- The host does not know how much of the approval window is left
- The window does not show how many people are in the room and how many can join

## Decision

The repository owner decided.

1. **Stretch 3 does only the four items below.** The first three are FR-17 admission control screens, which FR-15 already includes. The fourth is part of the FR-15 member list
   - While a player waits for the host to accept, the status line says so. The console gives a guide with the same meaning
   - Join requests show as lines inside the member list. A cell merging the virtual IP cell and the connection state cell holds the seconds left and the accept and reject buttons. The virtual IP before acceptance has no use. The lock check box moves to the right of the own virtual IP line
   - The host sees the seconds left in the approval window for each request. The console also gives the seconds left in the request guide and in the room `help`
   - The current head count and `MAX_PEERS` show above the member list
2. **No polish (one style sheet for colors and margins, a large room code, copy feedback, colored state dots).** The exception is the accept and reject buttons. Rounded corners and padding make them look like buttons
3. **The player's wait display changes only the client.** The player already knows it from being in the stage that polls `get_peers`. The server does not change
4. **The seconds left count the host's approval window.** It starts when the host first saw the request (`protocol.md` chapter 11 Approval window). The player is not shown a number
5. **The button names are `Accept` and `Reject`.** The same word as the console command `reject`

## Alternatives

| Option | Content | Reason rejected |
|--------|---------|-----------------|
| A | Also do the polish | The owner decided to keep the current layout |
| B | Keep join requests in a separate box as now | People trying to join and people already in would be seen in two places |
| C | Put the buttons in a fourth column | The owner chose inside the connection state cell |
| G | Keep the virtual IP cell and put the buttons only in the connection state cell | The cell is narrow and squeezes the buttons. The virtual IP before acceptance has no use |
| D | Show the seconds left to the player too | The player's deadline (`get_peers` 60 s) and the host's approval window (45 s) differ in start and length, so the numbers would not agree |
| E | The server tells the player a "waiting for acceptance" state | The client already knows it. It would need a server change and a deploy |
| F | Name the button `Decline` | The word would differ from the console command |

## Consequences

**Gained.** The player knows why the screen is empty. The host answers requests and sees the time left in one list. No server change.

**Paid.**

- The player cannot tell "not accepted yet" from "accepted but the candidates have not arrived yet". The latter also shows the wait text. It is usually under
  a second, and one more `host_report` interval when the accept report fails
- The member list shows lines outside the roster (join requests). Their source is the host's last `host_report` reply
- `[gui]` recounts the seconds left on every poll. Rebuilding the table on that pass would remove a button being pressed, so only the text changes
