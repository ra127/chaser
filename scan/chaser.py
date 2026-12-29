#!/usr/bin/env python3
"""CHASER, halal version: hold the two strongest halal Nasdaq-100 stocks, rescanned every other Friday.

The rule (from the CHASER sheet):
  1. Every other week, rank the Nasdaq-100 stocks by total return over the last six months.
  2. Hold the two strongest, equal money in each.
  3. At the next scan, sell a name that is no longer in the top two and buy what replaced it.
  4. Repeat. No stops, no cash rule, no market filter.
Extra rule (Rabah): only halal stocks. A stock counts as halal when a Shariah-screened ETF that follows
AAOIFI rules (the standard Zoya uses) holds it: SP Funds SPUS, SPTE or SPWO. Anything not found there is left out.

Usage: python3 scan/chaser.py <out_dir> <state.json> <public_picks.json>
Writes <out_dir>/report.json (plain, encrypted later by tools/build.py, never committed),
updates state.json (tickers and dates only) and the small public picks file for the phone widget.
"""
import csv, io, json, math, re, sys, time, urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
      "Accept": "application/json,text/csv,text/html;q=0.9,*/*;q=0.8"}
ANCHOR = date(2027, 1, 8)      # first regular scan Friday; then every 14 days
LOOKBACK_DAYS = 182            # six months
COST = 0.001                   # 10 basis points a side, as in the sheet's test
HALAL_ETFS = ["SPUS", "SPTE", "SPWO"]
SAME_COMPANY = {"GOOG": "GOOGL"}   # two share classes of one company count once


def get(url, tries=3, timeout=30, ua=None):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={**UA, "User-Agent": ua} if ua else UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(2 + 3 * i)
    raise RuntimeError(f"{url}: {last}")


def norm(name):
    n = name.lower().replace("&", " and ")
    n = re.sub(r"\b(the|inc|incorporated|corp|corporation|co|company|plc|ltd|limited|nv|n\.v|sa|ag|se|holdings?|group|class [a-c]|cl [a-c]|common stock|ordinary shares?|american depositary shares?|ads|adr|sponsored|new|com)\b", " ", n)
    return re.sub(r"[^a-z0-9]", "", n)


def nasdaq100():
    """Current Nasdaq-100 members: Nasdaq's own list, Wikipedia as a fallback."""
    try:
        rows = json.loads(get("https://api.nasdaq.com/api/quote/list-type/nasdaq100", tries=2, timeout=15))["data"]["data"]["rows"]
        out = {r["symbol"].strip().upper(): r["companyName"].strip() for r in rows}
        if len(out) >= 95:
            return out, "Nasdaq.com"
    except Exception as e:  # noqa: BLE001
        print("nasdaq list failed:", e)
    out = {}
    for page in ("List_of_NASDAQ-100_companies", "Nasdaq-100"):
        try:
            out = wiki_members(get(f"https://en.wikipedia.org/wiki/{page}"))
        except Exception as e:  # noqa: BLE001
            print("wikipedia failed", page, e)
            continue
        print("wikipedia", page, len(out))
        if len(out) >= 95:
            return out, "Wikipedia"
    raise RuntimeError(f"Nasdaq-100 list too short ({len(out)})")


def wiki_members(html):
    """The members table is the one with about 100 tickers."""
    out = {}
    for tab in re.findall(r"<table[^>]*>(.*?)</table>", html, re.S):
        rows = {}
        for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", tab, re.S):
            cells = [re.sub(r"&amp;", "&", re.sub(r"<[^>]+>", "", c)).strip() for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.S)]
            sym = next((c for c in cells[:3] if re.fullmatch(r"[A-Z]{1,5}(\.[A-Z])?", c)), None)
            name = next((c for c in cells if c and c != sym), None)
            if sym and name and sym not in ("ISIN", "GICS", "ICB", "CIK"):
                rows[sym] = name
        if len(out) < len(rows) <= 110:
            out = rows
    return out


