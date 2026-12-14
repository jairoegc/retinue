## ADDED Requirements

### Requirement: The passive check covers roster model ids
The passive check SHALL compare every model id in the roster's provider tiers
and agent pins with the cached model list of each delegation account of that
provider. It SHALL report red when no account offers the id, amber when only
some org accounts offer it, and amber when the cache is older than 7 days. It
SHALL name a replacement id when one exists, and SHALL NOT edit the roster.

#### Scenario: Stale tier id
- **WHEN** a Copilot tier lists a model id that no Copilot delegation account offers
- **THEN** the doctor reports it red, names the tier and suggests the nearest offered id

#### Scenario: Server-only model
- **WHEN** a tier lists a model the server account offers and no delegation account offers
- **THEN** the doctor reports it with "offered by the server only"

#### Scenario: Old cache
- **WHEN** the model cache is 8 days old
- **THEN** the doctor reports amber and names the command that refreshes it
