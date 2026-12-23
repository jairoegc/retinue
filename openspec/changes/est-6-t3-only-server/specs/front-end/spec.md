## REMOVED Requirements

### Requirement: The front-end drives the gated server only
**Reason**: Retinue no longer runs a server for the front-end to connect to.
**Migration**: T3 starts OpenCode through retinue's wrapper, which loads the gate.

### Requirement: Opening falls back to the server directly
**Reason**: There is no second server to fall back to.
**Migration**: A failed opening is reported and retried by the next delivery.

### Requirement: Mail turns show in threads opened by hand
**Reason**: It allowed a turn sent straight to the server when no thread matched.
**Migration**: Every mail turn goes through a thread.

## ADDED Requirements

### Requirement: T3 manages the only OpenCode server, through the wrapper
The front-end's OpenCode provider SHALL start OpenCode through retinue's
wrapper, and no other OpenCode server SHALL run for retinue. The wrapper SHALL
start the pinned version with the instance's plugins, account environment and
outer box, and SHALL refuse to start when any of them is missing.

#### Scenario: A thread is gated
- **WHEN** a thread started in the front-end attempts a push
- **THEN** the gate asks for approval as in any other session

#### Scenario: The binary was updated from the front-end
- **WHEN** the installed OpenCode is not the pinned version
- **THEN** the wrapper refuses to start and names both versions

#### Scenario: Two accounts
- **WHEN** a personal repo and a company repo each run a Claude turn
- **THEN** each uses its own org's login, in the same OpenCode process

### Requirement: An opening that fails is reported
When the front-end is down or a thread cannot start, no session SHALL be
opened elsewhere. The caller SHALL get the reason. When a message was waiting,
it SHALL stay unread and the operator SHALL be notified once.

#### Scenario: T3 is stopped
- **WHEN** a message reaches an agent with no live session while T3 is stopped
- **THEN** the message stays unread, the operator gets one notice, and the
  message is delivered after T3 returns

### Requirement: Mail turns go through a thread
A mail turn SHALL be sent through the front-end thread of the recipient's
session. When a session has no known thread, the message SHALL go to the
recipient's mail session, opened if needed.

#### Scenario: Session with no known thread
- **WHEN** an answer arrives for a session whose thread is unknown
- **THEN** the turn runs in the recipient's mail thread, and the doctor counts it
