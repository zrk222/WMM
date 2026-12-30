# store_intel: packet builders for App Store research

Agent-side builders that turn collected App Store observations into WMM
`MARKET_RESEARCH` packets. They do no network access and touch no database:
an agent collects the data, passes it in, and saves the resulting packet with
WMM's existing `growth.save` operation.

| Module | Input | Output |
|---|---|---|
| `market_packet.py` | App Store search results for a phrase list plus one app listing | snapshot with `phrases`, `competitors`, `own_listing` |
| `feed_packets.py` | Chart snapshots, price ladders, niche rows, alpha items, keyword strikes, mined review topics or corpus metadata | snapshot with one optional feed section |
| `experiment_draft.py` | A saved research packet | a draft experiment proposal for the owner to review |

`feed_packets.validate_in_wmm(packet, context)` runs WMM's own
`mission_control.market_research.validate_snapshot` over a built packet, so a
packet that fails WMM's contract fails here first.

## Honest labelling

Chart position is the Apple marketing-chart rank, not an organic search rank.
Revenue, downloads, elasticity, niche and strike scores are modeled or
heuristic, carry `estimate_modeled` or a `provenance` label, and are never
presented as measured. Alpha items are third-party discovery input. The corpus
section carries metadata and attribution only, never screen content.

## What is not here

The collectors that gather this data (chart and review fetchers, price-page
parsers, review miners, keyword trackers, the standalone MCP server) are not
part of WMM. WMM core stays loopback-only and never fetches on its own; the
collectors run where the agent runs them. Page-scraping paths are excluded
because they were never cleared against Apple's and Google's terms.

## Tests

```sh
cd store_intel
python -m unittest discover -s tests -v
```

Offline, standard library only.