def halal_sets():
    """Tickers and names held by the AAOIFI-screened SP Funds ETFs."""
    tick, names, used = set(), set(), []
    for etf in HALAL_ETFS:
        try:
            text = get(f"https://www.sp-funds.com/wp-content/uploads/data/TidalFG_Holdings_{etf}.csv")
        except Exception as e:  # noqa: BLE001
            print("holdings failed", etf, e)
            continue
        rows = list(csv.DictReader(io.StringIO(text.lstrip("\ufeff"))))
        if not rows:
            continue
        keys = rows[0].keys()
        tk = next((k for k in keys if "ticker" in k.lower()), None)
        nk = next((k for k in keys if "name" in k.lower() and "account" not in k.lower()), None)
        n0 = len(tick)
        for r in rows:
            if tk and r.get(tk):
                tick.add(r[tk].strip().upper().split()[0].replace("/", "."))
            if nk and r.get(nk):
                names.add(norm(r[nk]))
        if len(tick) > n0:
            used.append(etf)
    if "SPUS" not in used:
        raise RuntimeError("SPUS holdings did not load, so halal status is unknown. No picks this run.")
    return tick, names, used


def history(sym, rng="2y"):
    """Daily closes adjusted for dividends and splits (total return), from Yahoo's chart API."""
    for host in ("query1", "query2"):
        try:
            j = json.loads(get(f"https://{host}.finance.yahoo.com/v8/finance/chart/{sym}?range={rng}&interval=1d&events=div%2Csplits", tries=2, ua="Mozilla/5.0"))
            res = j["chart"]["result"][0]
            ts = res["timestamp"]
            adj = res["indicators"]["adjclose"][0]["adjclose"]
            close = res["indicators"]["quote"][0]["close"]
            tz = timezone(timedelta(seconds=res["meta"].get("gmtoffset", -18000)))
            out = [(datetime.fromtimestamp(t, tz).date().isoformat(), a, c) for t, a, c in zip(ts, adj, close) if a and c]
            if out:
                return out
        except Exception as e:  # noqa: BLE001
            print("prices failed", sym, host, e)
    return []


def ret_on(h, day, back=LOOKBACK_DAYS):
    """Total return over the six months up to `day` (closes on or before each date)."""
    idx = {d: a for d, a, _ in h}
    days = [d for d, _, _ in h]
    end = max((d for d in days if d <= day), default=None)
    start_day = (date.fromisoformat(day) - timedelta(days=back)).isoformat()
    start = max((d for d in days if d <= start_day), default=None)
    if not end or not start or (date.fromisoformat(day) - date.fromisoformat(end)).days > 5:
        return None
    return idx[end] / idx[start] - 1


def scan_dates_until(day):
    d, out = ANCHOR, []
    while d.isoformat() <= day:
        out.append(d.isoformat())
        d += timedelta(days=14)
    return out


def next_scan(after):
    d = ANCHOR
    while d.isoformat() <= after:
        d += timedelta(days=14)
    return d.isoformat()


