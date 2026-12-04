# store_intel to WMM: keyword search-position packets

Agent-side flow on WMM's existing operations. No new tool, effect class,
webhook or scheduler. WMM core does no internet access: the agent fetches,
builds a packet, then saves it with `growth.save` (kind `MARKET_RESEARCH`).

## Flow
1. Owner issues a scoped grant with `growth.save` and `growth.read` (and
   `experiment.register` / `experiment.evaluate` if the agent drafts tests).
   The token goes only in the process environment, never in a prompt or file.
2. Fetch and build (config JSON: `app_id`, `locale`, `territory`, `release`,
   `phrases`, optional `wmm_app_id`):
   `python store_intel/market_packet.py config.json > envelope.json`
3. Optional offline check inside the WMM repo: `market_packet.validate_in_wmm`.
4. Save: `python -m mission_control.agent_cli call --origin http://127.0.0.1:PORT --use-grant < envelope.json`
5. Review in the app (Growth review, saved details). Ids are dated per day, so
   an identical rerun replays the same immutable entry; new evidence needs a
   new day or id.
6. Experiment loop: `experiment_draft.draft(...)` returns an unregistered draft
   with `REQUIRED_FROM_OWNER` blanks (control, treatment, baseline, effect,
   allocation, analysis date, guardrails). The owner freezes control, metric,
   sample and stop rule and registers it. After the change ships, save another
   packet and compare snapshots.

## What the numbers mean
`rank` is the app's position in the iTunes Search API result list for the term
and storefront (at most 60 results). It is not in-app organic rank, search
volume or difficulty; those stay null. Not found in the list means null and
coverage PARTIAL. WMM stores it as an operator assertion, not provider verified.
The register operation accepts only activation_rate, paid_conversion and
retention_rate as the primary metric, so search position is never the
experiment metric; it is follow-up context.

## Starter phrases to confirm (WizeMe, proposal only)
Rick corrects the app id and phrases at run time. Nothing here has been run
against the live API for WizeMe.
