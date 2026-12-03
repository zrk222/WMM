# Spec: personal-agent-store-intel-manifests

Status: draft for owner review
Depends on: store_intel bridge (PR #473) exposing the new operations in the
workflow catalog

## MUST - Functional core

### Description
Extend the personal-agent manifest system so every personal agent type
receives guidance for the new store-intel additions customized to its own
verified route, instead of a generic note. The shared workflow protocol
catalog gains the new operations as DESCRIPTIVE_ONLY research operations, and
each profile in mission_control/personal_agent_profiles.py is updated with
per-type instructions, boundaries and result contracts for them. The guide
hash invalidates on catalog change exactly as it does today. In-build
capability (bench) is documented as in-build and never as usable.

### User roles
- Personal agent host (Grok Bot, Meta Muse, Instinct, Hark Pro, Codex/Dots, Claude Duet): reads its profile and the shared protocol; acts only inside its verified route.
- Owner: the only principal who can approve scope, experiments or budget.

### Requirements (EARS)
- The system shall return `manifest_catalog_extended` with the store-intel
  operations (lookup, search, charts, movers, revenue_estimate, reviews,
  aso_audit, review_topics, keyword_track, viral feed reads, arbitrage scan,
  corpus stats, nightly/alerts status) present in the workflow protocol
  catalog as research operations with no publish, spend or approval effects.
- The system shall return `manifest_per_type_routes` with each of the six
  profiles carrying store-intel instructions matched to its verified route:
  approved-local-command hosts run the CLI/MCP path; text-handoff hosts
  receive concise briefs naming exact operations and expected receipts;
  blocked-loopback cloud hosts receive sanitized export paths only.
- The system shall return `manifest_boundaries_kept` with every profile
  stating that modeled revenue is an estimate, that alpha/corpus data is
  third-party reference, and that no store-intel operation grants campaign,
  publishing or budget authority.
- The system shall return `manifest_hash_invalidated` with the enclosing
  guide hash changing when the catalog changes, so a stale guide cannot be
  silently followed.
- The system shall return `manifest_inbuild_marked` with bench referenced
  only as in-build in every profile.
- If a profile's route cannot support an operation, the system shall return
  `manifest_fail_closed` with that operation absent from the profile's
  instruction set rather than implied.

### Acceptance criteria (Gherkin)
```gherkin
Scenario: manifest_catalog_extended
  Given a personal agent reading operations.read
  When it inspects the research catalog
  Then the store-intel operations appear with DESCRIPTIVE_ONLY effects and no approval path

Scenario: manifest_per_type_routes
  Given the six profiles
  When each is rendered
  Then its store-intel instructions reference only paths its route verifies

Scenario: manifest_boundaries_kept
  Given any profile's store-intel section
  When it mentions revenue or alpha data
  Then estimates and third-party sources are labelled and no growth authority is implied

Scenario: manifest_hash_invalidated
  Given a rendered guide before the catalog change
  When the catalog gains the new operations
  Then the old guide hash no longer validates

Scenario: manifest_fail_closed
  Given a host whose route is BLOCKED_CLOUD_TO_HOST_LOOPBACK
  When its profile renders
  Then no local CLI or MCP execution is instructed and the blocked status is explicit
```

## SHOULD - Technical/structural
- Extend agent_workflow_protocol catalog entries; keep one shared protocol
  referenced by all profiles instead of six copies.
- Profiles stay data-only dicts in personal_agent_profiles.py; docs/
  personal-agent-upgrades.md regenerates from them.
- Naming follows the owner's names: mob-intel, mob-ui, bench. Third-party
  sources are referenced under their own names only.

## Non-goals
No new agent connectivity, no cloud-agent access to the owner's computer, no
account access grants, no approval or budget authority for any agent type.
A manifest update documents routes; it does not create them.
