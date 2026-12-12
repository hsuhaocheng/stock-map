#!/usr/bin/env python3
"""Market environment and long-term "heat" per stock (descriptive only, not a buy/sell signal).

Sources (all government open data under OGDL-Taiwan-1.0, attribution required):
  - TWSE OpenAPI: STOCK_DAY_ALL (daily close/volume), STOCK_DAY_AVG_ALL (monthly average price),
    FMTQIK (TAIEX and market turnover), MI_MARGN (margin balances)
  - TPEx OpenAPI: tpex_mainboard_daily_close_quotes, tpex_mainboard_margin_balance, tpex_index
  - NDC 景氣指標及燈號 via data.gov.tw dataset 6099 (monthly business-cycle signal)
  - P/E, P/B, dividend yield per stock: TWSE dataset 11547 and TPEx dataset 11373, both found through the
    data.gov.tw dataset API (the open-data distributions those exchanges license under OGDL)
Each run saves one snapshot per trading day into history/tw/<yyyymmdd>.json (the history branch), so
20/60/120-day measures build up over time. Until enough days exist, the heat uses what is available today
(close vs monthly average). Writes data/market.json. Network failures leave the previous file in place.
"""
import csv, io, json, re, statistics, sys, urllib.request, zipfile, time
from datetime import datetime, timezone, timedelta
from pathlib import Path

R = Path(__file__).resolve().parent.parent
HIST = R / "history" / "tw"
OUT = R / "data" / "market.json"
UA = "stock-map/0.1 (personal, non-commercial)"
TW = timezone(timedelta(hours=8))
STOCK = re.compile(r"^\d{4}$")  # ordinary shares only (no warrants, ETFs, bonds), so ranks compare like with like


def get(url, timeout=90):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json,text/csv,*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def getj(url, tries=3):
    # Large OpenAPI files sometimes arrive cut off, so try again before giving up.
    for i in range(tries):
        try:
            return json.loads(get(url))
        except Exception as e:
            print("FAIL" if i == tries - 1 else "retry", url, str(e)[:120], file=sys.stderr)
            time.sleep(5 * (i + 1))
    return None


def num(x):
    try:
        return float(str(x).replace(",", "").replace("+", "").strip())
    except Exception:
        return None


def roc(d):  # '1151210' -> '20261210'
    d = str(d).strip().replace("/", "")
    if len(d) == 7 and d.isdigit():
        return f"{int(d[:3]) + 1911}{d[3:]}"
    if len(d) == 8 and d.isdigit():
        return d
    return None


def pick(row, *keys):
    for k in keys:
        if k in row and row[k] not in (None, ""):
            return row[k]
    return None


# ---------- 1. today's snapshot ----------
def snapshot():
    snap = {"twse": {}, "tpex": {}, "margin": {}, "taiex": None, "turnover": None, "tpexidx": None, "date": None}
    rows = getj("https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL") or []
    for r in rows:
        c, cl, v = r.get("Code"), num(r.get("ClosingPrice")), num(r.get("TradeVolume"))
        if c and cl and STOCK.match(c):
            snap["twse"][c] = [cl, v or 0]
        snap["date"] = snap["date"] or roc(r.get("Date"))
    rows = getj("https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes") or []
    if rows:
        print("tpex quote keys", list(rows[0].keys())[:20], file=sys.stderr)
    for r in rows:
        c = pick(r, "SecuritiesCompanyCode", "Code", "代號")
        cl = num(pick(r, "Close", "ClosingPrice", "收盤"))
        v = num(pick(r, "TradingShares", "TradeVolume", "成交股數"))
        if c and cl and STOCK.match(c):
            snap["tpex"][c] = [cl, v or 0]
        snap["date"] = snap["date"] or roc(pick(r, "Date", "日期"))
    rows = getj("https://openapi.twse.com.tw/v1/exchangeReport/MI_MARGN") or []
    for r in rows:
        c, m = r.get("股票代號"), num(r.get("融資今日餘額"))
        if c and m is not None and STOCK.match(c):
            snap["margin"][c] = m
    rows = getj("https://www.tpex.org.tw/openapi/v1/tpex_mainboard_margin_balance") or []
    if rows:
        print("tpex margin keys", list(rows[0].keys())[:20], file=sys.stderr)
    for r in rows:
        c = pick(r, "SecuritiesCompanyCode", "Code", "代號")
        m = num(pick(r, "MarginPurchaseBalance", "融資餘額", "MarginBalance"))
        if c and m is not None and STOCK.match(c):
            snap["margin"][c] = m
    fm = getj("https://openapi.twse.com.tw/v1/exchangeReport/FMTQIK") or []
    if fm:
        last = fm[-1]
        snap["taiex"], snap["turnover"] = num(last.get("TAIEX")), num(last.get("TradeValue"))
        snap["fmtqik"] = [[roc(x.get("Date")), num(x.get("TAIEX")), num(x.get("TradeValue"))] for x in fm]
    ti = getj("https://www.tpex.org.tw/openapi/v1/tpex_index") or []
    if ti:
        print("tpex index sample", json.dumps(ti[-1], ensure_ascii=False)[:200], file=sys.stderr)
    return snap


