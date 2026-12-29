# Chaser

A halal version of the CHASER rule: hold the **two strongest halal Nasdaq-100 stocks**, checked every other Friday.

1. Every other Friday, rank the Nasdaq-100 stocks by total return over the last six months.
2. Keep only halal stocks: held by an AAOIFI-screened fund (SP Funds SPUS, SPTE or SPWO). AAOIFI is the same standard Zoya uses.
3. Hold the two strongest, equal money in each.
4. At the next scan, sell a stock that left the top two and buy the one that replaced it. No stops, no cash, no market filter.

Site: https://ra127.github.io/chaser/ (locked with the same passphrase as the [2027 investments dashboard](https://github.com/ra127/2027)). It shows the two stocks to hold, what to buy, sell or keep after the last scan, a short line on what each company does, the pair the rule would hold without the halal filter (comparison only), today's halal ranking, strong stocks left out as not halal, a rough test of the halal version, and where to buy (Trading 212 Invest).

Information only, not financial advice. With only two stocks the original rule fell 66% at its worst (2008).

## How it runs

```
 Every US trading day 22:30 UTC (GitHub Actions, free)        .github/workflows/scan.yml
        │
        ▼
 scan/chaser.py ──reads──► Nasdaq.com Nasdaq-100 list (Wikipedia if that fails)
        │       ──reads──► SP Funds holdings CSVs (SPUS, SPTE, SPWO) = the halal list
        │       ──reads──► Yahoo Finance daily prices, adjusted for dividends (6-month total return)
        │
        │  first run, or a scan Friday has passed (every 14 days from Fri 8 Jan 2027)?
        │     yes → new top two, buy / sell / keep written to state/holdings.json
        │     no  → holdings stay, ranking and prices refreshed
        ▼
 out/report.json (plain, never committed) ── tools/build.py encrypts with docs/keys.json ──► docs/data.enc.json
 docs/picks.json (plain: the two tickers, buy/sell, scan dates; no money) ──► read by the iPhone widget
        │
        ▼
 bot commits docs/data.enc.json, docs/picks.json, state/holdings.json to main
        │
        ▼
 GitHub Pages serves docs/ ──► index.html asks for the passphrase, unlocks the private key in keys.json,
                               decrypts the report in the browser
```

| Part | Where | What it does |
|---|---|---|
| Schedule | `.github/workflows/scan.yml` | Runs Monday to Friday after the US close, or on demand ("Run workflow" in Actions). |
| Company lines | `scan/about.json` | One short line per Nasdaq-100 company on what it does or sells. Add a line when a new company joins the index. |
| Rule | `scan/chaser.py` | Members, halal list, prices, ranking, scan dates (`ANCHOR`, every 14 days), the rough test (10 bp a side). |
| Holdings | `state/holdings.json` | Tickers and dates only. Delete it to start again from today. |
| Lock | `docs/keys.json`, `docs/crypto.js` | Same keys as ra127/2027, so the same passphrase opens it. The weekly job needs no secret. |
| Widget data | `docs/picks.json` | The two tickers, last move and next scan, public on purpose so the phone widget can read it without the passphrase. |

Claude built this; changes go through pull requests on this repo.
