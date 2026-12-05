"""
X (Twitter) digest helper for the daily "Twitter analysis" routine.

The routine reads each account's profile in the user's logged-in Chrome (Claude in
Chrome), so no X API is needed. This script keeps the bookkeeping:

    python xfeed.py --plan                 # start of run: accounts, last-read post per account,
                                           # the extraction snippet, output paths; records the run start
    python xfeed.py --seen HANDLE POST_ID  # after reading an account: remember its newest post
    python xfeed.py --index                # rebuild xfeed/index.json for the page
    python xfeed.py --cleanup              # delete this run's browser screenshots from disk
    python xfeed.py --kpak                 # score @kpakcharts alerts (kpakcharts_trades.json -> kpakcharts_score.json)

Post IDs on X grow over time, so "newer than the last-read ID" is exact.
Screenshots taken by the browser tools are stored by the Claude app under
~/.claude/projects/*/<session>/tool-results/; --cleanup deletes the browser-tool
image files there that were created since --plan ran (this run's screenshots).
"""

import os, sys, json, glob, time, argparse
from datetime import datetime
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.abspath(__file__))
XDIR = os.path.join(ROOT, "xfeed")
STATE = os.path.join(XDIR, "state.json")
RUN_START = os.path.join(XDIR, ".run_start")          # git-ignored
ET = ZoneInfo("America/New_York")
ACCOUNTS = ["DeItaone", "TheProfInvestor", "pelositracker", "mmonis", "asklivermore", "FL0WG0D", "BeardoTrader",
            "TrendSpider", "kpak82", "unusual_whales", "Mr_Derivatives", "DSAkdag", "HeidingOut", "TradersMastery",
            "zerohedge", "jaykaeppel", "amitisinvesting", "Bluekurtic", "KobeissiLetter", "Hamza98026191", "VolumeLeaders",
            "onestoplossx", "GAndersonTrades", "VolSignals", "kpakcharts"]
MAX_POSTS = 30          # newest posts read per account per run (two or three runs a day)
FIRST_RUN_HOURS = 24    # with no saved position, read the last 24 hours
SHOT_GLOBS = ["mcp-claude-in-chrome-blob-*", "mcp-Claude_Browser-blob-*", "mcp-computer-use-blob-*"]

# Paste into the browser's JavaScript tool on a profile page: returns the visible posts.
EXTRACT_JS = r"""[...document.querySelectorAll('article[data-testid="tweet"]')].map(a => {
  const link = [...a.querySelectorAll('a[href*="/status/"]')].map(x => x.getAttribute('href')).find(h => /\/status\/\d+$/.test(h));
  const ctx = a.querySelector('[data-testid="socialContext"]');
  return {id: link ? link.split('/').pop() : null, handle: link ? link.split('/')[1] : null,
          time: a.querySelector('time')?.getAttribute('datetime'), context: ctx ? ctx.innerText : '',
          text: a.querySelector('[data-testid="tweetText"]')?.innerText || '',
          images: a.querySelectorAll('img[src*="pbs.twimg.com/media"]').length, video: !!a.querySelector('video')};
})"""


SLOT_SUFFIX = {"morning": "am", "midday": "mid", "evening": "pm"}


def _digests():
    """Digest files oldest first. Sorts by date, then am < mid < pm (plain YYYY-MM-DD.md counts as am)."""
    order = {"am": 0, "mid": 1, "pm": 2}
    def key(f):
        name = os.path.basename(f)[:-3]
        tag, _, n = name[11:].partition("-")          # extra runs in a slot: 2026-10-14-pm-2
        return name[:10], order.get(tag, 0), int(n or 1)
    return sorted(glob.glob(os.path.join(XDIR, "20*.md")), key=key)


def _load():
    try:
        return json.load(open(STATE, encoding="utf-8"))
    except Exception:
        return {}


def plan():
    os.makedirs(XDIR, exist_ok=True)
    open(RUN_START, "w").write(str(time.time()))
    st, now = _load(), datetime.now(ET)
    # runs: 9:00 ET daily (morning), 13:00 ET daily (midday), 18:00 ET daily (evening)
    slot = "morning" if now.hour < 12 else "midday" if now.hour < 16 else "evening"
    did = f"{now:%Y-%m-%d}-{SLOT_SUFFIX[slot]}"
    n = 2
    while os.path.exists(os.path.join(XDIR, did + ".md")):   # a second run in the same slot gets its own edition
        did = f"{now:%Y-%m-%d}-{SLOT_SUFFIX[slot]}-{n}"
        n += 1
    print(f"RUN_DATE={now:%Y-%m-%d}")
    print(f"RUN_ID={did}")
    print(f"EDITION={slot}")
    print(f"WRITE_DIGEST_TO=xfeed/{did}.md")
    print("ACCOUNT_NOTES=xfeed/accounts.md")
    prev = _digests()
    if prev:
        print("PREVIOUS_DIGEST=xfeed/" + os.path.basename(prev[-1]))
    print(f"MAX_POSTS_PER_ACCOUNT={MAX_POSTS}")
    print("\nACCOUNTS (handle | read posts with ID greater than)")
    for h in ACCOUNTS:
        last = st.get(h, {}).get("last_id")
        print(f"  {h} | {last if last else f'none yet: read the last {FIRST_RUN_HOURS} hours'}")
    print("\nEXTRACT_JS (run on each profile page with the browser JavaScript tool):")
    print(EXTRACT_JS)