def rough_test(hist, members, qqq):
    """Halal CHASER on the last years of data, every other Friday, 10 bp a side.
    Uses today's halal members only, so it leaves out names that dropped out (it flatters the result)."""
    days = sorted({d for h in hist.values() for d, _, _ in h})
    if not days:
        return None
    first = (date.fromisoformat(days[0]) + timedelta(days=LOOKBACK_DAYS + 7)).isoformat()
    px = {s: {d: a for d, a, _ in h} for s, h in hist.items()}
    qx = {d: a for d, a, _ in qqq}
    # Fridays on the same two-week grid as the live rule
    f = ANCHOR
    while f.isoformat() > first:
        f -= timedelta(days=14)
    while f.isoformat() < first:
        f += timedelta(days=14)
    scans = []
    while f.isoformat() <= days[-1]:
        trade = max((d for d in days if d <= f.isoformat()), default=None)
        if trade and trade not in scans:
            scans.append(trade)
        f += timedelta(days=14)
    if len(scans) < 4:
        return None
    value, held, curve, peak, mdd = 1.0, [], [], 1.0, 0.0
    last_px = {}
    si = 0
    for d in (d for d in days if d >= scans[0]):
        now_px = {s: px[s].get(d, last_px.get(s)) for s in held}
        if held and all(last_px.get(s) and now_px[s] for s in held):
            value *= sum(now_px[s] / last_px[s] for s in held) / len(held)
        if si < len(scans) and d == scans[si]:
            ranked = sorted(((ret_on(hist[s], d), s) for s in members if s in hist), key=lambda x: -(x[0] if x[0] is not None else -9))
            top = [s for r, s in ranked if r is not None][:2]
            changed = len(set(top) - set(held)) if held else 1
            value *= 1 - COST * changed  # each swap sells one half and buys another: 2 x 10 bp on half the money
            held = top
            si += 1
        last_px = {s: px[s].get(d, last_px.get(s)) for s in held}
        peak = max(peak, value)
        mdd = min(mdd, value / peak - 1)
        curve.append((d, value))
    yrs = (date.fromisoformat(curve[-1][0]) - date.fromisoformat(curve[0][0])).days / 365.25
    qs = [qx[d] for d, _ in curve if d in qx]
    qpeak, qmdd = 0, 0.0
    for v in qs:
        qpeak = max(qpeak, v)
        qmdd = min(qmdd, v / qpeak - 1)
    step = max(1, len(curve) // 120)
    qbase = qx.get(curve[0][0])
    pts = [{"d": d, "v": round(v, 4), "q": round(qx[d] / qbase, 4) if qbase and d in qx else None} for d, v in curve[::step]]
    return {"from": curve[0][0], "to": curve[-1][0], "years": round(yrs, 1),
            "cagr": value ** (1 / yrs) - 1 if yrs > 0 else None, "total": value - 1, "max_dd": mdd,
            "qqq_cagr": (qs[-1] / qs[0]) ** (1 / yrs) - 1 if qs and yrs > 0 else None, "qqq_max_dd": qmdd,
            "curve": pts}


ABOUT = json.loads((Path(__file__).with_name("about.json")).read_text())


def main():
    out_dir, state_path, picks_path = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    out_dir.mkdir(parents=True, exist_ok=True)
    state = json.loads(state_path.read_text()) if state_path.exists() else {"holdings": [], "scans": []}

    members, list_src = nasdaq100()
    htick, hnames, etfs = halal_sets()
    halal, not_halal = {}, {}
    for s, n in members.items():
        (halal if (s in htick or norm(n) in hnames) else not_halal)[s] = n
    for a, b in SAME_COMPANY.items():
        if a in halal and b in halal:
            halal.pop(a)
    print(f"{len(members)} members, {len(halal)} halal, from {list_src} and {etfs}")

    hist = {}
    t0 = time.time()
    for s in sorted(members):
        h = history(s.replace(".", "-"), "5y")
        if h:
            hist[s] = h
        time.sleep(0.3)
    qqq = history("QQQ", "5y")
    print("prices", len(hist), round(time.time() - t0), "s")
    if len(hist) < 0.9 * len(members):
        raise RuntimeError(f"prices for only {len(hist)} of {len(members)} stocks")
    today = max(h[-1][0] for h in hist.values())

    def ranking(day, pool):
        rows = [(ret_on(hist[s], day), s) for s in pool if s in hist]
        rows = [(r, s) for r, s in rows if r is not None]
        return [s for r, s in sorted(rows, key=lambda x: -x[0])], {s: r for r, s in rows}

    live_rank, live_ret = ranking(today, halal)
    all_rank, all_ret = ranking(today, members)

    # Scan if none has been made yet (the start) or a scheduled Friday has passed since the last one.
    due = [d for d in scan_dates_until(today) if d > state.get("last_scan", "")]
    held = [h["sym"] for h in state.get("holdings", [])]
    if not held or due:
        top = live_rank[:2]
        sell = [s for s in held if s not in top]
        buy = [s for s in top if s not in held]
        since = {h["sym"]: h["since"] for h in state.get("holdings", [])}
        state["holdings"] = [{"sym": s, "since": since.get(s, today)} for s in top]
        state["last_scan"] = today
        state.setdefault("scans", []).insert(0, {"date": today, "kind": "start" if not held else "scan",
                                                  "buy": buy, "sell": sell, "hold": [s for s in top if s in held]})
        state["scans"] = state["scans"][:60]
        print("SCAN", today, "buy", buy, "sell", sell)
    last = state["scans"][0]
    hold = [h["sym"] for h in state["holdings"]]

    def info(s):
        h = hist.get(s, [])
        price = h[-1][2] if h else None
        since = next((x["since"] for x in state["holdings"] if x["sym"] == s), None)
        before = [a for d, a, _ in h if since and d <= since]
        after = [a for d, a, _ in h if since and d >= since]
        start = before[-1] if before else (after[0] if after else None)
        return {"sym": s, "name": members.get(s, s), "about": ABOUT.get(s, ""), "ret6m": live_ret.get(s, all_ret.get(s)),
                "rank": live_rank.index(s) + 1 if s in live_rank else None, "price": price,
                "since": since, "since_ret": (h[-1][1] / start - 1) if start and h else None,
                "spark": [round(a, 2) for _, a, _ in h[-130::3]]}

    nxt = next_scan(state["last_scan"])
    report = {
        "updated": datetime.now(timezone.utc).isoformat(timespec="minutes"),
        "price_date": today,
        "last_scan": state["last_scan"], "next_scan": nxt,
        "action": {"date": last["date"], "kind": last["kind"], "buy": [info(s) for s in last["buy"]],
                   "sell": [{"sym": s, "name": members.get(s, s), "about": ABOUT.get(s, ""), "ret6m": live_ret.get(s, all_ret.get(s))} for s in last["sell"]],
                   "hold": last["hold"]},
        "holdings": [info(s) for s in hold],
        "live": [info(s) for s in live_rank[:12]],
        "watch_out": [s for s in hold if s not in live_rank[:2]],
        "not_halal_leaders": [{"sym": s, "name": members[s], "about": ABOUT.get(s, ""), "ret6m": all_ret[s]} for s in all_rank[:12] if s in not_halal][:6],
        "counts": {"members": len(members), "halal": len(halal), "priced": len(hist)},
        "sources": {"members": list_src, "halal": etfs},
        "excluded": sorted(not_halal),
        "scans": state["scans"][:26],
    }
    # Comparison only (Rabah, 2026-12-29): the pair the same rule would hold today without the halal filter.
    plain = [s for s in all_rank if s not in SAME_COMPANY][:2]
    report["plain"] = [{"sym": s, "name": members.get(s, s), "about": ABOUT.get(s, ""), "ret6m": all_ret.get(s),
                        "halal": s in halal, "rank": all_rank.index(s) + 1} for s in plain]
    try:
        report["test_plain"] = rough_test({s: hist[s] for s in members if s in hist}, [s for s in members if s not in SAME_COMPANY], qqq)
    except Exception as e:  # noqa: BLE001
        print("plain test failed", e)
        report["test_plain"] = None
    try:
        report["test"] = rough_test({s: hist[s] for s in halal if s in hist}, list(halal), qqq)
    except Exception as e:  # noqa: BLE001
        print("rough test failed", e)
        report["test"] = None
    (out_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False))
    state_path.write_text(json.dumps(state, indent=1))
    name = lambda x: members.get(x, x)
    picks = {"updated": report["updated"], "price_date": today, "last_scan": state["last_scan"], "next_scan": nxt,
             "hold": [{"sym": s, "name": name(s), "about": ABOUT.get(s, "")} for s in hold],
             "buy": last["buy"], "sell": last["sell"],
             "action": "buy_sell" if last["sell"] else ("buy" if last["buy"] else "none"),
             "moves": [{"what": "sell", "sym": s, "name": name(s)} for s in last["sell"]]
                      + [{"what": "buy", "sym": s, "name": name(s)} for s in last["buy"]]
                      + [{"what": "keep", "sym": s, "name": name(s)} for s in last["hold"]],
             "scans": [{"date": x["date"], "buy": x["buy"], "sell": x["sell"], "hold": x["hold"]} for x in state["scans"][:8]]}
    picks_path.write_text(json.dumps(picks, indent=1))
    print(json.dumps(picks))


if __name__ == "__main__":
    main()