def monthly_avg():
    rows = getj("https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_AVG_ALL") or []
    return {r["Code"]: (num(r.get("ClosingPrice")), num(r.get("MonthlyAveragePrice"))) for r in rows if STOCK.match(r.get("Code") or "")}


# ---------- 2. NDC business-cycle signal ----------
LIGHTS = [(16, "藍燈", "blue"), (22, "黃藍燈", "yellowblue"), (31, "綠燈", "green"), (37, "黃紅燈", "yellowred"), (45, "紅燈", "red")]


def light_of(score):
    for hi, zh, en in LIGHTS:
        if score <= hi:
            return zh, en
    return "紅燈", "red"


def ndc_taiex(z, names):
    """Monthly TAIEX average, one of the official business-cycle signal components (same NDC open-data zip)."""
    out = []
    for n in names:
        if n.startswith(("schema", "manifest")) or not n.lower().endswith(".csv") or "構成項目" not in n:
            continue
        raw = z.read(n)
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("big5", "replace")
        rows = list(csv.DictReader(io.StringIO(text)))
        if not rows:
            continue
        keys = list(rows[0].keys())
        print("ndc parts", n, keys, file=sys.stderr)
        k = next((k for k in keys if "股價指數" in k), None)
        if not k:
            continue
        dk = next((k2 for k2 in keys if k2.lower() in ("date", "日期", "年月")), keys[0])
        for r in rows:
            v, d = num(r.get(k)), re.sub(r"\D", "", str(r.get(dk) or ""))
            if v is not None and len(d) >= 6:
                out.append([f"{d[:4]}-{d[4:6]}", round(v, 2)])
        if out:
            break
    out.sort()
    print("ndc taiex", len(out), out[-3:], file=sys.stderr)
    return out


