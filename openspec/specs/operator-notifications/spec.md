# operator-notifications Specification

## Purpose
Tell the operator something happened, through the channels they configure, without giving a session any way to choose where a message goes.

## Requirements

### Requirement: Notifications go only to the operator through configured channels
The household SHALL notify the operator through the channels the instance
configures: `ntfy`, `email` and `homeassistant`. Every recipient, endpoint,
topic and sender SHALL come from operator-owned configuration, never from the
caller. A send SHALL accept only a level, a title, a short body and an
optional link. With no channel enabled, a send SHALL fail with a message
saying so.

#### Scenario: Caller tries to choose a recipient
- **WHEN** a session runs the notifier with an address, topic or URL as an
  argument
- **THEN** the call is refused and nothing is sent

#### Scenario: No channel configured
- **WHEN** a check answers `NOTIFY` and the instance enables no channel
- **THEN** the run record says the notification was not sent because no
  channel is configured, and the doctor reports it

### Requirement: Levels route to channels
Each notification SHALL carry a level: `info`, `action` or `alert`. Each
channel SHALL declare the lowest level it receives. A send SHALL go to every
enabled channel whose level it meets.

#### Scenario: Quiet info
- **WHEN** a dev task finishes and notifies at `info`, with ntfy set to
  `info` and email set to `action`
- **THEN** only ntfy receives it

#### Scenario: Escalation
- **WHEN** an agent escalates to the orchestrator, which notifies at
  `alert`
- **THEN** ntfy, email and Home Assistant each receive it when enabled

### Requirement: A notification carries pointers unless the org approves more
A notification SHALL carry pointers by default: the kind (check, routine,
dev task, escalation), the verdict, the job, task or thread id, the agent id
and a link to the session. Free text from a model SHALL be included only
when the instance approves that channel for the content's org and data class,
with the same shape as provider approvals. Secret-class content SHALL never be
included. Bodies SHALL be plain text, at most 300 characters, without
attachments.

#### Scenario: Work-org escalation
- **WHEN** `integrations-sensors@acme` escalates and no channel is
  approved for acme `internal`
- **THEN** the notification reads like "Escalation from
  integrations-sensors@acme, t-32" with a link, and no message text

#### Scenario: Personal routine with approved text
- **WHEN** the admin's `chores` routine answers `NOTIFY` and ntfy is
  approved for the `agents` org's `personal` class
- **THEN** the notification includes the routine's first line, cut to the
  body limit

### Requirement: An approvals entry under `*` covers the other orgs
An approvals entry under `*` SHALL cover every org without its own entry, and
a named entry SHALL win over it.

#### Scenario: An org added later
- **WHEN** a new org is added to the instance after `*` was approved for ntfy
- **THEN** its notifications carry the body without another approvals edit

### Requirement: Credentials never enter a session
Channel credentials (SMTP password, ntfy token, Home Assistant webhook id)
SHALL be read only by the notifier process from one file under `~/.secrets/`,
which SHALL be refused unless its mode denies group and others. The notifier
SHALL print only the channel, `sent` or `failed`, and an exception type; it
SHALL never print or log a credential, a server response body, or the
message text.

#### Scenario: Loose permissions
- **WHEN** the secrets file is readable by group or others
- **THEN** every send fails naming the file and the required mode, and
  nothing is sent

#### Scenario: SMTP authentication fails
- **WHEN** the mail server rejects the login
- **THEN** the output is `email failed SMTPAuthenticationError` and nothing
  else about the attempt

### Requirement: Sends are rate limited and deduplicated
The notifier SHALL send at most a configured number of notifications per
channel per hour (default 10), and SHALL drop a notification identical in
kind, id and verdict to one sent in the last 10 minutes. A dropped or limited
notification SHALL be recorded, and the first notification after a limit SHALL
say how many were held back.

#### Scenario: A looping check
- **WHEN** a misconfigured check notifies 30 times in an hour
- **THEN** ntfy receives 10, and the next one after the hour says 20 were
  held back

### Requirement: Failures fall through and are recorded
Every attempt SHALL be recorded with time, channel, level, kind, id and
outcome, never the body. When a channel fails, the notification SHALL still go
to the other channels it routes to. When every channel fails, the run record of
the job that notified SHALL say so. The doctor SHALL report a channel whose
last three attempts failed.

#### Scenario: ntfy server down
- **WHEN** the home ntfy server is unreachable during an `alert`
- **THEN** email and Home Assistant still receive it, and the record shows
  ntfy `failed`

### Requirement: The operator tests each channel by hand
The notifier SHALL offer a test that sends one fixed message to one named
channel and prints the outcome, so the operator can verify a channel after
setup without any session involved.

#### Scenario: New mailbox
- **WHEN** the operator runs the test for `email` after writing the secrets
  file
- **THEN** one fixed test message arrives, and the output is `email sent`

### Requirement: Home Assistant receives events, not commands
The Home Assistant channel SHALL post the notification as a JSON event (level,
kind, id, verdict, agent, title, link) to a webhook the operator configures.
What happens next is the operator's automation. The household SHALL NOT read
from or control Home Assistant through this channel.

#### Scenario: Night-time alert
- **WHEN** an `alert` is posted while the operator's automation is set to
  flash a light only between 08:00 and 23:00
- **THEN** the household posts the event and the automation decides what to
  do with it
