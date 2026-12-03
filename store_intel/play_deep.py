"""play_deep.py — Google Play deep drill (keyless, public pages).
Tracks per-package history: rating, downloads band, updated label, page
fingerprint, What's-new excerpt (best-effort), neighbor shelf. Diffing two
visits yields ALPHA EVENTS: band jumps, rating swings, changelog changes."""
import json, re, html, sqlite3, pathlib, datetime, difflib
import pierce

HERE = pathlib.Path(__file__).parent
DB = HERE / "intel.db"

def _con():
    c = sqlite3.connect(DB)
    c.executescript("""CREATE TABLE IF NOT EXISTS play_history(
        ts TEXT, package TEXT, rating REAL, downloads_band TEXT,
        updated_label TEXT, page_hash TEXT, whats_new TEXT, neighbors TEXT);
    CREATE INDEX IF NOT EXISTS ix_play ON play_history(package, ts);""")
    return c

_WHATS_NEW_TRIES = [
    r'(?is)data-g-id="description">(.*?)</div>',
    r"(?is)What.s new(.{0,2500}?)(?:</section>|</div>)",
    r'(?is)"description":"([^"]{20,600})"',
]

def _extract_whats_new(page):
    for pat in _WHATS_NEW_TRIES:
        m = re.search(pat, page)
        if m:
            txt = html.unescape(re.sub(r"<[^>]+>", " ", m.group(1)))
            txt = re.sub(r"\s+", " ", txt).strip()
            if len(txt) > 25:
                return txt[:600]
    return None

def track(package, lang="en", country="us"):
    page = pierce._get(f"{pierce.PLAY_HOST}/store/apps/details?id={package}&hl={lang}&gl={country}")
    scout = pierce.play_scout(package, lang, country)
    ts = datetime.datetime.utcnow().isoformat(timespec="seconds")
    h = __import__("hashlib").sha256(page.encode()).hexdigest()[:16]
    neighbors = sorted(set(re.findall(r'/store/apps/details\?id=([a-zA-Z0-9._]{5,60})', page)) - {package})[:12]
    wn = _extract_whats_new(page)
    con = _con()
    prev = con.execute("""SELECT rating, downloads_band, whats_new, neighbors, page_hash
        FROM play_history WHERE package=? ORDER BY ts DESC LIMIT 1""",(package,)).fetchone()
    con.execute("INSERT INTO play_history VALUES (?,?,?,?,?,?,?,?)",
        (ts, package, scout.get("rating"), scout.get("downloads_band"),
         scout.get("updated_label"), h, wn, json.dumps(neighbors)))
    con.commit(); con.close()
    events = []
    if prev:
        pr, pb, pwn, pneigh, ph = prev
        pn = set(json.loads(pneigh or "[]"))
        cn = set(neighbors)
        if pb and scout.get("downloads_band") and pb != scout["downloads_band"]:
            events.append({"type":"downloads_band_change","from":pb,"to":scout["downloads_band"]})
        if pr and scout.get("rating") and abs(pr - scout["rating"]) >= 0.1:
            events.append({"type":"rating_move","from":pr,"to":scout["rating"]})
        if pwn and wn and difflib.SequenceMatcher(None, pwn, wn).ratio() < 0.85:
            events.append({"type":"changelog_updated","excerpt": wn[:220]})
        gained = cn - pn
        if gained:
            events.append({"type":"neighbors_gained","ids":sorted(gained)[:6]})
        if ph != h and not events:
            events.append({"type":"page_changed_minor"})
    scout.update({"tracked_ts": ts, "page_hash": h, "neighbors": neighbors,
                  "whats_new": (wn[:200] if wn else None), "events": events})
    return scout

def history(package):
    con=_con()
    return [dict(zip(("ts","rating","band","updated"),r)) for r in con.execute(
        """SELECT ts, rating, downloads_band, updated_label FROM play_history
           WHERE package=? ORDER BY ts""",(package,))]

if __name__=="__main__":
    import sys
    c=sys.argv[1]
    if c=="track":   print(json.dumps(track(sys.argv[2]), indent=1)[:1400])
    elif c=="hist":  print(json.dumps(history(sys.argv[2]), indent=1))