def ndc():
    meta = getj("https://data.gov.tw/api/v2/rest/dataset/6099")
    if not meta:
        return None
    best = None
    for d in meta.get("result", {}).get("distribution", []):
        names = [f.get("name", "") for f in d.get("resourceField", [])]
        url = d.get("resourceDownloadUrl")
        print("ndc resource", d.get("resourceFormat"), url, [n for n in names if "分" in n or "燈" in n or "信號" in n][:4], file=sys.stderr)
        if url and any("分數" in n or "信號" in n for n in names) and (d.get("resourceFormat") or "").upper() in ("CSV", "JSON", "ZIP"):
            best = best or (url, d.get("resourceFormat").upper())
    if not best:
        return None
    try:
        raw = get(best[0])
    except Exception as e:
        print("FAIL ndc download", str(e)[:120], file=sys.stderr)
        return None
    taiex = []
    if best[1] == "ZIP":
        z = zipfile.ZipFile(io.BytesIO(raw))
        names = z.namelist()
        print("ndc zip files", names, file=sys.stderr)
        data = [n for n in names if n.lower().endswith(".csv") and not n.startswith(("schema", "manifest"))]
        name = next((n for n in data if "燈號" in n), data[0] if data else None)
        if not name:
            return None
        raw, best = z.read(name), (best[0], "CSV")
        taiex = ndc_taiex(z, names)
    if best[1] == "JSON":
        rows = json.loads(raw)
    else:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("big5", "replace")
        rows = list(csv.DictReader(io.StringIO(text)))
    if not rows:
        return None
    keys = list(rows[0].keys())
    print("ndc columns", keys, file=sys.stderr)
    sk = next((k for k in keys if "綜合分數" in k or "綜合判斷分數" in k or ("對策信號" in k and "分" in k)), None)
    dk = next((k for k in keys if k.lower() in ("date", "日期", "年月") or "Date" in k), keys[0])
    if not sk:
        return None
    hist = []
    for r in rows:
        s = num(r.get(sk))
        d = str(r.get(dk) or "").strip()
        if s is not None and d:
            hist.append([d[:7].replace("/", "-"), int(round(s))])
    hist.sort()
    if not hist:
        return None
    m, s = hist[-1]
    zh, en = light_of(s)
    print("ndc latest", m, s, zh, file=sys.stderr)
    lk = next((k for k in keys if "領先指標不含趨勢" in k), None)  # trend-adjusted leading index (100 = long-term trend)
    lead = []
    if lk:
        for r in rows:
            v = num(r.get(lk)); d = str(r.get(dk) or "").strip()
            if v is not None and d:
                lead.append([d[:7].replace("/", "-"), round(v, 2)])
        lead.sort()
    return {"month": m, "score": s, "light": zh, "key": en, "history": [[h[0], h[1], light_of(h[1])[1]] for h in hist[-24:]],
            "lead": lead[-24:], "taiex": taiex[-36:],
            "source": "國家發展委員會 景氣指標及燈號（政府資料開放平臺 6099）"}


# ---------- 3. heat ----------
def load_history():
    days = []
    if HIST.exists():
        for f in sorted(HIST.glob("*.json")):
            try:
                days.append(json.loads(f.read_text()))
            except Exception:
                pass
    return days


def pct_rank(vals):
    """value -> 0..100 percentile within the list (ties share)."""
    s = sorted(v for v in vals.values() if v is not None)
    if len(s) < 5:
        return {}
    out = {}
    import bisect
    for k, v in vals.items():
        if v is not None:
            out[k] = round(100 * bisect.bisect_left(s, v) / max(len(s) - 1, 1))
    return out


def heat(days, mavg):
    """Per stock: trend (return vs market), activity (recent volume vs longer average), stretch (distance above
    its moving average). Each ranked 0-100 across the market; heat = average of the available ranks."""
    n = len(days)
    series = {}
    for d in days:
        for mk in ("twse", "tpex"):
            for c, (cl, v) in d.get(mk, {}).items():
                series.setdefault(c, []).append((cl, v))
    mkt = [d.get("taiex") for d in days if d.get("taiex")]
    trend, act, stretch = {}, {}, {}
    if n >= 20:
        mret = (mkt[-1] / mkt[-20] - 1) if len(mkt) >= 20 else 0
        for c, s in series.items():
            if len(s) >= 20:
                trend[c] = s[-1][0] / s[-20][0] - 1 - mret
                ma = statistics.fmean(x[0] for x in s[-min(len(s), 60):])
                stretch[c] = s[-1][0] / ma - 1
            if len(s) >= 40:
                short = statistics.fmean(x[1] for x in s[-20:])
                long_ = statistics.fmean(x[1] for x in s[-min(len(s), 120):])
                act[c] = short / long_ if long_ else None
        basis = f"近 {min(n, 120)} 個交易日"
    else:
        # not enough history yet: close vs this month's average price (listed stocks only)
        for c, (cl, av) in mavg.items():
            if cl and av:
                stretch[c] = cl / av - 1
        basis = "本月均價（歷史資料累積中）"
    ranks = [pct_rank(x) for x in (trend, act, stretch)]
    out = {}
    for c in set().union(*[r.keys() for r in ranks]):
        vs = [r[c] for r in ranks if c in r]
        out[c] = {"h": round(sum(vs) / len(vs))}
        if c in ranks[0]: out[c]["t"] = ranks[0][c]
        if c in ranks[1]: out[c]["a"] = ranks[1][c]
        if c in ranks[2]: out[c]["s"] = ranks[2][c]
    return out, basis, n


REV_URLS = [("twse", "https://openapi.twse.com.tw/v1/opendata/t187ap05_L"),
            ("tpex", "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap05_O")]
