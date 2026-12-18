"""
Fibonacci levels drawn the way chart traders draw them on a weekly chart
(e.g. the SPY chart @The_Blake_VIC posted in Dec 2026):

  1. cycle retracement: the whole move from the major low to the major high
     (SPY: Apr 2025 low -> Oct 2026 high), levels 0.236 / 0.382 / 0.5 / 0.618 / 0.786;
  2. last-leg retracement: the last big leg into that high
     (SPY: Mar 2026 low -> Oct 2026 high);
  3. extension of the first move away from the high, projected from the high
     (SPY: Oct 2026 high -> Nov 2026 low, 1.236 / 1.618 / 2.0): where a second leg down would end
     if it is related to the first one.
Mirror images are used when the most recent major extreme is a low (a downtrend):
retracements of the decline become resistances and the first bounce is extended upward.

Prices are UNADJUSTED (as on TradingView), so the lines match other people's charts;
most of the site uses dividend-adjusted prices, which shifts old anchors by a few dollars.
Where levels from different swings land within 0.6% of each other, or on an old swing
high/low, they are reported as a confluence zone: those are the ones that matter.

Usage:  python fibs.py SPY QQQ
"""
import sys
import json
import numpy as np
import pandas as pd
import yfinance as yf

RETR = (0.236, 0.382, 0.5, 0.618, 0.786)
EXT = (1.236, 1.618, 2.0)
CONF = 0.006          # levels within 0.6% of each other form one zone
RANGE = 0.30          # report levels within 30% of price


def load_raw(sym, period="5y"):
    df = yf.Ticker(sym).history(period=period, interval="1d", auto_adjust=False)
    if df.empty:
        raise ValueError(f"no data for {sym}")
    df = df[["Open", "High", "Low", "Close"]].dropna()
    df.index = df.index.tz_localize(None)
    try:                                   # today's bar is often missing until after the close
        import patterns as P
        df = P._append_today(df, sym)
    except Exception:
        pass
    return df


def _d(df, i):
    return f"{df.index[i]:%Y-%m-%d}"


def _atr_pct(df, n=14):
    h, l, c = df["High"], df["Low"], df["Close"]
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    return float((tr.rolling(n).mean() / c).iloc[-1])


def _swing_points(df, pct):
    """Simple zigzag: alternating highs and lows that differ by at least pct."""
    h, l = df["High"].values, df["Low"].values
    pts, d, ie, ih0, il0 = [], 0, 0, 0, 0
    for i in range(1, len(df)):
        if d == 0:
            if h[i] > h[ih0]: ih0 = i
            if l[i] < l[il0]: il0 = i
            if h[ih0] / l[il0] - 1 >= pct:
                if il0 < ih0: pts.append(("L", il0, float(l[il0]))); d, ie = 1, ih0
                else: pts.append(("H", ih0, float(h[ih0]))); d, ie = -1, il0
            continue
        if d == 1 and h[i] > h[ie]: ie = i
        elif d == -1 and l[i] < l[ie]: ie = i
        elif d == 1 and 1 - l[i] / h[ie] >= pct:
            pts.append(("H", ie, float(h[ie]))); d, ie = -1, i
        elif d == -1 and h[i] / l[ie] - 1 >= pct:
            pts.append(("L", ie, float(l[ie]))); d, ie = 1, i
    return pts


