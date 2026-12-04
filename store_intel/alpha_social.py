"""alpha_social.py — trending external alpha, keyless (no YouTube).
  reddit_spike  : new-hot post velocity per subreddit vs its baseline
  featuring     : App Store 'Editors' Choice / featured badges sniff on app page
  tiktok_velocity: hashtag video-count growth proxy (fragile, best-effort)
All read-only public endpoints. Outputs AlphaEvents + optional sqlite log."""

import json, sqlite3, pathlib, datetime, urllib.request, urllib.parse, re, html

HERE = pathlib.Path(__file__).parent
DB = HERE / "intel.db"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/126"}


def _get(url, timeout=20):
    """Plain static fetch, browser-realistic headers."""
    import random

    h = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36",
        "Accept-Language": "en-US,en;q=0.9",
    }
    req = urllib.request.Request(url, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def _get_cdp(url, timeout=35):
    """Rendered-HTML fetch via local CDP Chrome (bypasses UA/JS walls).
    Opens a temp tab, waits for body, returns outerHTML, closes tab."""
    import urllib.request as ur, json as _j, time as _t

    base = "http://127.0.0.1:9222"
    ctl = ur.Request(base + "/json/new?" + urllib.parse.quote(url, safe=":/?=&"), method="PUT")
    with ur.urlopen(ctl, timeout=10) as r:
        tgt = _j.loads(r.read().decode())
    tid = tgt["id"]
    try:
        deadline = _t.time() + timeout
        while _t.time() < deadline:
            page = _fetch_via_ws(tid, url, deadline)
            if page and len(page) > 8000:
                return page
            _t.sleep(1.5)
        return page or ""
    finally:
        try:
            ur.urlopen(ur.Request(f"{base}/json/close/{tid}"), timeout=5).read()
        except Exception:
            pass


def _fetch_via_ws(target_id, url, deadline):
    """Minimal CDP ws client: navigate, wait, grab outerHTML. stdlib only."""
    import socket, base64, os, struct, _thread

    try:
        import urllib.request as ur, json as _j

        with ur.urlopen(f"http://127.0.0.1:9222/json", timeout=10) as r:
            tabs = _j.loads(r.read().decode())
        tab = next(t for t in tabs if t["id"] == target_id)
        ws_url = tab["webSocketDebuggerUrl"].replace("ws://", "")
        host, path = ws_url.split("/", 1)
        sock = socket.create_connection((host, int(host.split(":")[1]) if ":" in host else 9222), timeout=10)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (
            f"GET /{path} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\n"
            f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        )
        sock.sendall(req.encode())
        resp = b""
        while b"\r\n\r\n" not in resp:
            resp += sock.recv(4096)
        msgid = [0]

        def send(method, params):
            msgid[0] += 1
            payload = _j.dumps({"id": msgid[0], "method": method, "params": params}).encode()
            hdr = bytearray([0x81])
            n = len(payload)
            mask = os.urandom(4)
            if n < 126:
                hdr.append(0x80 | n)
            elif n < 65536:
                hdr.append(0x80 | 126)
                hdr += struct.pack(">H", n)
            else:
                hdr.append(0x80 | 127)
                hdr += struct.pack(">Q", n)
            hdr += mask
            masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
            sock.sendall(bytes(hdr) + masked)

        def recv_exact(n):
            buf = b""
            while len(buf) < n:
                chunk = sock.recv(n - len(buf))
                if not chunk:
                    raise ConnectionError("ws closed")
                buf += chunk
            return buf

        def recv_msg():
            b1, b2 = recv_exact(2)
            ln = b2 & 0x7F
            if ln == 126:
                ln = struct.unpack(">H", recv_exact(2))[0]
            elif ln == 127:
                ln = struct.unpack(">Q", recv_exact(8))[0]
            data = recv_exact(ln)
            try:
                return _j.loads(data.decode("utf-8", "replace"))
            except Exception:
                return {}

        send(
            "Runtime.evaluate",
            {"expression": "document.body ? document.body.outerHTML.length : 0", "returnByValue": True},
        )
        import time as _t2

        html_holder = [""]
        while _t2.time() < deadline:
            try:
                send("Runtime.evaluate", {"expression": "document.documentElement.outerHTML", "returnByValue": True})
            except Exception:
                break
            got = None
            for _ in range(8):
                try:
                    m = recv_msg()
                    if m.get("id") and "result" in m:
                        got = m["result"].get("result", {}).get("value", "")
                        break
                except Exception:
                    return html_holder[0]
            if got and len(got) > 8000:
                html_holder[0] = got
                return got
            _t2.sleep(1.0)
        return html_holder[0]
    except Exception:
        return ""


def _smart_get(url, timeout=25):
    """Static fetch first; CDP rendered fallback when blocked/thin."""
    try:
        page = _get(url, timeout=timeout)
        if page and len(page) > 4000:
            return page
    except Exception:
        pass
    return _get_cdp(url, timeout=timeout)


# ---------- 1. REDDIT SPIKE RADAR ----------
def _reddit_init():
    c = sqlite3.connect(DB)
    c.execute("""CREATE TABLE IF NOT EXISTS reddit_baseline(
        ts TEXT, subreddit TEXT, avg_hot_age_hours REAL, sampled INTEGER)""")
    return c


def reddit_spike(subreddits, match_terms=None, threshold_factor=2.0):
    """Hot-feed average post-age far below baseline = surge (fresh flood)."""
    con = _reddit_init()
    now = datetime.datetime.utcnow().timestamp()
    out = []
    mt = [m.lower() for m in (match_terms or [])]
    for sub in subreddits:
        try:
            d = None
            # Attempt chain: www.json → old.json → WS pull(JSON in HTML)
            for u in (
                f"https://www.reddit.com/r/{sub}/hot.json?limit=50&raw_json=1",
                f"https://old.reddit.com/r/{sub}/hot.json?limit=50&raw_json=1",
            ):
                try:
                    d = json.loads(_get(u))
                    break
                except Exception:
                    continue
            if d is None:
                page = _smart_get(f"https://old.reddit.com/r/{sub}/hot/", timeout=40)
                ages = []
                posts = 0
                now = datetime.datetime.utcnow().timestamp()
                for tm in re.finditer(r'datetime="([^"]+)"', page):
                    iso = tm.group(1).replace("+00:00", "")
                    try:
                        dt = datetime.datetime.fromisoformat(iso)
                        ages.append(abs(now - dt.replace(tzinfo=datetime.timezone.utc).timestamp()))
                        posts += 1
                    except Exception:
                        pass
                if posts < 5:
                    raise RuntimeError("old-reddit parse yielded no timestamps")
                matching = 0
                for m2 in re.finditer(r'<a class="title[^"]*"[^>]*>([^<]+)</a>', page):
                    if any(t in m2.group(1).lower() for t in mt):
                        matching += 1
                avg_h = round(sum(ages) / len(ages) / 3600, 2)
            prev = con.execute(
                """SELECT avg_hot_age_hours FROM reddit_baseline
                WHERE subreddit=? ORDER BY ts DESC LIMIT 1""",
                (sub,),
            ).fetchone()
            ts = datetime.datetime.utcnow().isoformat(timespec="seconds")
            con.execute("INSERT INTO reddit_baseline VALUES (?,?,?,?)", (ts, sub, avg_h, len(ages)))
            con.commit()
            spike = None
            if prev and prev[0] > 0:
                factor = round(prev[0] / max(avg_h, 0.01), 2)
                spike = {
                    "subreddit": sub,
                    "avg_hot_age_h": avg_h,
                    "baseline_h": round(prev[0], 2),
                    "freshness_factor": factor,
                    "matching_posts": matching,
                    "event": "SURGE" if factor >= threshold_factor else "normal",
                }
            else:
                spike = {
                    "subreddit": sub,
                    "avg_hot_age_h": avg_h,
                    "event": "baseline_recorded",
                    "matching_posts": matching,
                }
            out.append(spike)
        except Exception as e:
            out.append({"subreddit": sub, "error": str(e)[:60]})
    return out


# ---------- 2. FEATURING DETECTOR ----------
FEAT_PATTERNS = [
    (r"Editors[\'’]? Choice", "EDITORS_CHOICE"),
    (r"app-of-the-day|App of the Day", "APP_OF_THE_DAY"),
    (r"App of the Week|app-of-the-week", "APP_OF_THE_WEEK"),
    (r'"featuredStory"|data-test="featured"', "FEATURED_STORY"),
    (r"New Apps We Love|new-apps-we-love", "NEW_APPS_WE_LOVE"),
    (r"Trending|trending-badge", "TRENDING_BADGE"),
]


def featuring(app_id, storefront="us"):
    try:
        page = _get(f"https://apps.apple.com/{storefront}/app/id{app_id}")
    except Exception as e:
        return {"app_id": str(app_id), "error": str(e)[:60]}
    badges = []
    for pat, label in FEAT_PATTERNS:
        if re.search(pat, page, re.I):
            badges.append(label)
    tb = re.search(r'"[Tt]rending"\s*[:,]\s*(?:true|1)', page)
    if tb and "TRENDING_TRUE" not in badges:
        badges.append("TRENDING_TRUE")
    return {
        "app_id": str(app_id),
        "storefront": storefront,
        "featured_badges": badges,
        "alpha_note": ("FREE INSTALL CHANNEL ACTIVE — mimic meta + strike timing" if badges else "none observed"),
    }


# ---------- 3. TIKTOK HASHTAG VELOCITY (best-effort, fragile) ----------
def tiktok_velocity(hashtag):
    url = f"https://www.tiktok.com/tag/{urllib.parse.quote(hashtag)}"
    try:
        page = _smart_get(url, timeout=45)
    except Exception as e:
        return {"hashtag": hashtag, "error": str(e)[:60]}
    m = (
        re.search(r"([\d.,]+)([BMK]?)\s*videos", page)
        or re.search(r'"videoCount":(\d+)', page)
        or re.search(r'"stats":\s*\{[^}]*"videoCount":\s*(\d+)', page)
    )
    views = re.search(r'"viewCount":(\d+)', page) or re.search(r'"stats":\s*\{[^}]*"viewCount":\s*(\d+)', page)
    out = {"hashtag": hashtag, "parse_quality": "fragile+rendered-fallback"}
    if m:
        raw = m.group(1)
        suf = m.group(2)
        if raw:
            num = float(raw.replace(",", "")) if "," in raw or "." in raw else None
            mult = {"B": 1e9, "M": 1e6, "K": 1e3}.get(suf, 1)
            if num is None and raw.isdigit():
                out["videos_approx"] = int(raw)
            elif num is not None:
                out["videos_approx"] = int(num * mult)
    if views:
        out["views_total"] = int(views.group(1))
    if "videos_approx" in out:
        con = sqlite3.connect(DB)
        con.execute("""CREATE TABLE IF NOT EXISTS tiktok_hist(
            ts TEXT, hashtag TEXT, videos INTEGER, views INTEGER)""")
        con.execute(
            "INSERT INTO tiktok_hist VALUES (?,?,?,?)",
            (
                datetime.datetime.utcnow().isoformat(timespec="seconds"),
                hashtag,
                out["videos_approx"],
                out.get("views_total"),
            ),
        )
        con.commit()
        prev = con.execute(
            """SELECT videos FROM tiktok_hist WHERE hashtag=?
            AND ts < (SELECT MAX(ts) FROM tiktok_hist WHERE hashtag=?)
            ORDER BY ts DESC LIMIT 1""",
            (hashtag, hashtag),
        ).fetchone()
        if prev:
            out["growth_since_last"] = out["videos_approx"] - prev[0]
    return out


if __name__ == "__main__":
    import sys

    c = sys.argv[1]
    if c == "reddit":
        print(json.dumps(reddit_spike(sys.argv[2:], match_terms=[]), indent=1)[:1600])
    elif c == "feat":
        print(json.dumps(featuring(sys.argv[2], *(sys.argv[3:4] or ["us"])), indent=1))
    elif c == "tiktok":
        print(json.dumps(tiktok_velocity(sys.argv[2]), indent=1))