REVH = HIST.parent / "rev"


def rcol(row, *subs):
    """Value of the first column whose name contains one of subs (tried in order)."""
    for sub in subs:
        for k, v in row.items():
            if sub in k and v not in (None, ""):
                return v
    return ""


# official 產業別 codes used in the TWSE/TPEx company and monthly revenue files
IND = {"01": "水泥工業", "02": "食品工業", "03": "塑膠工業", "04": "紡織纖維", "05": "電機機械", "06": "電器電纜",
       "08": "玻璃陶瓷", "09": "造紙工業", "10": "鋼鐵工業", "11": "橡膠工業", "12": "汽車工業", "14": "建材營造",
       "15": "航運業", "16": "觀光餐旅", "17": "金融保險", "18": "貿易百貨", "19": "綜合", "20": "其他",
       "21": "化學工業", "22": "生技醫療業", "23": "油電燃氣業", "24": "半導體業", "25": "電腦及週邊設備業",
       "26": "光電業", "27": "通信網路業", "28": "電子零組件業", "29": "電子通路業", "30": "資訊服務業",
       "31": "其他電子業", "32": "文化創意業", "33": "農業科技業", "34": "電子商務", "35": "綠能環保",
       "36": "數位雲端", "37": "運動休閒", "38": "居家生活"}


def ind_name(v):
    v = str(v or "").strip()
    if not v:
        return ""
    if v.isdigit():
        return IND.get(v.zfill(2), "")
    return v


def revenue():
    """Latest monthly revenue for every listed TW company (official monthly filing), saved per month to history,
    and a fundamental heat: average of the market-wide ranks of this month's and year-to-date revenue growth."""
    rows = {}
    for mk, url in REV_URLS:
        data = getj(url) or []
        if data:
            print("rev keys", mk, len(data), list(data[0].keys())[:14], file=sys.stderr)
        for r in data:
            c = str(rcol(r, "公司代號", "SecuritiesCompanyCode")).strip()
            if not STOCK.match(c):
                continue
            ymv = str(rcol(r, "資料年月", "DataYearMonth", "YearMonth")).strip()
            rev = num(rcol(r, "營業收入-當月營收", "當月營收", "MonthlyRevenue", "Revenue"))
            yoy = num(rcol(r, "營業收入-去年同月增減(%)", "去年同月增減(%)", "YoY"))
            ytd = num(rcol(r, "累計營業收入-前期比較增減(%)", "前期比較增減(%)", "Accumulated"))
            if rev is None or not ymv:
                continue
            ym_ = f"{int(ymv[:-2]) + 1911}{ymv[-2:]}" if len(ymv) in (5, 6) and int(ymv[:-2]) < 1000 else ymv
            rows[c] = {"ym": ym_, "rev": rev, "yoy": yoy, "ytd": ytd,
                       "i": ind_name(rcol(r, "產業別", "Industry", "SecuritiesIndustryCode"))}
    if not rows:
        return None
    REVH.mkdir(parents=True, exist_ok=True)
    by_month = {}
    for c, r in rows.items():
        by_month.setdefault(r["ym"], {})[c] = [r["rev"], r["yoy"], r["ytd"]]
    for ymv, d in by_month.items():
        f = REVH / f"{ymv}.json"
        old = json.loads(f.read_text()) if f.exists() else {}
        old.update(d)
        f.write_text(json.dumps(old, ensure_ascii=False, separators=(",", ":")))
    # growth is noisy at extremes; clip before ranking so one-off jumps don't dominate
    clip = lambda v: None if v is None else max(-80.0, min(200.0, v))
    r1 = pct_rank({c: clip(r["yoy"]) for c, r in rows.items()})
    r2 = pct_rank({c: clip(r["ytd"]) for c, r in rows.items()})
    hist, y3 = {}, {}
    for f in sorted(REVH.glob("*.json"))[-13:]:  # last 13 months, for a small trend line
        d = json.loads(f.read_text())
        for c, v in d.items():
            hist.setdefault(c, []).append(round(v[0] / 1e5, 1))  # 億元
            if v[1] is not None:
                y3.setdefault(c, []).append([f.stem, round(v[1], 1)])
    out = {}
    for c, r in rows.items():
        vs = [x[c] for x in (r1, r2) if c in x]
        if not vs:
            continue
        out[c] = {"h": round(sum(vs) / len(vs)), "ym": r["ym"], "rev": round(r["rev"] / 1e5, 1),
                  "yoy": r["yoy"], "ytd": r["ytd"]}
        if r["i"]:
            out[c]["i"] = r["i"]
        if len(y3.get(c, [])) > 1:
            out[c]["y3"] = y3[c][-3:]
        if len(hist.get(c, [])) > 1:
            out[c]["trend"] = hist[c]
    from collections import Counter
    print("industries", Counter(r["i"] for r in rows.values()).most_common(50), file=sys.stderr)
    print("revenue heat", len(out), {c: out.get(c) for c in ("2330", "2327", "2454")}, file=sys.stderr)
    return out


