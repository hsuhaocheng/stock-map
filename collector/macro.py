#!/usr/bin/env python3
"""Build data/macro.json: daily/monthly big-picture indicators, each from a free official source that allows reuse.

  USD/TWD       中央銀行 銀行間收盤匯率 (OGDL-Taiwan-1.0, full daily history in one request)
  US 10y yield  U.S. Treasury daily par yield curve CSV (public domain)
  Gold, silver  World Bank Commodity Price Data "Pink Sheet", monthly (CC BY 4.0)
  US leading    OECD Composite Leading Indicator, USA, amplitude adjusted (OECD terms: reuse with credit)
  外資持股比率    TWSE OpenAPI MI_QFIIS_cat (OGDL), saved daily so a trend builds up
  外銷訂單        經濟部統計處 via data.gov.tw (OGDL), when a current resource is listed
  上市股票月均價    TWSE OpenAPI FMSRFK_ALL 上市個股月成交資訊 (OGDL), months kept in history/macro/stock_m.json
Daily values the sources give only for "today" are kept in history/macro/daily.json (history branch).
"""
import csv, io, json, re, sys, time, urllib.request, zipfile
from datetime import datetime, timezone, timedelta, date
from pathlib import Path

R = Path(__file__).resolve().parent.parent
OUT = R / "data" / "macro.json"
DAILY = R / "history" / "macro" / "daily.json"
MARKET = R / "data" / "market.json"
UA = "stock-map/0.1 (personal, non-commercial)"
TW = timezone(timedelta(hours=8))


def get(url, timeout=120, tries=3, accept="*/*"):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:
            print("FAIL" if i == tries - 1 else "retry", url[:120], str(e)[:120], file=sys.stderr)
            time.sleep(4 * (i + 1))
    return None


def num(x):
    try:
        return float(str(x).replace(",", "").strip())
    except Exception:
        return None


