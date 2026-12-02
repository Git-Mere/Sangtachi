# 0049. Failures show a cause sentence without the code

- Status: Accepted
- Date: 2026-12-02
- Related: [`../spec.md`](../spec.md) FR-13, FR-15, [`../architecture.md`](../architecture.md) 3.5, chapter 8, [`../control_plane.md`](../control_plane.md) 4.1, 4.6, [ADR 0015](0015-refer-to-members-by-display-name.md), [ADR 0048](0048-stretch-3-is-admission-screens-and-member-count-only.md)

## Context

The failure a person saw was the `FAIL <code> <peer> <sentence>` line. The GUI status line showed that line as is. A single
`CONTROL_PLANE_EXCHANGE_FAILED` covered a missing room code, a full room, a taken name, a locked room, a host rejection, and a server outage,
so its sentence became a long one listing every case. A person could not tell what went wrong.

The client already receives the server's error code (`room_not_found` and so on). That code stayed only in the log's `control.result` and
did not reach the screen.

## Decision

The repository owner decided.

1. **People are not shown the failure code.** The GUI status line and the console screen show only the cause sentence. The code stays in the
   records, the log, and telemetry as is (FR-13). `spec.md` FR-15 "display of the per-stage code on failure" becomes "a sentence stating the
   cause on failure"
2. **The sentence of `CONTROL_PLANE_EXCHANGE_FAILED` splits by cause.** The cause is the server error code received and the operation that
   received it, or a lobby deadline. The table is the `architecture.md` chapter 8 failure sentence table. The other four also get short sentences
3. **A cause the server reported is stated as a fact.** A failure with only our observation still says what to do next
4. **On a console, the console client puts out the sentence as a guide line instead of the `FAIL` line.** When redirected it puts out the
   `FAIL` line as before. Scripts decide by that line. The `FAIL` line format does not change, only its sentence field is the new sentence
5. **A host rejection and an expired approval window are one sentence.** Both are the same rejection on the server

## Alternatives

| Option | Content | Reason rejected |
|--------|---------|-----------------|
| A | The console always puts out the `FAIL` line and only the GUI changes | People using a console host (Linux) are users too |
| B | Drop the `FAIL` line from the console entirely | Scripts (`lobby-check`, `session-check`, field tools) decide by that line |
| C | The server reports rejection and approval window expiry with different codes | It needs a server change and a deploy. What a person should do is the same for both |
| D | Show the code together with a short sentence | The owner said the code means nothing to people |

## Consequences

**Gained.** A person knows the failure cause at once. No server change.

**Paid.**

- The failure stage (FR-13 code) cannot be read from the screen alone. Diagnosis uses the log and the record file
- Even for the same `CONTROL_PLANE_EXCHANGE_FAILED`, the sentence field of the redirected `FAIL` line differs by cause. Scripts decide only by
  the first two words, so they are not affected