def market_temp(days, snap, mavg, stocks):
    """Our own transparent market temperature (0-100) from public components: breadth (share of stocks above
    their average), turnover vs its recent average, and margin balance change. Labelled as ours."""
    parts = {}
    above = [1 if cl > av else 0 for cl, av in mavg.values() if cl and av]
    if above:
        parts["breadth"] = round(100 * sum(above) / len(above))
    fm = snap.get("fmtqik") or []
    vals = [x[2] for x in fm if x[2]]
    if len(vals) >= 5:
        r = vals[-1] / statistics.fmean(vals[:-1])
        parts["turnover"] = max(0, min(100, round(50 + (r - 1) * 100)))
    if len(days) >= 20:
        m0 = sum(days[-20].get("margin", {}).values()); m1 = sum(days[-1].get("margin", {}).values())
        if m0:
            parts["margin"] = max(0, min(100, round(50 + (m1 / m0 - 1) * 500)))
    if not parts:
        return None
    t = round(sum(parts.values()) / len(parts))
    label = "偏冷" if t < 35 else "持平" if t < 60 else "偏熱" if t < 80 else "過熱"
    return {"score": t, "label": label, "parts": parts}


def gov_csv(ds):
    """Rows of the CSV distribution of a data.gov.tw dataset (resolved through the platform's own API)."""
    meta = getj(f"https://data.gov.tw/api/v2/rest/dataset/{ds}")
    for d in (meta or {}).get("result", {}).get("distribution", []):
        url = d.get("resourceDownloadUrl") or ""
        if (d.get("resourceFormat") or "").upper() != "CSV" or not url.startswith("http"):
            continue
        print("dataset", ds, url, file=sys.stderr)
        raw = get(url.replace("http://", "https://", 1))
        for enc in ("utf-8-sig", "big5", "cp950"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        lines = text.splitlines()
        head = next((i for i, l in enumerate(lines[:10]) if "代號" in l), 0)  # some files have a title line first
        return list(csv.DictReader(io.StringIO("\n".join(lines[head:]))))
    return []


def valuation():
    """P/E, P/B and dividend yield of every listed (data.gov.tw 11547) and OTC (11373) stock, government open data."""
    out = {}
    for ds in ("11547", "11373"):
        try:
            rows = gov_csv(ds)
        except Exception as e:
            print("FAIL valuation", ds, str(e)[:120], file=sys.stderr)
            continue
        if rows:
            print("valuation keys", ds, list(rows[0].keys()), file=sys.stderr)
        for r in rows:
            c = str(rcol(r, "證券代號", "股票代號", "代號")).strip().strip('="')
            if not STOCK.match(c):
                continue
            pe, pb, dy = num(rcol(r, "本益比")), num(rcol(r, "股價淨值比", "淨值比")), num(rcol(r, "殖利率"))
            if pe is None and pb is None:
                continue
            out[c] = [pe, pb, dy]
    print("valuation", len(out), {c: out.get(c) for c in ("2330", "2327", "6510")}, file=sys.stderr)
    return out or None


def institutional():
    """Net buying by foreign investors, investment trusts and dealers for each OTC stock (data.gov.tw 11856, TPEx).
    The listed market's per-stock table is not among the government open datasets, so listed stocks have none."""
    rows = gov_csv("11856")
    if rows:
        print("inst keys", list(rows[0].keys()), "sample", list(rows[0].values())[:12], file=sys.stderr)
    out, date = {}, ""
    for r in rows:
        c = str(rcol(r, "代號")).strip().strip('="')
        if not STOCK.match(c):
            continue
        d = re.sub(r"\D", "", str(rcol(r, "資料日期", "日期") or ""))
        if len(d) in (7, 8) and not date:  # ROC 1151211 or 20261211
            y = int(d[:-4]) + (1911 if len(d) == 7 else 0)
            date = f"{y}-{d[-4:-2]}-{d[-2:]}"
        ex = lambda *ks: next((r[k] for k in ks if r.get(k) not in (None, "")), None)  # exact column names (11856 headers)
        f = num(ex("外資及陸資買賣超股數"))
        t = num(ex("投信買賣超股數"))
        dl = num(ex("自營商買賣超股數"))
        tot = num(ex("三大法人買賣超股數合計"))
        if f is None and t is None:
            continue
        k = lambda x: None if x is None else round(x / 1000)  # shares → 張
        out[c] = [k(f), k(t), k(dl), k(tot)]
    print("inst", len(out), date, {c: out.get(c) for c in ("6488", "5347", "3105")}, file=sys.stderr)
    return (out, date) if out else (None, None)


def main():
    snap = snapshot()
    mavg = monthly_avg()
    val = valuation()
    if snap["date"] and (snap["twse"] or snap["tpex"]):
        HIST.mkdir(parents=True, exist_ok=True)
        keep = {k: snap[k] for k in ("date", "twse", "tpex", "margin", "taiex", "turnover")}
        keep["val"] = {c: v[:2] for c, v in (val or {}).items()}  # daily P/E and P/B, so each stock's own band builds up
        f = HIST / f"{snap['date']}.json"
        if f.exists():  # a later run for the same day never throws away parts an earlier run got
            old = json.loads(f.read_text())
            for k, v in old.items():
                if not keep.get(k):
                    keep[k] = v
        (HIST / f"{snap['date']}.json").write_text(json.dumps(keep, ensure_ascii=False, separators=(",", ":")))
        print("saved snapshot", snap["date"], len(snap["twse"]), len(snap["tpex"]), len(snap["margin"]), file=sys.stderr)
    days = load_history()
    stocks, basis, n = heat(days, mavg)
    LAST = HIST.parent / "market_last.json"  # previous output, kept in the history branch
    prev = json.loads(LAST.read_text()) if LAST.exists() else {}
    try:
        inst, inst_date = institutional()
    except Exception as e:
        print("FAIL inst", str(e)[:120], file=sys.stderr)
        inst, inst_date = None, None
    out = {
        "generated": datetime.now(TW).isoformat(timespec="seconds"),
        "date": snap["date"] or prev.get("date"),
        "days": n,
        "basis": basis,
        "ndc": ndc() or prev.get("ndc"),
        "temp": market_temp(days, snap, mavg, stocks) or prev.get("temp"),
        "taiex": snap.get("taiex") or prev.get("taiex"),
        "stocks": stocks or prev.get("stocks", {}),
        "rev": revenue() or prev.get("rev", {}),
        "val": val or prev.get("val"),
        "val_date": datetime.now(TW).strftime("%Y-%m-%d"),
        "inst": inst or prev.get("inst"),
        "inst_date": (inst_date or snap.get("date") or datetime.now(TW).strftime("%Y-%m-%d")) if inst else prev.get("inst_date"),
        "rev_note": "營收熱度：最新月營收年增率與今年累計年增率，在全部上市櫃公司中的排名（0 到 100）。",
        "note": "股價熱度只描述近期股價走勢、成交熱絡程度與偏離均價的程度，在全市場中的排名（0 到 100），不是買賣建議。",
    }
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")))
    LAST.write_text(OUT.read_text())
    print("market.json", out["date"], "stocks", len(out["stocks"]), "ndc", (out["ndc"] or {}).get("light"), "temp", out["temp"], file=sys.stderr)
    for c in ("2330", "2327", "2454", "3711"):
        print("sample heat", c, out["stocks"].get(c), file=sys.stderr)


if __name__ == "__main__":
    main()
