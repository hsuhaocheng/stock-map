#!/usr/bin/env python3
"""Build data/index.json: every listed stock for the search box, with a size figure for ranking.

Taiwan: TWSE OpenAPI (上市公司基本資料 + 每日收盤) and TPEx OpenAPI (上櫃), market cap = shares x close, kept in USD so both markets rank together.
US: SEC company_tickers.json when SEC_UA is set; the file is listed roughly largest company first, so size is
an estimate from that rank (about 4.5 trillion / rank^0.85 USD), good enough for ordering, never shown (SEC asks for a contact
email in the User-Agent); otherwise Nasdaq Trader symbol directory files (no size; ranked after).
Each source may fail on its own; the rest still build. Row: [code, name, market, size, english/alias].
"""
import csv, io, json, os, re, sys, time, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UA = "mom-stock-app/0.1 (personal, non-commercial)"
USD_TWD = 32.0  # ranking only
PREV = "https://hsuhaocheng.github.io/stock-map/index.json"  # this site's own published list


def get(url, ua=UA):
    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": "application/json,text/plain,*/*"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def key(row, *subs):
    """First column whose name contains one of subs, trying subs in order (so preferred names win)."""
    for s in subs:
        for k in row:
            if s in k:
                return k
    return None


def num(v):
    try:
        return float(str(v).replace(",", "").strip())
    except ValueError:
        return 0.0


def tw_market(info_url, close_url, label, report):
    for wait in (0, 15, 45):  # the exchanges' servers time out now and then; try again before giving up
        time.sleep(wait)
        try:
            info = json.loads(get(info_url))
            close = json.loads(get(close_url))
            break
        except Exception as e:
            err = e
    else:
        report.append({"source": label, "ok": False, "error": str(err)[:200]})
        return []
    i0, c0 = info[0], close[0]
    print(label, "info keys:", list(i0)[:40], file=sys.stderr)
    print(label, "close keys:", list(c0)[:20], file=sys.stderr)
    kc, kn = key(i0, "公司代號", "SecuritiesCompanyCode", "Code"), key(i0, "公司簡稱", "CompanyAbbreviation", "公司名稱", "Name")
    ke = key(i0, "英文簡稱", "Symbol")
    ks, kcap = key(i0, "普通股數", "IssueShares"), key(i0, "實收資本額", "Paidin.Capital")
    cc = key(c0, "SecuritiesCompanyCode", "Code", "代號")
    cp = key(c0, "ClosingPrice", "收盤", "Close")
    price = {str(r[cc]).strip(): num(r[cp]) for r in close if cc and cp}
    out = []
    for r in info:
        code = str(r.get(kc, "")).strip()
        if not code:
            continue
        shares = num(r.get(ks)) if ks else 0.0
        if not shares and kcap:
            shares = num(r.get(kcap)) / 10  # par value NT$10
        size = shares * price.get(code, 0.0)
        out.append([code, str(r.get(kn, "")).strip(), "tw", round(size / USD_TWD), str(r.get(ke, "")).strip() if ke else ""])
    report.append({"source": label, "ok": True, "count": len(out), "priced": sum(1 for x in out if x[3])})
    return out


def us_sec(report):
    ua = os.environ.get("SEC_UA", "").strip()
    if "@" not in ua:
        report.append({"source": "sec_tickers", "ok": False, "error": "SEC_UA not set (needs contact email)"})
        return []
    try:
        d = json.loads(get("https://www.sec.gov/files/company_tickers.json", ua))
    except Exception as e:
        report.append({"source": "sec_tickers", "ok": False, "error": str(e)[:200]})
        return []
    out, n = [], len(d)
    for i in sorted(d, key=int):
        v = d[i]
        out.append([v["ticker"].upper(), v["title"].title(), "us", round(4.5e12 / (int(i) + 1) ** 0.85), ""])
    report.append({"source": "sec_tickers", "ok": True, "count": len(out)})
    return out


def us_nasdaq(report):
    out = []
    for url, sym, name, etf in [("https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt", "Symbol", "Security Name", "ETF"),
                                ("https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt", "ACT Symbol", "Security Name", "ETF")]:
        try:
            txt = get(url).decode("utf-8", "replace")
        except Exception as e:
            report.append({"source": url.rsplit("/", 1)[-1], "ok": False, "error": str(e)[:200]})
            continue
        rd = csv.DictReader(io.StringIO(txt), delimiter="|")
        c = 0
        for r in rd:
            s = (r.get(sym) or "").strip()
            if not s or s.startswith("File Creation") or r.get("Test Issue") == "Y" or r.get(etf) == "Y":
                continue
            nm = re.split(r" - | Common Stock| Ordinary Shares| Class [A-Z] ", r.get(name, ""))[0].strip()
            out.append([s, nm, "us", 0, ""]); c += 1
        report.append({"source": url.rsplit("/", 1)[-1], "ok": True, "count": c})
    return out


def build():
    report = []
    tw = tw_market("https://openapi.twse.com.tw/v1/opendata/t187ap03_L",
                   "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL", "twse", report)
    tpex = tw_market("https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O",
                     "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes", "tpex", report)
    us = us_sec(report) or us_nasdaq(report)
    if not tw or not tpex:  # one exchange still failing: keep yesterday's Taiwan rows from the live site's own list
        try:
            prev = json.loads(get(PREV))["rows"]
            have = {r[0] for r in tw + tpex}
            keep = [r for r in prev if r[2] == "tw" and r[0] not in have]
            (tpex if tw else tw).extend(keep)
            report.append({"source": "previous_list", "ok": True, "count": len(keep)})
        except Exception as e:
            report.append({"source": "previous_list", "ok": False, "error": str(e)[:200]})
    rows, seen = [], set()
    for r in tw + tpex + us:
        if r[0] in seen:
            continue
        seen.add(r[0]); rows.append(r)
    out = {"rows": rows, "report": report, "usd_twd": USD_TWD}
    if rows:
        (ROOT / "data/index.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")))
    print(json.dumps(report, ensure_ascii=False))
    return out


if __name__ == "__main__":
    build()
