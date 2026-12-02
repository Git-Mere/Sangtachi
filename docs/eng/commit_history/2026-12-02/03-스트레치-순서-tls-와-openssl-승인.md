# Stretch order: control-plane TLS becomes 4 and encryption becomes 5, OpenSSL approved

## What changed

- The order table in `roadmap.md` Stretch goals now has five rows. Item 4 is control-plane TLS and item 5 is encryption and peer authentication. The reason 4 comes first is written down
- OpenSSL was added to the `spec.md` NFR-5 approval list and the product dependency row
- The scope OpenSSL provides was added to `architecture.md` chapter 11 External dependencies
- "Stretches 2 to 4" in `field-test/required-test.md` and `plan.md` became "2 to 5"
- The next work in `plan.md` is now two lines: the design ADRs of stretch 4 and stretch 5

## Decisions

- The instructor approved OpenSSL as a product dependency (reported by the owner). Control-plane TLS and tunnel encryption both use this one library
- The owner set the order: TLS first, tunnel encryption next. The tunnel encryption public keys travel over the control plane, so TLS protects that path first
- The tunnel does not use DTLS. It would take over the tunnel protocol and session management that NFR-4 requires us to implement, and it overlaps with hole punching on the same UDP socket and with the `HELLO` state machine. The tunnel uses only OpenSSL's crypto primitives. The stretch 5 ADR records this judgment again
- Not decided yet for item 4: how the certificate is checked, how Windows gets OpenSSL, and how far caller authentication goes. The next ADR decides them

## Verification

- Document gate `VERDICT: pass`
- Only documents changed, so `scripts/test.ps1` was not run

## Review

- Cross-model review (GPT-6.1 Sol, staged diff of the documents): `LGTM - no blockers`. The lenses were stale or contradictory claims (whether another living document still states the old four-row order or the old dependency list) and unsupported claims with English mirror fidelity
