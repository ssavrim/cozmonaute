# Two Cozmos

*Feasibility study for use case I5 (meeting another Cozmo).*

## Constraints

- Each Cozmo is **its own Wi-Fi access point** and always answers at the same address (172.31.1.1); it only accepts
  packets coming from its own network (172.31.1.0/24). A PC can join only one robot per Wi-Fi interface.
- Two robots on the same PC need two Wi-Fi interfaces **and** a network separation (same address on both sides:
  network namespaces on Linux). Simpler: **two PCs**, each with its own robot and its own Cozmonaute, linked by a
  wired network or another network.
- A Cozmo has no marker: recognising the other one physically requires a **marker placed on the robot** or a
  **trained detector** (images to collect). A network exchange alone proves neither presence on the same table, nor
  visual recognition, nor a reliable relative position.

## Chosen exploratory protocol

The `cozmonaute/peer_meeting.py` module (`rencontre` = meeting) provides the protocol and the meeting state machine. The
core is deterministic: transitions return new states, and the dates and the randomness are supplied by the caller. It
does not consult memory, the camera or the robot, and it produces **no motion command**. A small `UDPTransport` class
isolates input and output. This delivery does not wire up the session or the interfaces: the screens, buttons and
persistence described below are the contract for that future integration.

### Activation and pairing

1. On each computer, the person explicitly enables meetings, chooses an **IPv4 address of their LAN interface**, the
   address and the port of the other instance, then starts pairing. There is no discovery, broadcast, DNS resolution
   or automatic trust. The transport accepts RFC 1918 private addresses and the loopback address for tests; it
   refuses wildcard, public and multicast addresses and the robot subnet **172.31.1.0/24**, both for the binding and
   for the peer. It creates no socket before `start()` and binds that socket to the chosen address, never to
   `0.0.0.0`, then connects it to the chosen peer so that the kernel filters other source addresses and ports. A
   failure to create, bind or connect the socket becomes a `ProtocolError('interface')` with a user-readable message, with the system error kept as its cause.
2. `start_pairing(enabled=True, entropy=secrets.token_bytes(64), now=monotonic())` creates an ephemeral
   Diffie–Hellman exchange, using the fixed 2048-bit MODP group no. 14. Each side first exchanges its SHA-256
   commitment (`commit`) to its public key and its random nonce. The first remote commitment is locked: it cannot be
   replaced during this attempt. The reveals (`reveal`) are only sent after this lock; they must match the
   commitment. Trivial public keys and keys outside the subgroup are refused.
3. The shared secret and the ordered commitments feed HKDF-SHA-256. Both interfaces display the same **eight-digit
   code**, grouped as `1234-5678`, derived from this transcript. This code is a visual comparison, **not a short
   password used on its own to derive a key**. The person really compares the two screens. If they differ, they
   abandon with `cancel_pairing()` and start again with fresh randomness. A new attempt requires a new action; never
   restart or accept codes automatically.
4. Each person confirms the code locally with `confirm_pairing()`. A `confirm` message, authenticated and distinct for
   each direction, attests this confirmation to the other side. `open_channel()` requires the local confirmation
   **and** the peer's. A single agreement is not enough. Pairing expires after **120 s**. The three packet types can
   be retransmitted at a limited rate, without changing the commitment. A reordered message may be ignored: the
   caller retries until the deadline, without bypassing the human comparison.

The comparison limits an active man-in-the-middle to one attempt to guess the code per pairing accepted by the
people; it does not protect if they validate without comparing. The commitments prevent changing a reveal after
seeing the one from the other side. The experimental protocol and its Python implementation have not been audited;
the exponentiations do not guarantee constant time. A security review is needed before any public release. A
compromised machine or a malicious accepted peer is outside this guarantee.

### Allowed messages and protection

After pairing, each JSON datagram contains only the envelope (`v`, a random session identifier, a counter, the UTC
date in milliseconds, the type), its payload and an HMAC-SHA-256 signature. The sending and receiving keys are
distinct and bound to the transcript; reflecting one's own message does not authenticate it.

| Type | Allowed payload |
|------|-----------------|
| `presence` | `nickname`: a robot nickname explicitly chosen for sharing, 1 to 24 characters; `stage`: `bebe`, `enfant`, `adulte` (baby, child, adult); `mood`: `neutre`, `joyeux`, `calme`, `curieux`, `fatigue` (neutral, joyful, calm, curious, tired) |
| `seen` | Empty object: the statement "I see another robot", with no person and no image |
| `greeting` | Two counters precisely identifying the local and remote `seen` statements |