def fib_levels(df, price=None):
    df = df.tail(756)                       # 3 years
    price = float(price or df["Close"].iloc[-1])
    h, l = df["High"].values, df["Low"].values
    n = len(df)
    w = df.iloc[-504:]                      # major extremes: last 2 years
    ih = n - len(w) + int(np.argmax(w["High"].values))
    il = n - len(w) + int(np.argmin(w["Low"].values))
    ap = _atr_pct(df)
    min_move = max(0.05, 4 * ap)
    swings, levels = [], []

    def add_retr(a_i, b_i, up, name):
        lo, hi = (l[a_i], h[b_i]) if up else (l[b_i], h[a_i])
        rng = hi - lo
        if rng / lo < min_move:
            return
        lab = (f"{_d(df, a_i)} low {lo:.2f} → {_d(df, b_i)} high {hi:.2f}" if up
               else f"{_d(df, a_i)} high {hi:.2f} → {_d(df, b_i)} low {lo:.2f}")
        swings.append({"name": name, "kind": "retracement", "swing": lab})
        for r in RETR:
            levels.append({"price": round(hi - r * rng if up else lo + r * rng, 2), "ratio": r, "set": name, "swing": lab})

    def add_ext(e_i, x_i, up, name):
        # up=True: high at e_i, then a drop to x_i, projected below the high
        a, b = (h[e_i], l[x_i]) if up else (l[e_i], h[x_i])
        mv = abs(a - b)
        if mv / min(a, b) < min_move:
            return
        lab = (f"{_d(df, e_i)} high {a:.2f} → {_d(df, x_i)} low {b:.2f}" if up
               else f"{_d(df, e_i)} low {a:.2f} → {_d(df, x_i)} high {b:.2f}")
        swings.append({"name": name, "kind": "extension", "swing": lab})
        for k in EXT:
            levels.append({"price": round(a - k * mv if up else a + k * mv, 2), "ratio": k, "set": name, "swing": lab})

    if ih >= il:      # most recent major extreme is a high: up-cycle
        c_i = max(0, ih - 504) + int(np.argmin(l[max(0, ih - 504):ih + 1]))
        add_retr(c_i, ih, True, "cycle")
        g_i = max(0, ih - 252) + int(np.argmin(l[max(0, ih - 252):ih + 1]))
        if g_i > c_i and l[g_i] > l[c_i] * 1.03:
            add_retr(g_i, ih, True, "last leg")
        if n - 1 - ih >= 5:
            x_i = ih + 1 + int(np.argmin(l[ih + 1:]))
            if x_i < n - 1 or price > l[x_i]:
                add_ext(ih, x_i, True, "first drop")
    else:             # most recent major extreme is a low: down-cycle
        c_i = max(0, il - 504) + int(np.argmax(h[max(0, il - 504):il + 1]))
        add_retr(c_i, il, False, "cycle")
        g_i = max(0, il - 252) + int(np.argmax(h[max(0, il - 252):il + 1]))
        if g_i > c_i and h[g_i] < h[c_i] / 1.03:
            add_retr(g_i, il, False, "last leg")
        if n - 1 - il >= 5:
            x_i = il + 1 + int(np.argmax(h[il + 1:]))
            add_ext(il, x_i, False, "first bounce")

    # old swing highs / lows (weekly-scale) to test confluence against
    piv = [(k, i, p) for k, i, p in _swing_points(df, max(0.07, 5 * ap))]
    levels = [x for x in levels if abs(x["price"] / price - 1) <= RANGE]
    for x in levels:
        x["role"] = "support" if x["price"] < price else "resistance"
        x["dist_pct"] = round((x["price"] / price - 1) * 100, 2)
        x["label"] = f"fib {x['ratio']} of the {x['set']} ({x['swing']})"
    # confluence zones
    pts = sorted([(x["price"], f"{x['set']} {x['ratio']}") for x in levels] +
                 [(p, f"swing {'high' if k == 'H' else 'low'} {_d(df, i)}") for k, i, p in piv if abs(p / price - 1) <= RANGE])
    zones, cur = [], []
    for p in pts:
        if cur and p[0] / cur[0][0] - 1 > CONF:
            zones.append(cur); cur = []
        cur.append(p)
    if cur: zones.append(cur)
    conf = []
    for z in zones:
        fibs_in = [m for _, m in z if not m.startswith("swing")]
        sets = {m.rsplit(" ", 1)[0] for m in fibs_in}
        if fibs_in and (len(sets) >= 2 or len(z) > len(fibs_in)):
            lo_, hi_ = z[0][0], z[-1][0]
            conf.append({"low": round(lo_, 2), "high": round(hi_, 2), "mid": round((lo_ + hi_) / 2, 2),
                         "role": "support" if hi_ < price else "resistance" if lo_ > price else "at price",
                         "dist_pct": round(((lo_ + hi_) / 2 / price - 1) * 100, 2), "members": [m for _, m in z]})
    for x in levels:
        x["confluence"] = any(c["low"] <= x["price"] <= c["high"] for c in conf)
    levels.sort(key=lambda x: -x["price"])
    out = {"price": round(price, 2), "asof": _d(df, n - 1), "swings": swings, "levels": levels, "confluence": conf,
           "note": "unadjusted prices; retracement ratios measured from the high (0) to the low (1) as charting tools do"}
    return json.loads(json.dumps(out, default=float))      # plain floats, not numpy


def text(sym, f):
    L = [f"{sym} Fibonacci levels (price {f['price']}, {f['asof']})"]
    for s in f["swings"]:
        L.append(f"  {s['name']} {s['kind']}: {s['swing']}")
        xs = [x for x in sorted(f["levels"], key=lambda x: x["ratio"]) if x["set"] == s["name"]]
        L.append("    " + ("; ".join(f"{x['ratio']} = {x['price']}{' *' if x['confluence'] else ''}" for x in xs)
                          or "(all levels more than 30% from price)"))
    for c in f["confluence"]:
        L.append(f"  confluence {c['low']}–{c['high']} ({c['role']}, {c['dist_pct']:+}%): {', '.join(c['members'])}")
    return "\n".join(L)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    for s in sys.argv[1:] or ["SPY"]:
        print(text(s.upper(), fib_levels(load_raw(s.upper()))))
