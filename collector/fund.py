"""Company fundamentals for the private strategy view (valuation range, quality checks, revenue surprise).

Public data only, written to data/fund.json and served as a separate file (dist/fund.json) that only the
strategy view loads, so the main page stays as light as before.

Taiwan (government open data via data.gov.tw, OGDL-Taiwan-1.0; general industry only, financial firms need other models):
  91998 上市公司綜合損益表(一般業)   94831 上市公司資產負債表(一般業)
  94853 上櫃公司綜合損益表(一般業)   91967 上櫃公司資產負債表(一般業)
  These hold the latest reported quarter (year-to-date figures), so each quarter is kept in history/fund/tw/ and
  the series grows over time.
US (SEC EDGAR XBRL frames, one call per concept and period for all filers): annual income and cash-flow items for
  five calendar years, balance sheet now and a year ago, quarterly net income for the earnings surprise.
SEC_UA (contact) comes from the environment and is never printed.
"""
import csv, importlib.util, io, json, re, sys, time, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

R = Path(__file__).resolve().parent.parent
OUT = R / "data" / "fund.json"
HIST = R / "history" / "fund" / "tw"
TW = timezone(timedelta(hours=8))
UA_TW = "stock-map/0.1 (personal, non-commercial)"

_sp = importlib.util.spec_from_file_location("edgar", R / "collector/edgar.py")
E = importlib.util.module_from_spec(_sp)
_sp.loader.exec_module(E)


