"""App-scoped public store observations: chart snapshots, keyword ranks and review topics.

Every row belongs to one app workspace. Reads of public Apple data are the only external effect. No provider
credential, publication or spend is involved, and modeled revenue is available only as a labeled calculation.
"""

import json
import time
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

from . import store_intel_contract as rules
from . import store_intel_transport as transport
from .common import Invalid, identifier
from .db import connection

MAX_SNAPSHOT_ROWS = 100000
REVIEW_ATTEMPTS = 3
REVIEW_BACKOFF_SECONDS = (0.4, 1.2)
REVIEW_MAX_AGE = timedelta(hours=24)


class StoreIntel:
    """Persist observations in the app's own workspace; the clock and network are injectable for tests."""

    def __init__(
        self,
        store: Any,
        clock: Callable[[], datetime] | None = None,
        source: Any = transport,
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        self.store = store
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.source = source
        self.sleep = sleep or time.sleep

    def require_app(self, db: Any, app_id: str) -> str:
        app_id = identifier(app_id)
        if not db.execute("SELECT 1 FROM apps WHERE id=?", (app_id,)).fetchone():
            raise KeyError("App workspace not found")
        return app_id

    def snapshot(self, app_id: str, genre: str, chart_feed: str, country: str) -> dict[str, Any]:
        genre, chart_feed, country = rules.category(genre), rules.feed(chart_feed), rules.storefront(country)
        rows = rules.chart_rows(self.source.chart(genre, chart_feed, country))
        stamp = self.clock().isoformat(timespec="seconds")
        with connection(self.store.path, write=True) as db:
            app_id = self.require_app(db, app_id)
            count = db.execute("SELECT count(*) FROM store_intel_snapshots WHERE app_id=?", (app_id,)).fetchone()[0]
            if count + len(rows) > MAX_SNAPSHOT_ROWS:
                raise Invalid("Store snapshot history reached its bound; export and prune before adding more")
            db.executemany(
                "INSERT OR IGNORE INTO store_intel_snapshots VALUES(?,?,?,?,?,?,?,?)",
                [(app_id, stamp, country, genre, chart_feed, r["rank"], r["store_app_id"], r["name"]) for r in rows],
            )
        return {"app_id": app_id, "captured_at": stamp, "rows": len(rows), "external_writes": False}

    def movers(self, app_id: str, genre: str, chart_feed: str, country: str, days: int = 30) -> dict[str, Any]:
        genre, chart_feed, country, days = (
            rules.category(genre),
            rules.feed(chart_feed),
            rules.storefront(country),
            rules.window_days(days),
        )
        cutoff = (self.clock() - timedelta(days=days)).isoformat(timespec="seconds")
        with connection(self.store.path) as db:
            app_id = self.require_app(db, app_id)
            args = (app_id, country, genre, chart_feed)
            times = [
                r[0]
                for r in db.execute(
                    "SELECT DISTINCT captured_at FROM store_intel_snapshots "
                    "WHERE app_id=? AND storefront=? AND category=? AND feed=? AND captured_at>=? ORDER BY captured_at",
                    args + (cutoff,),
                )
            ]
            if len(times) < 2:
                return {
                    "app_id": app_id,
                    "window_days": days,
                    "movers": [],
                    "note": "needs at least two snapshots in the window",
                }
            first, last = times[0], times[-1]

            def ranks(at: str) -> dict[str, int]:
                return {
                    r[0]: r[1]
                    for r in db.execute(
                        "SELECT store_app_id, MIN(rank) FROM store_intel_snapshots "
                        "WHERE app_id=? AND storefront=? AND category=? AND feed=? AND captured_at=? GROUP BY store_app_id",
                        args + (at,),
                    )
                }

            names = {
                r[0]: r[1]
                for r in db.execute(
                    "SELECT store_app_id, name FROM store_intel_snapshots "
                    "WHERE app_id=? AND storefront=? AND category=? AND feed=? AND captured_at=?",
                    args + (last,),
                )
            }
            moved = rules.diff_movers(ranks(first), ranks(last), names)
        return {"app_id": app_id, "window_days": days, "from": first, "to": last, "movers": moved}

    def track_keyword(self, app_id: str, term: str, target_store_id: str, country: str) -> dict[str, Any]:
        term, target, country = rules.keyword(term), rules.store_id(target_store_id), rules.storefront(country)
        results = self.source.search(term, country).get("results", [])
        rank = next((i for i, r in enumerate(results, 1) if str(r.get("trackId")) == target), None)
        day = self.clock().date().isoformat()
        with connection(self.store.path, write=True) as db:
            app_id = self.require_app(db, app_id)
            db.execute(
                "INSERT OR REPLACE INTO store_intel_keyword_ranks VALUES(?,?,?,?,?,?)",
                (app_id, day, country, term, target, rank),
            )
            history = [
                {"day": r[0], "rank": r[1]}
                for r in db.execute(
                    "SELECT observed_on, rank FROM store_intel_keyword_ranks WHERE app_id=? AND storefront=? AND keyword=? AND store_app_id=? ORDER BY observed_on DESC LIMIT 14",
                    (app_id, country, term, target),
                )
            ][::-1]
        prev = history[-2]["rank"] if len(history) > 1 else None
        return {
            "app_id": app_id,
            "keyword": term,
            "store_app_id": target,
            "rank": rank,
            "prev": prev,
            "delta": prev - rank if rank and prev else None,
            "history": history,
        }

    def _fetch_reviews(self, target: str, country: str) -> tuple[list[dict[str, Any]] | None, int]:
        """Live fetch with bounded retries. Apple's feed answers differently minute to minute, so one empty
        answer is not evidence. Returns the rows that succeeded and which attempt it took."""
        for attempt in range(1, REVIEW_ATTEMPTS + 1):
            try:
                rows = rules.review_rows(self.source.reviews(target, country))
            except (Invalid, OSError, ValueError):
                rows = []
            if rows:
                return rows, attempt
            if attempt < REVIEW_ATTEMPTS:
                self.sleep(REVIEW_BACKOFF_SECONDS[min(attempt - 1, len(REVIEW_BACKOFF_SECONDS) - 1)])
        return None, REVIEW_ATTEMPTS

    def reviews(self, app_id: str, target_store_id: str, country: str) -> dict[str, Any]:
        """Serve the stored set first, refresh opportunistically, and say how old what you served is.

        An empty live answer is reported as an empty fetch, never as an app with no reviews.
        """
        target, country = rules.store_id(target_store_id), rules.storefront(country)
        with connection(self.store.path) as db:
            app_id = self.require_app(db, app_id)
            row = db.execute(
                "SELECT fetched_at, attempts, reviews FROM store_intel_reviews "
                "WHERE app_id=? AND storefront=? AND store_app_id=?",
                (app_id, country, target),
            ).fetchone()
        stored = None
        if row is not None:
            try:
                age = self.clock() - datetime.fromisoformat(row["fetched_at"])
            except (TypeError, ValueError):
                age = None
            if age is not None:
                stored = {
                    "rows": json.loads(row["reviews"]),
                    "age_hours": round(age.total_seconds() / 3600, 1),
                    "attempts": row["attempts"],
                }
                if age < REVIEW_MAX_AGE and stored["rows"]:
                    return dict(
                        stored,
                        app_id=app_id,
                        store_app_id=target,
                        source="store",
                        stale=False,
                        fetched=False,
                        note="Stored set is inside the freshness window; no live fetch was made.",
                    )
        rows, attempts = self._fetch_reviews(target, country)
        if rows is None:
            if stored and stored["rows"]:
                return dict(
                    stored,
                    app_id=app_id,
                    store_app_id=target,
                    source="store",
                    stale=True,
                    fetched=True,
                    note="Live fetch returned nothing after %d attempts; serving the stored set instead." % attempts,
                )
            return dict(
                app_id=app_id,
                store_app_id=target,
                rows=[],
                age_hours=None,
                attempts=attempts,
                source="none",
                stale=False,
                fetched=True,
                note="No stored reviews and the live feed returned nothing after %d attempts. That is a fetch "
                "result, not evidence that the app has no reviews." % attempts,
            )
        stamp = self.clock().isoformat(timespec="seconds")
        with connection(self.store.path, write=True) as db:
            app_id = self.require_app(db, app_id)
            db.execute(
                "INSERT OR REPLACE INTO store_intel_reviews VALUES(?,?,?,?,?,?)",
                (app_id, country, target, stamp, attempts, json.dumps(rows)),
            )
        return dict(
            rows=rows,
            age_hours=0.0,
            attempts=attempts,
            app_id=app_id,
            store_app_id=target,
            source="live",
            stale=False,
            fetched=True,
            note="Fetched live on attempt %d of %d." % (attempts, REVIEW_ATTEMPTS),
        )

    def review_topics(self, app_id: str, target_store_id: str, country: str) -> dict[str, Any]:
        served = self.reviews(app_id, target_store_id, country)
        topics = rules.mine_topics(served["rows"])
        stamp = self.clock().isoformat(timespec="seconds")
        with connection(self.store.path, write=True) as db:
            app_id = self.require_app(db, app_id)
            db.execute(
                "INSERT OR REPLACE INTO store_intel_review_runs VALUES(?,?,?,?,?,?)",
                (
                    app_id,
                    stamp,
                    served["app_id"],
                    served["store_app_id"],
                    topics["sample"],
                    json.dumps(topics, sort_keys=True),
                ),
            )
        return dict(
            topics,
            app_id=served["app_id"],
            store_app_id=served["store_app_id"],
            observed_at=stamp,
            review_source=served["source"],
            review_age_hours=served["age_hours"],
            review_stale=served["stale"],
            review_attempts=served["attempts"],
            review_note=served["note"],
        )

    def aso_audit(self, app_id: str, target_store_id: str, country: str) -> dict[str, Any]:
        target, country = rules.store_id(target_store_id), rules.storefront(country)
        payload = self.source.lookup(target, country)
        results = payload.get("results") if isinstance(payload, dict) else None
        if not isinstance(results, list) or len(results) != 1 or str(results[0].get("trackId")) != target:
            raise Invalid("Apple lookup did not return exactly the selected app")
        with connection(self.store.path) as db:
            app_id = self.require_app(db, app_id)
        return dict(rules.aso_audit(results[0], self.clock()), app_id=app_id, store_app_id=target)

    def revenue_model(self, app_id: str, ranks: object, price_usd: object, country: str) -> dict[str, Any]:
        with connection(self.store.path) as db:
            app_id = self.require_app(db, app_id)
        return dict(rules.revenue_estimate(ranks, price_usd, country), app_id=app_id)