def seen(handle, post_id):
    st = _load()
    cur = st.get(handle, {}).get("last_id")
    if not cur or int(post_id) > int(cur):
        st[handle] = {"last_id": str(post_id), "updated": datetime.now(ET).strftime("%Y-%m-%d %H:%M")}
        json.dump(st, open(STATE, "w", encoding="utf-8"), indent=1)
        print(f"{handle}: last read post is now {post_id}")
    else:
        print(f"{handle}: kept {cur} (not older)")


def index():
    items = []
    for f in reversed(_digests()):
        title = next((l.lstrip("# ").strip() for l in open(f, encoding="utf-8") if l.startswith("# ")), os.path.basename(f))
        items.append({"id": os.path.basename(f)[:-3], "file": os.path.basename(f), "title": title})
    json.dump({"digests": items, "accounts_file": "accounts.md"}, open(os.path.join(XDIR, "index.json"), "w", encoding="utf-8"), indent=1)
    print(f"index: {len(items)} digests")


def cleanup():
    """Delete browser-tool screenshots created since --plan (i.e. during this run)."""
    try:
        since = float(open(RUN_START).read().strip())
    except Exception:
        since = time.time() - 6 * 3600            # no marker: only the last 6 hours
    base = os.path.join(os.path.expanduser("~"), ".claude", "projects")
    n = size = 0
    for pat in SHOT_GLOBS:
        for f in glob.glob(os.path.join(base, "*", "*", "tool-results", pat)):
            try:
                if os.path.getmtime(f) >= since - 60:
                    size += os.path.getsize(f)
                    os.remove(f)
                    n += 1
            except OSError:
                pass
    print(f"cleanup: deleted {n} screenshots ({size / 1e6:.1f} MB) created during this run")


# ---------------------------------------------------------------- @kpakcharts trade scorecard
KPAK_TRADES = os.path.join(XDIR, "kpakcharts_trades.json")
KPAK_SCORE = os.path.join(XDIR, "kpakcharts_score.json")
YF = {"SPX": "^SPX", "NDX": "^NDX", "VIX": "^VIX", "RUT": "^RUT", "DJI": "^DJI"}


def _closes(tickers, start):
    import yfinance as yf
    out = {}
    for t in sorted(set(tickers)):
        try:
            tk = yf.Ticker(YF.get(t, t))
            df = tk.history(start=start, interval="1d", auto_adjust=False)
            df.index = df.index.tz_localize(None)
            df = df[["Open", "Low", "High", "Close"]].copy()
            # Yahoo back-adjusts for splits; undo that so prices match what he posted at the time
            for d, r in tk.splits.items():
                d = d.tz_localize(None).normalize()
                if r and d > df.index[0]:
                    df.loc[df.index < d] *= float(r)
            out[t] = df
        except Exception as e:
            print(f"no prices for {t}: {e}")
    return out