# ---------------- Taiwan ----------------
def gov_rows(ds):
    req = lambda u: urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": UA_TW}), timeout=120).read()
    meta = json.loads(req(f"https://data.gov.tw/api/v2/rest/dataset/{ds}")).get("result", {})
    for d in meta.get("distribution", []):
        url = d.get("resourceDownloadUrl") or ""
        if (d.get("resourceFormat") or "").upper() != "CSV" or not url.startswith("http"):
            continue
        raw = req(url.replace("http://", "https://", 1))
        for enc in ("utf-8-sig", "big5", "cp950"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        rows = list(csv.DictReader(io.StringIO(text)))
        print("dataset", ds, meta.get("title"), "rows", len(rows), "keys", list(rows[0].keys())[:40] if rows else [], file=sys.stderr)
        return rows
    return []


def num(x):
    try:
        return float(str(x).replace(",", "").strip())
    except Exception:
        return None


def pick(r, *names):
    """First column whose name matches one of names exactly, then by substring."""
    for n in names:
        if r.get(n) not in (None, ""):
            return num(r[n])
    for n in names:
        for k, v in r.items():
            if n in k and v not in (None, ""):
                return num(v)
    return None


def taiwan():
    snap = {}  # (year, q) -> code -> fields
    for ds_is, ds_bs in (("91998", "94831"), ("94853", "91967")):
        try:
            inc, bal = gov_rows(ds_is), gov_rows(ds_bs)
        except Exception as e:
            print("FAIL tw fund", ds_is, ds_bs, str(e)[:120], file=sys.stderr)
            continue
        bs = {str(r.get("公司代號", "")).strip(): r for r in bal}
        for r in inc:
            c = str(r.get("公司代號", "")).strip()
            y, q = num(r.get("年度")), num(r.get("季別"))
            if not re.fullmatch(r"\d{4}", c) or not y or not q:
                continue
            b = bs.get(c, {})
            f = {
                "rev": pick(r, "營業收入"),
                "gp": pick(r, "營業毛利（毛損）淨額", "營業毛利（毛損）", "營業毛利"),
                "op": pick(r, "營業利益（損失）", "營業利益"),
                "ni": pick(r, "淨利（淨損）歸屬於母公司業主", "本期淨利（淨損）", "本期淨利"),
                "eps": pick(r, "基本每股盈餘（元）", "基本每股盈餘"),
                "ca": pick(b, "流動資產"), "ta": pick(b, "資產總額", "資產總計"),
                "cl": pick(b, "流動負債"), "ncl": pick(b, "非流動負債"), "tl": pick(b, "負債總額", "負債總計"),
                "eq": pick(b, "歸屬於母公司業主之權益合計", "權益總額", "權益總計"),
                "cap": pick(b, "股本"),
            }
            snap.setdefault((int(y) + 1911 if y < 1000 else int(y), int(q)), {})[c] = f
    HIST.mkdir(parents=True, exist_ok=True)
    for (y, q), rows in snap.items():
        (HIST / f"{y}Q{q}.json").write_text(json.dumps(rows, ensure_ascii=False, separators=(",", ":")))
        print("tw fund", f"{y}Q{q}", len(rows), {c: rows.get(c) for c in ("2330", "2327")}, file=sys.stderr)
    out = {}
    files = sorted(HIST.glob("*Q*.json"))[-12:]
    keys = ["rev", "gp", "op", "ni", "eps", "ca", "ta", "cl", "ncl", "tl", "eq", "cap"]
    for f in files:
        per = f.stem
        for c, v in json.loads(f.read_text()).items():
            # figures in thousands of NT$ as published; income items are year-to-date for the quarter
            out.setdefault(c, []).append([per] + [v.get(k) for k in keys])
    return {"cols": ["per"] + keys, "unit": "千元（損益為當年累計）", "rows": out, "px": tw_prices(), "px_unit": "收盤價, 年化波動"}


def tw_prices():
    # latest close and annualised volatility of daily log returns (last 60 sessions) from the daily snapshots
    # kept on the history branch by market.py; volatility only once 20 sessions have accumulated
    import math
    days = sorted((R / "history" / "tw").glob("*.json"))[-1300:]  # about five years of trading days
    series, bands = {}, {}
    for n, f in enumerate(days):
        try:
            d = json.loads(f.read_text())
        except Exception:
            continue
        for mkt in ("twse", "tpex") if n >= len(days) - 61 else ():
            for c, v in (d.get(mkt) or {}).items():
                if v and v[0]:
                    series.setdefault(c, []).append(float(v[0]))
        for c, v in (d.get("val") or {}).items():
            bands.setdefault(c, []).append(v)
    out = {}
    pct = lambda xs, q: sorted(xs)[min(len(xs) - 1, int(q * len(xs)))]
    for c, a in series.items():
        vol = None
        if len(a) >= 21:
            r = [math.log(a[i] / a[i - 1]) for i in range(1, len(a)) if a[i - 1] > 0 and a[i] > 0]
            m = sum(r) / len(r)
            vol = round(math.sqrt(sum((x - m) ** 2 for x in r) / len(r)) * math.sqrt(252), 3)
        out[c] = [a[-1], vol]
        b = bands.get(c) or []
        pe = [x[0] for x in b if x and x[0]]
        pb = [x[1] for x in b if x and len(x) > 1 and x[1]]
        if len(pe) >= 60:  # own P/E and P/B band (20th, 50th, 80th percentile) once three months of days are saved
            out[c] += [[pct(pe, .2), pct(pe, .5), pct(pe, .8)], [pct(pb, .2), pct(pb, .5), pct(pb, .8)] if len(pb) >= 60 else None]
    print("tw px", len(out), "days", len(days), {c: out.get(c) for c in ("2330", "2327")}, file=sys.stderr)
    return out


# ---------------- US ----------------
def frame(concept, period, tax="us-gaap", unit="USD"):
    try:
        return E.getj(f"https://data.sec.gov/api/xbrl/frames/{tax}/{concept}/{unit}/{period}.json").get("data", [])
    except Exception as e:
        print("frame", concept, period, "failed:", str(e)[:60], file=sys.stderr)
        return []


ANNUAL = {  # first concept found wins
    "rev": ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet"),
    "gp": ("GrossProfit",),
    "op": ("OperatingIncomeLoss",),
    "ni": ("NetIncomeLoss",),
    "ocf": ("NetCashProvidedByUsedInOperatingActivities",),
    "capex": ("PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"),
    "da": ("DepreciationDepletionAndAmortization", "DepreciationAndAmortization", "DepreciationAmortizationAndAccretionNet"),
}
INSTANT = {
    "eq": ("StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"),
    "ta": ("Assets",), "ca": ("AssetsCurrent",), "cl": ("LiabilitiesCurrent",), "tl": ("Liabilities",),
    "ltd": ("LongTermDebtNoncurrent", "LongTermDebt"), "cash": ("CashAndCashEquivalentsAtCarryingValue",),
    "rpo": ("RevenueRemainingPerformanceObligation",),  # signed orders not yet delivered (ASC 606), for the growth evidence
}


def us(keep):
    cik2t = keep
    last = E.quarters_back(1)[-1]
    years = [last[0] - 4 + i for i in range(5)] if last[1] == 4 else [last[0] - 5 + i for i in range(5)]
    data = {}

    def put(cik, key, i, val, n):
        t = cik2t.get(cik)
        if t:
            data.setdefault(t, {}).setdefault(key, [None] * n)
            if data[t][key][i] is None:
                data[t][key][i] = val

    for key, concepts in ANNUAL.items():
        for i, y in enumerate(years):
            for c in concepts:
                for d in frame(c, f"CY{y}"):
                    put(d["cik"], key, i, d["val"], len(years))
    ly, lq = last
    inst = [(ly - 1, lq), (ly, lq)]
    for key, concepts in INSTANT.items():
        for i, (y, q) in enumerate(inst):
            for c in concepts:
                for d in frame(c, f"CY{y}Q{q}I"):
                    put(d["cik"], key, i, d["val"], 2)
    for i, (y, q) in enumerate(inst):
        for d in frame("EntityCommonStockSharesOutstanding", f"CY{y}Q{q}I", "dei", "shares"):
            put(d["cik"], "sh", i, d["val"], 2)
        for d in frame("CommonStockSharesOutstanding", f"CY{y}Q{q}I", "us-gaap", "shares"):
            put(d["cik"], "sh", i, d["val"], 2)
    qs = E.quarters_back(9)
    for i, (y, q) in enumerate(qs):
        for d in frame("NetIncomeLoss", f"CY{y}Q{q}"):
            put(d["cik"], "niq", i, d["val"], len(qs))
        for c in ANNUAL["rev"]:
            for d in frame(c, f"CY{y}Q{q}"):
                put(d["cik"], "revq", i, d["val"], len(qs))
    m = lambda x: None if x is None else round(x / 1e6, 1)  # US$ millions; shares in millions
    for t, v in data.items():
        for k in v:
            v[k] = [m(x) for x in v[k]]
    print("us fund", len(data), "years", years, "instants", inst, {t: data.get(t) for t in ("NVDA", "MRVL")}, "rpo", sum(1 for v in data.values() if any(v.get("rpo") or [])), file=sys.stderr)
    return {"years": years, "inst": [f"{y}Q{q}" for y, q in inst], "quarters": [f"{y}Q{q}" for y, q in qs],
            "unit": "百萬美元／百萬股", "rows": data}


def main():
    out = {"generated": datetime.now(TW).strftime("%Y-%m-%d %H:%M"), "tw": None, "us": None}
    try:
        out["tw"] = taiwan()
    except Exception as e:
        print("FAIL taiwan", str(e)[:150], file=sys.stderr)
    if "@" in E.UA:
        try:
            tick = E.getj("https://www.sec.gov/files/company_tickers.json")
            rows = [tick[k] for k in sorted(tick, key=int)]
            cik2t = {}
            for r in rows[:3000]:  # the SEC list runs roughly largest first
                cik2t.setdefault(r["cik_str"], r["ticker"].upper())
            g = json.loads((R / "data/graph.json").read_text())
            want = {c["code"] for c in g["companies"] if c.get("market") == "us" and c.get("code")}
            for r in rows:
                if r["ticker"].upper() in want:
                    cik2t.setdefault(r["cik_str"], r["ticker"].upper())
            out["us"] = us(cik2t)
        except Exception as e:
            print("FAIL us", str(e)[:150], file=sys.stderr)
    else:
        print("SEC_UA not set; skipping US fundamentals", file=sys.stderr)
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")))
    print("fund.json", OUT.stat().st_size, "bytes", "tw", len((out["tw"] or {}).get("rows", {})), "us", len((out["us"] or {}).get("rows", {})), file=sys.stderr)


if __name__ == "__main__":
    main()
