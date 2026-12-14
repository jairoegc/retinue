# Spec Delta

## ADDED Requirements

### Requirement: Notification links can open the native app
When the operator has set an app link kind and the front-end app supports one,
a notification about a known thread SHALL carry a link that opens that thread
in the native app. Otherwise it SHALL carry the web link.

#### Scenario: App link for a known thread
- **WHEN** an app link is configured and the notified session has a known thread
- **THEN** the notification's click target opens that thread in the native app

#### Scenario: Unknown thread
- **WHEN** the notified session has no known thread
- **THEN** the click target is the front-end's start page, as the web link would be

#### Scenario: Scheme the front-end does not own
- **WHEN** a caller supplies a link with a scheme other than the configured app scheme
- **THEN** the notifier drops it, as it drops any link off the front-end's address

#### Scenario: App not installed or unsupported
- **WHEN** the operator has configured no app link, or the app offers none
- **THEN** the notification carries the web link, exactly as before
