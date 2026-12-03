"""Store-intel research operations: descriptive guidance for personal agents.

The store_intel suite runs agent-side against public Apple interfaces (iTunes
Search/Lookup, Apple marketing charts, public review feeds). WMM core performs
no internet access: nothing here is a dispatchable operation-catalog entry,
and this module adds no connectivity, approval, publishing or spend path."""

from .common import digest

EFFECT = "DESCRIPTIVE_ONLY_NO_WMM_DISPATCH"
BENCH = "IN_BUILD: the bench component library is not built and is never presented as usable"

OPERATIONS = {
    "lookup": dict(
        command="python store_intel/wmm.py lookup <app_id> [country]",
        returns="Public listing facts for one app: name, seller, price, rating, genres, versions.",
    ),
    "search": dict(
        command="python store_intel/wmm.py search <term>",
        returns="iTunes Search API result list for a term: apps, sellers, ratings.",
    ),
    "charts": dict(
        command="python store_intel/wmm.py charts <category> <feed> [storefront]",
        returns="Apple marketing chart list for a category and feed.",
    ),
    "movers": dict(
        command="python store_intel/wmm.py movers <category> <feed> [storefront]",
        returns="Rank movement between two saved chart snapshots; needs two or more snapshot days.",
    ),
    "revenue_estimate": dict(
        command="python store_intel/wmm.py revenue <app_id=rank>...",
        returns="MODELED, UNCALIBRATED download and revenue estimate from a rank power law; never a measured figure.",
    ),
    "reviews": dict(
        command="python store_intel/wmm.py reviews <app_id>",
        returns="Recent public customer reviews: stars, title, excerpt, date.",
    ),
    "aso_audit": dict(
        command="python store_intel/wmm.py aso <app_id>",
        returns="Metadata hygiene audit: title, subtitle, keyword length, rating velocity.",
    ),
    "review_topics": dict(
        command="python store_intel/wmm.py topics <app_id>",
        returns="Mined review topics with counts from public review feeds.",
    ),
    "keyword_track": dict(
        command="python store_intel/wmm.py track <keyword> <app_id>",
        returns="The app's position in the iTunes Search API result list for one term.",
    ),
    "keyword_report": dict(
        command="python store_intel/wmm.py serp <keyword>",
        returns="Tracked-keyword search result report across saved snapshots.",
    ),
    "niche_grid": dict(
        command="python store_intel/wmm.py grid [storefront]",
        returns="Genre contest grid ordered by an UNVALIDATED heuristic score; orders what to look at, never a verdict.",
    ),
    "viral_feed": dict(
        command="python store_intel/wmm.py brief [category] [storefront]",
        returns="Outliers, hooks and sounds as discovery input; third-party reference, kept separate from the owner's app performance.",
    ),
    "arbitrage_scan": dict(
        command="python store_intel/wmm.py market <category> [storefront]",
        returns="Weakness-scored rival listings, each with its heuristic label and the evidence it was scored from.",
    ),
    "corpus_stats": dict(
        command="mob-ui corpus export (owner-provided)",
        returns="Reference screen and app counts; third-party reference material under its own name.",
    ),
    "nightly_status": dict(
        command="python store_intel/wmm.py nightly [storefront]",
        returns="Orchestrated snapshot run and morning report status; alerts need separately configured destinations.",
    ),
}

BOUNDARIES = [
    "Revenue and elasticity figures are MODELED, UNCALIBRATED estimates, never measured revenue.",
    "Viral alpha and mob-ui corpus data are third-party reference material under their own names.",
    "No store-intel operation grants campaign, publishing, approval or budget authority.",
    "A saved rank is a search result position, not in-app organic rank; unknown stays Unknown and thin history says collecting.",
]


def research_operations() -> dict[str, object]:
    """Return the descriptive store-intel research catalog, hash-bound like the protocol."""
    value = dict(
        schema="growth.store-intel-research.v1",
        effect=EFFECT,
        execution="AGENT_SIDE_CLI_OR_MCP: WMM core performs no internet access and dispatches nothing from this section",
        persistence="Results enter WMM only through growth.save MARKET_RESEARCH envelopes saved by a permitted agent",
        boundaries=BOUNDARIES,
        bench=BENCH,
        operations=OPERATIONS,
    )
    return dict(value, research_sha256=digest(value))
