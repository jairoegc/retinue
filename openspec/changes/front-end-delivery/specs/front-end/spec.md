## ADDED Requirements

### Requirement: A notification opens its thread
When the instance names the front-end's address, a notification about a session
SHALL link to that session's front-end thread. When the thread is unknown, it
SHALL link to the front-end's address. The address SHALL come only from
operator-owned settings, and a link to any other host SHALL be dropped.

#### Scenario: A dev task finishes
- **WHEN** a dev task opened as a front-end thread notifies that it is done
- **THEN** the notification's link opens that thread

#### Scenario: Unknown thread
- **WHEN** a notification is about a session with no known thread
- **THEN** its link opens the front-end

#### Scenario: A link elsewhere
- **WHEN** a caller passes a link to another host
- **THEN** the notification is sent without it

### Requirement: A waiting approval reaches the operator
An approval left unanswered for two minutes SHALL notify the operator once, at
`action` level, naming the agent and the kind of action. The notification SHALL
NOT carry the command or its content, and SHALL NOT be able to approve it.

#### Scenario: The operator is away
- **WHEN** an agent's push waits two minutes for approval
- **THEN** the operator gets one notification saying a push is waiting

#### Scenario: Answered at the desk
- **WHEN** an approval is granted or declined within two minutes
- **THEN** no notification is sent

### Requirement: Mail turns show in threads opened by hand
A mail turn for a session whose front-end thread the operator opened by hand
SHALL be sent through that thread when exactly one thread matches the session.
Otherwise it SHALL go directly to the session, and the doctor SHALL report how
many did in the last seven days.

#### Scenario: Matched thread
- **WHEN** an answer arrives for a session whose hand-opened thread is the only
  match
- **THEN** the turn shows in that thread

#### Scenario: Two possible threads
- **WHEN** two threads match the session
- **THEN** the turn runs in the session directly and the doctor counts it