Extra fields, duplicate JSON keys, unknown versions, non-finite values and wrong types are refused. The nickname is an
independent sharing alias: **never copy a person's name, the robot's private name or any other memory field into it
automatically**. There is no field for faces, people, serial numbers, games, memories, photos, sounds, positions or
free text. The validator bounds the alias and refuses control characters and email addresses; it cannot know whether
an alias chosen by the person is their first name. The interface will have to explain that a nickname without
personal data should be chosen. The mood is a coarse state of the character, not an observation about a person and
not a memory interpretation.

- **Size**: at most **1,024 bytes**, checked before parsing, also for pairing. The socket reads at most 1,025 bytes
  to spot datagrams that are too long without accepting their truncated prefix.
- **Replay**: strictly increasing integer counters per direction, between 1 and 2⁶³−1, and a remote date within
  **30 s** of local time. Gaps are allowed; duplicates and out-of-order packets are ignored. A wrong signature or a
  rejected date never advances the counter or the date of the last valid presence.
- **Rate**: **10 messages per sliding 1 s window**, in each direction. Decoding failures, incorrect signatures and
  replays also consume the incoming budget. The `receive_pairing()` and `receive()` transitions return the state to
  keep **even on rejection**. The transport also limits pairing emissions and connects the UDP socket to the peer:
  the kernel filters foreign sources before the peer's receive queue. A single read is performed per `poll()`, even
  on rejection. The budgets have a bounded size and do not create a table per source address.
- **Unavailability**: `channel_status()` reports the peer as unreachable after **15 s** without an authenticated
  message. The caller can send a presence every few seconds; the absence of a reply does not prove a physical
  absence. No acknowledgement or motion dialogue is implied.

Keys and counters stay in memory. `pairing, channel = open_channel(pairing, now=...)` returns a disabled pairing
whose secrets are wiped; opening again with that state fails. As with the other pure transitions, the caller keeps
the replacement and discards the old object. A single owner serialises the transitions and keeps the sending state
before sending. After a network stop, a restart or a loss of that state, pairing is redone with **fresh
randomness**, never by resetting the counters under the old keys. Do not write pairing objects or keys to the logs.

### Meeting machine and familiarity

The session supplies a local statement for each explicit action by the person, or later through a documented
heuristic. `seen` only means that this statement exists; it does not demonstrate a recognition of the robot. A
heuristic result will remain a deduction in memory, never an invented visual observation.

| State | Transition |
|-------|------------|
| `waiting` | A single statement waits; two statements received locally less than **5 s** apart open `greeting`. Up to **64 unexpired references per side** are kept despite repetitions, each with its own deadline; the oldest are evicted if necessary. |
| `greeting` | `greeting_request()` proposes the two references; the caller signs and sends, then confirms `local_greeting`. An authenticated `peer_greeting` confirms the inverted references. If they differ but both appear in the unexpired histories, the machine adopts them, invalidates its previous greeting and proposes a matching reply. This choice stays fixed until the reply or the expiry, even if the greetings cross. |
| `cooldown` | After **both** greetings, the number of meetings increases once; no new meeting before **60 s**, then two new statements are needed. |
| `stopped` | Stop clears any meeting in progress before validation, even if the restored counter is invalid. An invalid clock keeps `last`; a clock going backwards does not decrease it. Later events have no effect until `resume`, an explicit local action, subject to a valid state and clock. |

The greeting exchange expires **5 s** after the second statement is received; an adoption takes the dates of the
adopted references, without refreshing them. Recent repetitions remain available after the previous exchange expires:
the loss of one statement does not freeze both sides on incompatible references. The machine's time is monotonic; the
meeting window is a **local reception** window, not proof of simultaneous physical observations. Signed dates reduce
how old a packet can be, but a network delay remains possible within the freshness tolerance. A lost greeting can
leave only one side counting the meeting; UDP does not give a certain distributed agreement. The failure leaves the
side that did not receive both greetings with no motion and no increase. No late retransmission can confirm a meeting
for the new references.

The thresholds of **5 s**, **60 s** and **3 meetings** for `familiar` are **provisional** constants, to be measured on
the robots. Familiarity is a local counter with no negative judgement and is never transmitted. The caller loads
`Meeting(meetings=...)` from its own peer record chosen by the person, then persists the new counter on entering
`cooldown`. It must also keep the date of the last meeting to restore the remaining delay after a restart, without
persisting a monotonic clock value. The editable remote nickname is not proof of a durable identity; attaching a new
pairing to an existing familiarity requires a local choice. Deleting this record deletes the familiarity, without
changing the memory of the people.