def _score_trade(t, px, today):
    exits = t.get("exits") or []
    done = sum(float(e.get("part", 1)) for e in exits)
    rem = max(0.0, round(1 - done, 4))
    kind = t["kind"]
    realized = sum(float(e.get("part", 1)) * float(e["price"]) for e in exits)
    method = ["his exits"] if exits else []
    df = px.get(t["ticker"])
    value, status, note = None, None, ""
    if rem > 0 and kind in ("put", "call", "call credit spread", "put credit spread"):
        exp = t.get("expiry")
        if exp and exp <= today and df is not None:
            s = df.loc[:exp, "Close"]
            if len(s):
                S, K = float(s.iloc[-1]), float(t["strike"])
                if kind == "call":
                    iv = max(0.0, S - K)
                elif kind == "put":
                    iv = max(0.0, K - S)
                else:
                    K2 = float(t["strike2"]); w = abs(K2 - K)
                    iv = max(0.0, min(S - K, w)) if kind == "call credit spread" else max(0.0, min(K - S, w))
                realized += rem * iv; rem = 0.0
                method.append(f"held to expiry ({t['ticker']} {S:.2f} on {exp}: worth {iv:.2f})")
    if rem > 0 and kind == "stock" and df is not None:
        stop = t.get("stop")
        if stop is None and t.get("stop_pct"):
            stop = float(t["entry"]) * (1 - float(t["stop_pct"]) / 100)
        moves = sorted(t.get("stop_moves") or [], key=lambda m: m["date"])
        stop_off, dropped = t.get("stop_off"), t.get("dropped")
        for d, row in df.loc[t["date"]:].iloc[1:].iterrows():
            ds = f"{d:%Y-%m-%d}"
            if dropped and ds >= dropped:
                break
            for m in moves:
                if m["date"] < ds:
                    stop = float(m["level"]) if stop is None else max(stop, float(m["level"]))
            if stop_off and ds > stop_off and not any(m["date"] >= stop_off for m in moves):
                stop = None
            if stop is not None and ds > t["date"] and float(row["Low"]) <= stop:
                fill = min(float(row["Open"]), stop)
                realized += rem * fill; rem = 0.0
                method.append(f"stop hit on {ds} at {fill:.2f} (price data)")
                break
        if rem > 0 and dropped:
            s_ = df.loc[:dropped, "Close"]
            s_ = s_[[f"{d:%Y-%m-%d}" < dropped for d in s_.index]]
            if len(s_):
                c = float(s_.iloc[-1])
                realized += rem * c; rem = 0.0
                method.append(f"left his position list without an exit post; valued at the {s_.index[-1]:%Y-%m-%d} close {c:.2f}")
        if rem > 0:
            last = float(df["Close"].iloc[-1])
            value = realized + rem * last
            note = f"open: {rem:.0%} still held, marked at {last:.2f}"
    if rem > 0 and value is None:
        status = "open"
        note = note or f"open: {rem:.0%} still held" + (f" (expires {t.get('expiry')})" if t.get("expiry") else "")
    entry = float(t["entry"])
    if "credit spread" in kind:
        w = abs(float(t["strike2"]) - float(t["strike"]))
        val = realized if rem == 0 else None
        ret = (entry - val) / (w - entry) if val is not None else None
    else:
        val = realized if rem == 0 else value
        ret = val / entry - 1 if val is not None else None
    if status is None:
        status = "open" if rem > 0 else ("win" if ret > 0 else "loss")
    return {**t, "status": status, "ret_pct": None if ret is None else round(ret * 100, 1),
            "method": "; ".join(method) or "", "silent": not exits and status != "open",
            "note": "; ".join(x for x in (t.get("note", ""), note) if x)}


def kpak():
    """Score @kpakcharts' alerts in xfeed/kpakcharts_trades.json -> xfeed/kpakcharts_score.json."""
    led = json.load(open(KPAK_TRADES, encoding="utf-8"))
    trades = led["trades"]
    today = datetime.now(ET).strftime("%Y-%m-%d")
    px = _closes([t["ticker"] for t in trades], min(t["date"] for t in trades)) if trades else {}
    rows = sorted((_score_trade(t, px, today) for t in trades), key=lambda r: r["date"], reverse=True)
    closed = [r for r in rows if r["status"] in ("win", "loss")]

    def summ(rs):
        if not rs:
            return {"n": 0}
        r = sorted(x["ret_pct"] for x in rs)
        w = [x for x in r if x > 0]
        return {"n": len(r), "wins": len(w), "losses": len(r) - len(w), "win_rate": round(len(w) / len(r) * 100),
                "avg_ret": round(sum(r) / len(r), 1), "median_ret": r[len(r) // 2], "best": r[-1], "worst": r[0],
                "sum_ret": round(sum(r), 1)}
    out = {"updated": datetime.now(ET).strftime("%Y-%m-%d %H:%M ET"), "since": led.get("since"),
           "method": led.get("method", ""), "all": summ(closed),
           "announced": summ([r for r in closed if not r["silent"]]),
           "silent": summ([r for r in closed if r["silent"]]),
           "open": len([r for r in rows if r["status"] == "open"]),
           "by_kind": {k: summ([r for r in closed if r["kind"] == k]) for k in sorted({r["kind"] for r in closed})},
           "trades": rows}
    json.dump(out, open(KPAK_SCORE, "w", encoding="utf-8"), indent=1)
    a = out["all"]
    print(f"kpakcharts: {a.get('n', 0)} closed, win rate {a.get('win_rate')}%, avg {a.get('avg_ret')}%, open {out['open']}")


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--seen", nargs=2, metavar=("HANDLE", "POST_ID"))
    ap.add_argument("--index", action="store_true")
    ap.add_argument("--cleanup", action="store_true")
    ap.add_argument("--kpak", action="store_true", help="score @kpakcharts alerts")
    a = ap.parse_args()
    if a.plan: plan()
    elif a.seen: seen(*a.seen)
    elif a.index: index()
    elif a.cleanup: cleanup()
    elif a.kpak: kpak()
    else: ap.print_help()
