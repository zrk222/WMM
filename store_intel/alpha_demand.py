"""alpha_demand.py — trending-demand alpha, keyless.
  1) Autocomplete miner: expands seed terms from Apple's search suggestions
     API (user-typed demand universe) + scores volume proxies from rival
     count (fewer competing quality apps = cheap traffic).
  2) Promo radar: diffs consecutive web_pierce IAP ladders per app;
     fires DISCOUNT/LADDER-CHANGE events (pre-empt rivals' sales pushes)."""
import json, sqlite3, pathlib, datetime, urllib.request, urllib.parse
import engine, pierce

HERE = pathlib.Path(__file__).parent
DB = HERE / "intel.db"
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 Safari/605.1.15"}

# ---------- 1. AUTOCOMPLETE DEMAND MINER ----------
def suggestions(term, storefront="us"):
    """Resilient dual-source completions: Apple (if alive) then Google+Bing.
    Demand universe approximation, keyless, storefront-agnostic."""
    out = []
    apple = (f"https://search.itunes.apple.com/WebObjects/MZSearchSuggestions.woa/wa/"
             f"hints?term={urllib.parse.quote(term)}&media=software&country={storefront}")
    try:
        req = urllib.request.Request(apple, headers=UA)
        with urllib.request.urlopen(req, timeout=8) as r:
            raw = r.read().decode("utf-8", "replace")
        d = json.loads(raw)
        for g in d.get("groups", []):
            for ph in g.get("phraseHints", []) or []:
                p = ph.get("phrase") or ph.get("displayName")
                if p: out.append(p)
    except Exception:
        pass
    if not out:
        for url in (
            f"https://suggestqueries.google.com/complete/search?client=firefox&q="
            f"{urllib.parse.quote(term)}",
            f"https://ac.duckduckgo.com/ac/?q={urllib.parse.quote(term)}&type=list",
        ):
            try:
                req = urllib.request.Request(url, headers=UA)
                with urllib.request.urlopen(req, timeout=8) as r:
                    d = json.loads(r.read().decode("utf-8", "replace"))
                # firefox shape: [term, [hints]]; ddg list shape: [term, [hints]]
                if isinstance(d, list) and len(d) > 1 and isinstance(d[1], list):
                    out += [h for h in d[1] if isinstance(h, str)][:12]
            except Exception:
                continue
    return out[:15]

def html_unescape(s):
    import html
    return html.unescape(s)

def expand(seed_terms, storefront="us", depth=1):
    universe = {}
    frontier = list(dict.fromkeys(seed_terms))
    for _ in range(depth + 1):
        nxt = []
        for t in frontier:
            hints = suggestions(t, storefront)
            for h in hints:
                if h.lower() not in universe:
                    universe[h.lower()] = {"from_seed": t, "storefront": storefront}
                    nxt.append(h)
        frontier = nxt[:12]
    # competition proxy: count strong apps per hint term
    scored = []
    for kw, meta in universe.items():
        try:
            res = engine.search(kw, storefront, 12)
            strong = sum(1 for a in res if (a.get("ratings_count") or 0) > 25_000)
            scored.append({"kw": kw, "parent": meta["from_seed"],
                           "rivals_strong": strong,
                           "cheapness": max(6 - strong, 0)})  # fewer giants = cheaper
        except Exception:
            continue
    scored.sort(key=lambda s: -s["cheapness"])
    return scored

# ---------- 2. PROMO RADAR (IAP ladder diffing) ----------
def promo_scan(app_ids):
    con = sqlite3.connect(DB)
    con.execute("""CREATE TABLE IF NOT EXISTS iap_history(
        ts TEXT, app_id TEXT, ladder TEXT)""")
    events = []
    for aid in app_ids:
        try:
            cur = pierce.appstore_web(aid)
        except Exception as e:
            events.append({"app_id": aid, "error": str(e)[:60]}); continue
        ladder = cur.get("iap_ladder") or []
        if not ladder and "raw_iap_prices" in cur:
            ladder = [{"name": f"sku{i+1}", "price": p}
                      for i, p in enumerate(cur["raw_iap_prices"])]
        ts = datetime.datetime.utcnow().isoformat(timespec="seconds")
        prev_row = con.execute("""SELECT ts, ladder FROM iap_history WHERE app_id=?
            ORDER BY ts DESC LIMIT 1""", (str(aid),)).fetchone()
        con.execute("INSERT INTO iap_history VALUES (?,?,?)",
                    (ts, str(aid), json.dumps(ladder)))
        con.commit()
        if not prev_row:
            events.append({"app_id": aid, "event": "baseline_recorded",
                           "skus": len(ladder)}); continue
        try:
            prev = json.loads(prev_row[1])
        except Exception:
            continue
        pmap = {p["name"]: p["price"] for p in prev}
        cmap = {p["name"]: p["price"] for p in ladder}
        for name, price in cmap.items():
            if name in pmap and price < pmap[name]:
                events.append({"app_id": aid, "event": "PRICE_DROP", "sku": name,
                               "was": pmap[name], "now": price, "seen_ts": ts})
            elif name in pmap and price > pmap[name]:
                events.append({"app_id": aid, "event": "PRICE_RAISE", "sku": name,
                               "was": pmap[name], "now": price, "seen_ts": ts})
        for name in cmap.keys() - pmap.keys():
            events.append({"app_id": aid, "event": "NEW_SKU", "sku": name,
                           "price": cmap[name], "seen_ts": ts})
    return events

if __name__ == "__main__":
    import sys
    c = sys.argv[1] if len(sys.argv) > 1 else "expand"
    if c == "expand":
        sf = sys.argv[2] if len(sys.argv) > 2 else "us"
        seeds = sys.argv[3:] or ["budget tracker"]
        print(json.dumps(expand(seeds, sf)[:20], indent=1)[:2200])
    elif c == "promo":
        print(json.dumps(promo_scan(sys.argv[2:]), indent=1)[:1800])