### Session integration contract

The session calls `meeting_step(..., 'tick', now=...)` before examining a greeting intention. It passes remote events
on **only after a successful `receive()`**, with the counter and the payload verified. The local statements and
`local_greeting` correspond to a successful encoding and a send accepted by the transport, never to a mere intention.
A send failure leaves the meeting incomplete.

The "Disable meetings" button calls `UDPTransport.stop()`, `cancel_pairing()`, `disable()` for the channel and
`meeting_step(..., 'stop')`, and abandons the intentions already queued. Stopping the socket does not by itself delete
the immutable objects held by the caller: it must replace them with the disabled states and discard them. Resuming
the network requires a new pairing; resuming the character requires an explicit local action.

A greeting is an **event**, never a permission to move closer. If the session then chooses a gaze, sound or gesture,
every head, arm, wheel or animation involved goes through `MotionGate` and its common checks (SEC-01 to SEC-09).
**Stop always wins**; a correct signature bypasses neither its lock nor the table protection. No approach movement is
planned in this module.

The errors have labels in `ERRORS`, notably "The two instances are not paired", "The other instance is not
responding", "Message too old or clocks out of sync" and "Incorrect signature". The session must display them without
announcing a recognition or a successful greeting after a refusal.

## Threats and limits

| Threat | Defence and remaining limit |
|--------|-----------------------------|
| LAN address spoofing, man-in-the-middle | Chosen endpoint, pairing with human comparison, HMAC afterwards. The IP address is never an identity. An accepted peer can lie about what it sees; no physical action is entrusted to it. |
| Replay, duplication, reordering | Ephemeral session, counters, dates, statement references and deadlines. After a loss of state: new pairing. A packet that was never received can still be delayed within its freshness window. |
| Datagram flooding and malformed messages | Size before parsing, bounded budgets including rejections, a single read per `poll()`, no thread and no per-source state. The connected socket filters foreign sources in the kernel before the peer's queue. Spoofing both the address and the port of the peer can still exhaust its queue and its budget before authentication; HMAC prevents the message from being accepted, not this denial of service. The session also bounds its polling frequency and its logs; the protocol cannot prevent saturation of the LAN link or the system. |
| Eavesdropping and privacy | Closed list of robot data, voluntary alias, no data about a person extracted. **HMAC authenticates but does not encrypt**: shared nickname, stage, mood, timing and IP metadata are visible on the LAN. Use a trusted network; no telemetry, external service, broadcast or packet log. |
| Restart, packet loss, clocks out of sync | Explicit failure, deadlines and re-pairing; neither network presence nor the absence of a reply is presented as a physical perception. No automatic fallback movement. |

## Verification

`tests/unit/test_peer_meeting.py` covers explicit activation, commitments, validation of public keys, comparison and double
confirmation, consumption of the pairing on opening, cancellation and expiry, tampering with and reflection of
signatures, replay and reordering, freshness, size limits, the closed schema and budgets including failures. The
machine is tested on both sides, with the loss of one statement and offset repetitions, incorrect references, bounded
history and expiries, delays, restored familiarity, crossed repetitions and the priority of Stop before validation.
Simulated sockets check the binding and receive errors and their cause; the UDP tests check the filtering of foreign
sources before the peer's reception.
The UDP tests use only `127.0.0.1` and ports 41020 to 41039; they are skipped with an explicit reason if the sandbox
forbids UDP. What remains is to run these tests on a host that allows UDP, to audit the protocol and to measure the
behaviour on two real robots.

## Verdict

**C** — exploratory: the core of the protocol and its tests exist; activation in both interfaces, the visibility
statements in the session, local persistence, the possible visual marker and tabletop trials remain to be done.
Target architecture: two PCs, each with its own Cozmo and a LAN interface separate from the robot's network. None of
this is needed by the other cases; this feature activates no existing behaviour by default.

## Sources

- PyCozmo, [Capturing Cozmo Communication](https://pycozmo.readthedocs.io/en/latest/external/capturing.html) (access
  point, addresses, subnet filtering).
- [RFC 3526, group 14](https://www.rfc-editor.org/rfc/rfc3526#section-3): MODP group parameters.
- [RFC 5869](https://www.rfc-editor.org/rfc/rfc5869): HKDF derivation; this neither standardises nor certifies the
  code comparison protocol described here.