def series_stats(pts):
    """pts: [[date, value], ...] sorted. Position of the latest value inside the past-year range (0-100) + a thin line."""
    if not pts:
        return None
    last_d, last_v = pts[-1]
    yr = [v for d, v in pts if d >= shift_year(last_d)] or [last_v]
    lo, hi = min(yr), max(yr)
    pos = round(100 * (last_v - lo) / (hi - lo)) if hi > lo else 50
    step = max(1, len(yr) // 60)
    line = [round(v, 4) for v in yr[::step]]
    if line[-1] != round(last_v, 4):
        line.append(round(last_v, 4))
    prev = next((v for d, v in reversed(pts) if d <= shift_month(last_d)), None)
    return {"date": last_d, "value": last_v, "lo": lo, "hi": hi, "pos": pos, "line": line,
            "chg1m": None if prev in (None, 0) else round(100 * (last_v / prev - 1), 2)}


def shift_year(d):
    return f"{int(d[:4]) - 1}{d[4:]}"


def shift_month(d):
    y, m = int(d[:4]), int(d[5:7]) if "-" in d else int(d[4:6])
    y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    return f"{y:04d}-{m:02d}{d[7:]}" if "-" in d else f"{y:04d}{m:02d}{d[6:]}"


def usdtwd():
    raw = get("https://cpx.cbc.gov.tw/api/OpenData/FTDOpenData_Day", accept="application/json")
    if not raw:
        return None
    if not raw.lstrip().startswith(b"["):
        print("usdtwd: not JSON", raw[:120], file=sys.stderr)
        return None
    rows = json.loads(raw)
    pts = []
    for r in rows:
        d = str(r.get("日期") or r.get("Date") or "").strip()
        v = num(r.get("NTD_USD"))
        if len(d) == 8 and v:
            pts.append([f"{d[:4]}-{d[4:6]}-{d[6:]}", v])
    pts.sort()
    print("usdtwd", len(pts), pts[-1] if pts else None, file=sys.stderr)
    return pts[-800:]


def ust10():
    pts = []
    y = date.today().year
    for yr in (y - 2, y - 1, y):
        raw = get("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/"
                  f"{yr}/all?type=daily_treasury_yield_curve&field_tdr_date_value={yr}&submit=time+series+1")
        if not raw:
            continue
        for r in csv.DictReader(io.StringIO(raw.decode("utf-8-sig", "replace"))):
            d, v = r.get("Date", ""), num(r.get("10 Yr"))
            m = re.match(r"(\d\d)/(\d\d)/(\d{4})", d)
            if m and v is not None:
                pts.append([f"{m[3]}-{m[1]}-{m[2]}", v])
    pts.sort()
    print("ust10", len(pts), pts[-1] if pts else None, file=sys.stderr)
    return pts


def worldbank():
    """Gold and silver monthly averages (USD) from the World Bank Pink Sheet; the file link is read from its page."""
    page = get("https://www.worldbank.org/en/research/commodity-markets")
    if not page:
        return None, None
    m = re.search(r'https://thedocs\.worldbank\.org/[^"\']*CMO-Historical-Data-Monthly\.xlsx', page.decode("utf-8", "replace"))
    if not m:
        print("worldbank: monthly file link not found", file=sys.stderr)
        return None, None
    raw = get(m.group(0))
    if not raw:
        return None, None
    try:
        import openpyxl
    except ImportError:
        print("worldbank: openpyxl missing", file=sys.stderr)
        return None, None
    wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    ws = wb["Monthly Prices"] if "Monthly Prices" in wb.sheetnames else wb.worksheets[1]
    head, gold, silver = None, [], []
    for row in ws.iter_rows(values_only=True):
        if head is None:
            if row and any(isinstance(c, str) and c.strip().lower().startswith("gold") for c in row):
                head = [str(c or "").strip().lower() for c in row]
                gi = next(i for i, c in enumerate(head) if c.startswith("gold"))
                si = next((i for i, c in enumerate(head) if c.startswith("silver")), None)
            continue
        k = str(row[0] or "")
        mm = re.match(r"(\d{4})M(\d\d)", k)
        if not mm:
            continue
        d = f"{mm[1]}-{mm[2]}"
        if num(row[gi]) is not None:
            gold.append([d, num(row[gi])])
        if si is not None and num(row[si]) is not None:
            silver.append([d, num(row[si])])
    print("worldbank gold", gold[-1:] if gold else None, "silver", silver[-1:] if silver else None, file=sys.stderr)
    return gold[-48:], silver[-48:]


def oecd_cli():
    raw = get("https://sdmx.oecd.org/public/rest/data/OECD.SDD.STES,DSD_STES@DF_CLI/USA.M.LI...AA...H"
              f"?startPeriod={date.today().year - 3}-01&format=csvfilewithlabels")
    if not raw:
        return None
    pts = []
    for r in csv.DictReader(io.StringIO(raw.decode("utf-8-sig", "replace"))):
        d, v = r.get("TIME_PERIOD", ""), num(r.get("OBS_VALUE"))
        if re.match(r"\d{4}-\d\d", d) and v is not None:
            pts.append([d[:7], round(v, 2)])
    pts.sort()
    print("oecd cli usa", len(pts), pts[-1] if pts else None, file=sys.stderr)
    return pts[-36:]


def oecd_share_us():
    """OECD monthly share price index for the United States (broad market), OECD Financial market dataset."""
    raw = get("https://sdmx.oecd.org/public/rest/data/OECD.SDD.STES,DSD_STES@DF_FINMARK/USA.M.SHARE......"
              f"?startPeriod={date.today().year - 3}-01&format=csvfilewithlabels")
    if not raw:
        return None
    pts = {}
    for r in csv.DictReader(io.StringIO(raw.decode("utf-8-sig", "replace"))):
        d, v = r.get("TIME_PERIOD", ""), num(r.get("OBS_VALUE"))
        if re.match(r"\d{4}-\d\d", d) and v is not None and r.get("UNIT_MEASURE", "IX") in ("IX", ""):
            pts[d[:7]] = round(v, 2)
    out = sorted(pts.items())
    print("oecd share usa", len(out), out[-3:], file=sys.stderr)
    return [list(x) for x in out[-36:]] or None


def qfii_ratio():
    raw = get("https://openapi.twse.com.tw/v1/fund/MI_QFIIS_cat")
    if not raw:
        return None
    rows = json.loads(raw)
    if rows:
        print("qfii keys", list(rows[0].keys()), json.dumps(rows[0], ensure_ascii=False)[:200], file=sys.stderr)
    held = total = 0.0
    for r in rows:  # all stock categories (ETFs left out): foreign-held shares / shares in issue
        if "ETF" in str(r.get("IndustryCat", "")).upper() or "受益" in str(r.get("IndustryCat", "")):
            continue
        a, b = num(r.get("ForeignMainlandAreaShare")), num(r.get("ShareNumber"))
        if a is not None and b:
            held += a; total += b
    best = round(100 * held / total, 2) if total else None
    print("qfii total ratio", best, file=sys.stderr)
    return best


def export_orders():
    meta = get("https://data.gov.tw/api/v2/rest/dataset/6845")
    if not meta:
        return None
    try:
        dist = json.loads(meta).get("result", {}).get("distribution", [])
    except Exception:
        return None
    for d in dist:
        print("export orders resource", d.get("resourceFormat"), d.get("resourceDescription", "")[:40], d.get("resourceDownloadUrl"), file=sys.stderr)
    for d in dist:
        url = d.get("resourceDownloadUrl")
        if not url or (d.get("resourceFormat") or "").upper() not in ("CSV", "JSON"):
            continue
        raw = get(url)
        if not raw:
            continue
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("big5", "replace")
        rows = json.loads(text) if text.lstrip().startswith("[") else list(csv.DictReader(io.StringIO(text)))
        if rows:
            print("export orders columns", list(rows[0].keys()), rows[-1], file=sys.stderr)
        pts = {}
        for r in rows:
            item = str(r.get("統計項目", ""))
            per = str(next((v for k, v in r.items() if "資料期" in k), ""))
            v = num(next((v for k, v in r.items() if k.startswith("統計值") and "美元" in k), None) or r.get("統計值"))
            if v is None or "外銷訂單" not in item and "總" not in item:
                continue
            m = re.match(r"(\d{3})(\d{2})$", per.strip()) or re.match(r"(\d{3,4})\D+(\d{1,2})", per)
            if not m:
                continue
            y = int(m[1]) + (1911 if int(m[1]) < 1000 else 0)
            pts.setdefault(item, []).append([f"{y}-{int(m[2]):02d}", v])
        if pts:
            k = "外銷訂單金額" if "外銷訂單金額" in pts else max(pts, key=lambda x: len(pts[x]))
            s = sorted(pts[k])
            byd = dict(s)
            yoy = [[d, round(100 * (v / byd[f"{int(d[:4]) - 1}{d[4:]}"] - 1), 1)] for d, v in s if byd.get(f"{int(d[:4]) - 1}{d[4:]}")]
            print("export orders series", k, len(s), s[-1], file=sys.stderr)
            return {"item": k, "unit": "百萬美元", "pts": s[-36:], "yoy": yoy[-36:]}
    return None


def twse_months():
    """Monthly weighted average price of every listed stock (current year as TWSE gives it), merged into history."""
    raw = get("https://openapi.twse.com.tw/v1/exchangeReport/FMSRFK_ALL", accept="application/json")
    rows = json.loads(raw) if raw else []
    if rows:
        print("FMSRFK sample", {k: rows[0].get(k) for k in ("Month", "Code", "WeightedAvgPriceAB")}, len(rows), file=sys.stderr)
    store = R / "history" / "macro" / "stock_m.json"
    hist = json.loads(store.read_text()) if store.exists() else {}
    for r in rows:
        d = re.sub(r"\D", "", str(r.get("Month", "")))
        code, px = str(r.get("Code", "")).strip(), num(r.get("WeightedAvgPriceAB"))
        if not d or not re.fullmatch(r"\d{4}", code) or not px:
            continue
        if len(d) == 6 and d.startswith("20"):
            y, m = int(d[:4]), int(d[4:])
        elif len(d) in (4, 5):
            y, m = int(d[:3]) + 1911, int(d[3:])
        else:
            continue
        if 1 <= m <= 12:
            hist.setdefault(f"{y}-{m:02d}", {})[code] = px
    if hist:
        store.parent.mkdir(parents=True, exist_ok=True)
        store.write_text(json.dumps(hist, separators=(",", ":")))
    return hist


def flow(stock_m, gold, t10m, tw=None, us=None):
    """Stocks, bonds, gold over the past 12 months, each as its position in that year's range (0 low, 100 high).
    Stocks: equal-weight index of listed stocks' monthly average prices. Bonds: US 10y yield turned upside down (lower yield = higher price)."""
    months = sorted({d for d, _ in tw or []} | {d for d, _ in gold or []} | {d for d, _ in t10m or []} | (set() if tw else set(stock_m or {})))
    months = [m for m in months if m < datetime.now(TW).strftime("%Y-%m")][-12:]  # the running month is still partial
    if len(months) < 3:
        return None
    def pos_series(m2v, invert=False):
        vals = [m2v.get(m) for m in months]
        have = [v for v in vals if v is not None]
        if len(have) < 3:
            return [None] * len(months)
        lo, hi = min(have), max(have)
        out = [None if v is None else (round(100 * (v - lo) / (hi - lo)) if hi > lo else 50) for v in vals]
        return [None if v is None else 100 - v for v in out] if invert else out
    st = [None] * len(months)
    if tw:  # official monthly TAIEX average (NDC business-cycle components)
        st = pos_series(dict(tw))
    elif stock_m:  # equal-weight index of the stocks traded in every month shown, then its position in the year
        have = [m for m in months if stock_m.get(m)]
        common = set.intersection(*[set(stock_m[m]) for m in have]) if len(have) >= 3 else set()
        if len(common) >= 100:
            import math
            idx = {m: math.exp(sum(math.log(stock_m[m][c] / stock_m[have[0]][c]) for c in common) / len(common)) for m in have}
            st = pos_series(idx)
    return {"months": months, "stock": st, "us": pos_series(dict(us or [])), "bond": pos_series(dict(t10m or []), invert=True), "gold": pos_series(dict(gold or []))}


def main():
    LAST = DAILY.parent / "last.json"  # previous output, kept in the history branch so a failed source keeps its last value
    prev = json.loads(LAST.read_text()) if LAST.exists() else {}
    mk = json.loads(MARKET.read_text()) if MARKET.exists() else {}
    daily = json.loads(DAILY.read_text()) if DAILY.exists() else {}
    today = datetime.now(TW).strftime("%Y-%m-%d")

    def safe(f, default=None):
        try:
            return f()
        except Exception as e:
            print("FAIL", f.__name__, repr(e)[:160], file=sys.stderr)
            return default
    fx = safe(usdtwd)
    t10 = safe(ust10)
    gold, silver = safe(worldbank, (None, None))
    cli = safe(oecd_cli)
    shus = safe(oecd_share_us) or prev.get("share_us")
    twx = (mk.get("ndc") or {}).get("taiex") or None
    qf = safe(qfii_ratio)
    eo = safe(export_orders)
    sm = safe(twse_months, {})

    # what only exists as "today" is saved so lines build up: market temperature, foreign holding ratio, tech heat
    stocks = mk.get("stocks", {})
    tech = [v["h"] for c, v in stocks.items() if c[:2] in ("23", "24", "30", "31", "32", "33", "34", "35", "36", "37", "49", "52", "53", "54", "61", "62", "64", "66", "80", "81", "82", "83")]
    rec = daily.get(mk.get("date") or today, {})
    if mk.get("temp"):
        rec["temp"] = mk["temp"]["score"]
    if qf is not None:
        rec["qfii"] = qf
    if tech:
        tech.sort(); rec["tech"] = tech[len(tech) // 2]
    if mk.get("taiex"):
        rec["taiex"] = mk["taiex"]
    if rec:
        daily[mk.get("date") or today.replace("-", "")] = rec
        DAILY.parent.mkdir(parents=True, exist_ok=True)
        DAILY.write_text(json.dumps(daily, ensure_ascii=False, separators=(",", ":")))
    # all listed companies' revenue growth vs a year ago, weighted by size, kept per month
    revs = [(v["rev"], v["yoy"]) for v in mk.get("rev", {}).values() if v.get("rev") and v.get("yoy") not in (None,) and v["yoy"] > -99]
    ym = next(iter(mk.get("rev", {}).values()), {}).get("ym")
    MON = DAILY.parent / "monthly.json"
    mon = json.loads(MON.read_text()) if MON.exists() else {}
    if revs and ym:
        cur = sum(a for a, _ in revs); base = sum(a / (1 + y / 100) for a, y in revs)
        mon[f"{ym[:4]}-{ym[4:6]}"] = {"revyoy": round(100 * (cur / base - 1), 1)}
        MON.write_text(json.dumps(mon, ensure_ascii=False, separators=(",", ":")))
    dl = sorted(daily.items())
    dser = lambda key: [[f"{d[:4]}-{d[4:6]}-{d[6:]}", v[key]] for d, v in dl if key in v]

    ind = {}
    for key, pts, unit, label in (("usdtwd", fx, "", "美元兌台幣"), ("ust10", t10, "%", "美國十年期公債殖利率"),
                                  ("gold", gold, "美元/盎司", "黃金"), ("silver", silver, "美元/盎司", "白銀")):
        st = series_stats(pts) if pts else None
        if st:
            st.update({"label": label, "unit": unit})
            ind[key] = st
        elif prev.get("ind", {}).get(key):
            ind[key] = prev["ind"][key]

    out = {
        "generated": datetime.now(TW).isoformat(timespec="seconds"),
        "ind": ind,
        "cli_us": cli or prev.get("cli_us"),
        "export_orders": eo or prev.get("export_orders"),
        "rev_yoy": [[k, v["revyoy"]] for k, v in sorted(mon.items())][-36:],
        "daily": {"temp": dser("temp")[-260:], "qfii": dser("qfii")[-260:], "tech": dser("tech")[-260:]},
        "fx_line": (fx or [])[-260:] or prev.get("fx_line"),
        "ust10_line": (t10 or [])[-260:] or prev.get("ust10_line"),
        "gold_m": gold or prev.get("gold_m"),
        "ust10_m": monthly(t10) or prev.get("ust10_m"),
        "share_us": shus,
        "flow": safe(lambda: flow(sm, gold or prev.get("gold_m"), monthly(t10) or prev.get("ust10_m"), twx, shus)) or prev.get("flow"),
        "sources": {
            "usdtwd": "中央銀行 新臺幣對美元銀行間收盤匯率（政府資料開放授權條款第 1 版）",
            "ust10": "U.S. Department of the Treasury, Daily Treasury Par Yield Curve Rates",
            "gold": "World Bank Commodity Price Data (The Pink Sheet), CC BY 4.0，月平均",
            "cli_us": "OECD Composite Leading Indicator (USA)",
            "qfii": "證交所開放資料 外資及陸資投資類股持股比率",
            "export_orders": "經濟部統計處 外銷訂單（政府資料開放平臺）",
            "stock_m": "證交所開放資料 上市個股月成交資訊",
            "taiex_m": "國家發展委員會 景氣對策信號構成項目：股價指數（月平均）",
            "share_us": "OECD Financial market: Share prices (United States, monthly), CC BY 4.0",
        },
    }
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")))
    LAST.parent.mkdir(parents=True, exist_ok=True)
    LAST.write_text(OUT.read_text())
    print("MACROJSON " + json.dumps(out, ensure_ascii=False, separators=(",", ":")))  # public data only; lets the page be tested offline
    print("macro.json", {k: (v["value"], v["pos"]) for k, v in ind.items()}, "cli", (cli or [None])[-1], file=sys.stderr)


def monthly(pts):
    if not pts:
        return None
    m = {}
    for d, v in pts:
        m.setdefault(d[:7], []).append(v)
    return [[k, round(sum(v) / len(v), 3)] for k, v in sorted(m.items())][-36:]


if __name__ == "__main__":
    main()
