#!/usr/bin/env python3
"""US company data from SEC EDGAR (public, US government; fair-access rules: contact User-Agent, <=10 requests/s).

Writes data/us.json:
  float  {ticker: public float in USD}            -> ranks US stocks in search
  rev    {ticker: {h,q,rev,yoy,trend}}            -> quarterly revenue + revenue heat (0-100 rank among US filers)
  subs   {ticker: {n,tw,date,url}}                -> subsidiaries listed in the latest annual report (Exhibit 21 / 20-F Exhibit 8)
  links  [{a,b,label,type,quote,url,date,src}]    -> Taiwan listed companies named in a US annual report (supplier / customer)
  names  {ticker: name}

Slow and incremental: each run reads at most MAX_DOCS annual reports, largest companies and those already in the graph first,
and keeps what it read in history/edgar/filings.json so a report is only read again when a newer one is filed.
SEC_UA (contact) comes from the environment and is never printed.
"""
import gzip, html, json, os, re, sys, time, urllib.error, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HIST = ROOT / "history" / "edgar"
CACHE = HIST / "filings.json"
OUT = ROOT / "data" / "us.json"
UNIVERSE = int(os.environ.get("EDGAR_UNIVERSE", "600"))
MAX_DOCS = int(os.environ.get("EDGAR_MAX_DOCS", "120"))
TIME_LIMIT = float(os.environ.get("EDGAR_TIME_LIMIT", "900"))
UA = os.environ.get("SEC_UA", "").strip()
T0 = time.time()
_last = [0.0]
stats = {"requests": 0, "errors": 0}

# Taiwan listed companies as they are written in US filings. The Chinese name is checked against the official
# listing (data/index.json) at run time, so a wrong code is dropped instead of drawn.
TW = [
    ("2330", "台積電", r"Taiwan Semiconductor Manufacturing|\bTSMC\b"),
    ("2317", "鴻海", r"\bHon Hai\b|\bFoxconn\b(?! Technology)"),
    ("2382", "廣達", r"\bQuanta Computer"),
    ("3231", "緯創", r"\bWistron\b(?! ?NeWeb)"),
    ("6669", "緯穎", r"\bWiwynn\b"),
    ("2356", "英業達", r"\bInventec\b"),
    ("4938", "和碩", r"\bPegatron\b"),
    ("2324", "仁寶", r"\bCompal Electronics|\bCompal\b"),
    ("3711", "日月光投控", r"\bASE Technology|Advanced Semiconductor Engineering|\bASE Group\b|Siliconware Precision|\bSPIL\b"),
    ("2454", "聯發科", r"\bMediaTek\b"),
    ("2303", "聯電", r"United Microelectronics|\bUMC\b"),
    ("6770", "力積電", r"\bPowerchip\b"),
    ("5347", "世界", r"Vanguard International Semiconductor"),
    ("2408", "南亞科", r"\bNanya Technology"),
    ("2344", "華邦電", r"\bWinbond\b"),
    ("2337", "旺宏", r"\bMacronix\b"),
    ("3008", "大立光", r"\bLargan\b"),
    ("2308", "台達電", r"\bDelta Electronics"),
    ("2301", "光寶科", r"\bLite-On\b|\bLiteOn\b"),
    ("3037", "欣興", r"\bUnimicron\b"),
    ("8046", "南電", r"Nan Ya Printed Circuit|Nan Ya PCB"),
    ("3189", "景碩", r"\bKinsus\b"),
    ("2327", "國巨", r"\bYageo\b"),
    ("3443", "創意", r"Global Unichip"),
    ("3661", "世芯-KY", r"\bAlchip\b"),
    ("2379", "瑞昱", r"\bRealtek\b"),
    ("3034", "聯詠", r"\bNovatek\b"),
    ("2409", "友達", r"\bAU Optronics|\bAUO\b"),
    ("3481", "群創", r"\bInnolux\b"),
    ("2345", "智邦", r"\bAccton\b"),
    ("2357", "華碩", r"\bASUSTeK\b|\bASUS\b"),
    ("2353", "宏碁", r"\bAcer Inc"),
    ("2449", "京元電子", r"King Yuan Electronics|\bKYEC\b"),
    ("2368", "金像電", r"Gold Circuit Electronics"),
    ("2383", "台光電", r"Elite Material"),
    ("3017", "奇鋐", r"Asia Vital Components"),
    ("6488", "環球晶", r"\bGlobalWafers\b"),
    ("4919", "新唐", r"\bNuvoton\b"),
    ("8299", "群聯", r"\bPhison\b"),
    ("5274", "信驊", r"\bASPEED\b"),
    ("3533", "嘉澤", r"\bLotes\b"),
    ("2412", "中華電", r"Chunghwa Telecom"),
    ("9904", "寶成", r"\bPou Chen\b"),
    ("9910", "豐泰", r"\bFeng Tay\b"),
    ("1476", "儒鴻", r"\bEclat Textile"),
    ("1477", "聚陽", r"\bMakalot\b"),
    ("9921", "巨大", r"Giant Manufacturing"),
    ("2474", "可成", r"Catcher Technology"),
    ("2395", "研華", r"\bAdvantech\b"),
    ("6239", "力成", r"Powertech Technology"),
    ("2376", "技嘉", r"\bGigabyte Technology|\bGIGABYTE\b"),
    ("2377", "微星", r"Micro-Star International"),
    ("3529", "力旺", r"eMemory Technology"),
    ("2385", "群光", r"\bChicony\b"),
    ("3406", "玉晶光", r"Genius Electronic Optical"),
    ("6176", "瑞儀", r"Radiant Opto"),
    ("2492", "華新科", r"Walsin Technology"),
    ("5269", "祥碩", r"\bASMedia\b"),
    ("2059", "川湖", r"\bKing Slide\b"),
    ("3665", "貿聯-KY", r"\bBizLink\b"),
    ("2360", "致茂", r"Chroma ATE"),
    ("6515", "穎崴", r"\bWinWay\b"),
    ("2603", "長榮", r"Evergreen Marine"),
    ("2609", "陽明", r"Yang Ming Marine"),
    ("2002", "中鋼", r"China Steel Corporation"),
]

CUST = re.compile(r"accounted for[^.;]{0,80}?\d+(\.\d+)?\s?%\s+of\s+(our\s+|the\s+company'?s\s+)?(total\s+|net\s+|consolidated\s+)?(revenue|sales|net sales)|\bcustomers?\b|sales to\b|revenue from\b", re.I)
SUPP = re.compile(r"foundr|contract manufactur|manufactur|\bsuppl|assembl|packag|\btest(ing)?\b|\bvendor|\bsource[ds]?\b|\bODMs?\b|\bfabricat|\bproduce", re.I)
COMP = re.compile(r"\bcompet", re.I)
STRONG_CUST = re.compile(r"\bsales to\b|revenue from sales to|significant customers|largest customers|customers? (include|included|such as)|licensed customers|\bdirect customers?\b", re.I)
PART = re.compile(r"collaborat|partnership|joint venture|strategic (alliance|agreement)", re.I)


def throttle():
    d = time.time() - _last[0]
    if d < 0.15:
        time.sleep(0.15 - d)
    _last[0] = time.time()


def get(url, tries=4):
    for k in range(tries):
        throttle()
        stats["requests"] += 1
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Encoding": "gzip"})
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                b = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    b = gzip.decompress(b)
                return b
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise
            if e.code in (429, 500, 502, 503, 504) and k < tries - 1:
                time.sleep(2 + 3 * k)
                continue
            raise
        except Exception:
            if k < tries - 1:
                time.sleep(2 + 3 * k)
                continue
            raise


def getj(url):
    return json.loads(get(url))


def text_of(b):
    s = b.decode("utf-8", "replace")
    s = re.sub(r"(?is)<ix:header>.*?</ix:header>", " ", s)
    s = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", s)
    s = re.sub(r"(?s)<[^>]+>", " ", s)
    s = html.unescape(s).replace("\xa0", " ")
    return re.sub(r"\s+", " ", s)


BOUND = re.compile(r"(?<!\bInc)(?<!\bLtd)(?<!\bCo)(?<!\bCorp)(?<!\bNo)(?<!\bU\.S)(?<!\bvs)\.\s+(?=[A-Z\u201c\"(])|;\s")


def sentence(t, i, j):
    a = 0
    for m in BOUND.finditer(t, max(0, i - 320), i):
        a = m.end()
    a = max(a, i - 320)
    m = BOUND.search(t, j, j + 320)
    b = m.start() + 1 if m else j + 260
    return t[a:b].strip(" ;")[:420]


def plausible(s):
    letters = sum(ch.isalpha() for ch in s)
    return (letters > 0.7 * len(s) and s.count("%") + s.count("\u2014") < 4
            and re.search(r"\b(we|our|us)\b|the company", s, re.I))


def scan_mentions(t, tw):
    hits = []
    for code, _, pat in tw:
        best = None
        for m in re.finditer(pat, t):
            s = sentence(t, m.start(), m.end())
            if COMP.search(s) or not plausible(s):
                continue
            if STRONG_CUST.search(s):
                kind = "cust"
            elif PART.search(s):
                kind = "part"
            elif CUST.search(s) and not re.search(r"supplier|foundr|contract manufactur", s, re.I):
                kind = "cust"
            elif SUPP.search(s):
                kind = "supp"
            else:
                continue
            score = 2 if kind == "cust" and "%" in s else 1
            if not best or score > best[0]:
                best = (score, kind, s)
            if score == 2:
                break
        if best:
            hits.append({"code": code, "kind": best[1], "quote": best[2]})
    return hits


def label_of(kind, q):
    if kind == "cust":
        return "客戶"
    if kind == "part":
        return "合作夥伴"
    if re.search(r"foundr|wafer", q, re.I):
        return "晶圓代工"
    if re.search(r"assembl|packag|test", q, re.I) and not re.search(r"contract manufactur|ODM", q, re.I):
        return "封裝測試"
    if re.search(r"contract manufactur|ODM|manufactur", q, re.I):
        return "代工製造"
    return "供應商"


def parse_subs(b):
    s = b.decode("utf-8", "replace")
    rows = []
    for tr in re.findall(r"(?is)<tr[^>]*>(.*?)</tr>", s):
        cells = [re.sub(r"\s+", " ", html.unescape(re.sub(r"(?s)<[^>]+>", " ", c))).replace("\xa0", " ").strip()
                 for c in re.findall(r"(?is)<t[dh][^>]*>(.*?)</t[dh]>", tr)]
        cells = [c for c in cells if c]
        if cells:
            rows.append(cells)
    if not rows:  # plain text exhibit
        rows = [[ln.strip()] for ln in text_of(b).split("  ") if len(ln.strip()) > 3]
    head = re.compile(r"^(name|subsidiar|jurisdiction|state or|country|incorporat|organized|exhibit|list of)", re.I)
    ents = [r for r in rows if not head.match(r[0]) and len(r[0]) > 2]
    tw = [r[0] for r in ents if any("Taiwan" in c for c in r)]
    return {"n": len(ents), "tw": tw[:12], "ntw": len(tw)}


def latest_annual(cik, sub=None):
    sub = sub or getj(f"https://data.sec.gov/submissions/CIK{cik:010d}.json")
    r = sub.get("filings", {}).get("recent", {})
    for i, f in enumerate(r.get("form", [])):
        if f in ("10-K", "20-F"):
            return {"form": f, "acc": r["accessionNumber"][i], "date": r.get("reportDate", [""])[i] or r["filingDate"][i],
                    "doc": r["primaryDocument"][i]}
    return None


def recent_filings(cik, sub, days=200):
    # the company's own results filings, for its news list: quarterly and annual reports, and 8-Ks whose
    # item 2.02 ("Results of Operations and Financial Condition") is the earnings release
    r = sub.get("filings", {}).get("recent", {})
    cut = time.strftime("%Y-%m-%d", time.gmtime(time.time() - days * 86400))
    out = []
    for i, f in enumerate(r.get("form", [])):
        d = r["filingDate"][i]
        if d < cut:
            break
        items = (r.get("items") or [""] * (i + 1))[i] or ""
        if f in ("10-Q", "10-K", "20-F", "40-F") or (f == "8-K" and "2.02" in items):
            out.append({"form": f, "date": d, "period": (r.get("reportDate") or [""] * (i + 1))[i] or "",
                        "url": f"https://www.sec.gov/Archives/edgar/data/{cik}/{r['accessionNumber'][i].replace('-', '')}/{r['primaryDocument'][i]}"})
    return out[:6]


F4_DAYS = 90
F4_MAX = int(os.environ.get("EDGAR_F4_MAX", "1500"))
F4_CACHE = HIST / "form4.json"


def form4_list(sub):
    """Insider reports (Form 4) where this company is the issuer, filed in the last 90 days."""
    r = sub.get("filings", {}).get("recent", {})
    since = time.strftime("%Y-%m-%d", time.gmtime(time.time() - F4_DAYS * 86400))
    out = []
    for i, f in enumerate(r.get("form", [])):
        if f == "4" and r["filingDate"][i] >= since:
            out.append((r["accessionNumber"][i], r["filingDate"][i], r["primaryDocument"][i]))
    return out


def parse_form4(b, cik):
    """Open-market purchases (code P) and sales (code S) in one Form 4, in US dollars."""
    import xml.etree.ElementTree as ET
    root = ET.fromstring(b)
    v = lambda e, path: (e.findtext(path) or "").strip()
    if v(root, "issuer/issuerCik").lstrip("0") != str(cik):
        return None
    owner = v(root, "reportingOwner/reportingOwnerId/rptOwnerName")
    plan = v(root, "aff10b5One") in ("1", "true")
    buy = sell = 0.0
    for t in root.iter("nonDerivativeTransaction"):
        code = v(t, "transactionCoding/transactionCode")
        if code not in ("P", "S"):
            continue
        try:
            amt = float(v(t, "transactionAmounts/transactionShares/value") or 0) * float(v(t, "transactionAmounts/transactionPricePerShare/value") or 0)
        except ValueError:
            continue
        if code == "P":
            buy += amt
        else:
            sell += amt
    return {"o": owner[:60], "b": round(buy), "s": round(sell), "p": plan}


def insider(cik, sub, f4, budget):
    """Summary of the last 90 days, or None while some reports are still unread."""
    lst = form4_list(sub)
    nd_ok = True
    for acc, d, doc in lst:
        if acc in f4:
            continue
        if budget[0] <= 0:
            nd_ok = False
            continue
        raw = doc.split("/")[-1]  # primaryDocument points at the styled view; the XML sits beside it
        try:
            res = parse_form4(get(f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}/{raw}"), cik)
        except Exception as e:
            stats["errors"] += 1
            nd_ok = False
            continue
        budget[0] -= 1
        f4[acc] = dict(res or {"x": 1}, d=d)
    if not nd_ok:
        return None
    rows = [f4[a] for a, _, _ in lst if "x" not in f4[a]]
    buy = sum(r["b"] for r in rows); sell = sum(r["s"] for r in rows)
    return {"buy": buy, "sell": sell, "nb": len({r["o"] for r in rows if r["b"]}), "ns": len({r["o"] for r in rows if r["s"]}),
            "plan": round(sum(r["s"] for r in rows if r["p"]) / sell, 2) if sell else 0, "n": len(lst),
            "upto": time.strftime("%Y-%m-%d", time.gmtime())}


def exhibit(cik, acc, form):
    nd = acc.replace("-", "")
    b = get(f"https://www.sec.gov/Archives/edgar/data/{cik}/{nd}/{acc}-index.htm").decode("utf-8", "replace")
    want = "EX-21" if form == "10-K" else "EX-8"
    for tr in re.findall(r"(?is)<tr[^>]*>(.*?)</tr>", b):
        tds = re.findall(r"(?is)<td[^>]*>(.*?)</td>", tr)
        if len(tds) >= 4 and re.sub(r"<[^>]+>", "", tds[3]).strip().upper().startswith(want):
            m = re.search(r'href="([^"]+)"', tr)
            if m:
                h = m.group(1)
                return "https://www.sec.gov" + h if h.startswith("/") else h
    return None


def frames(concept, period, tax="us-gaap"):
    try:
        return getj(f"https://data.sec.gov/api/xbrl/frames/{tax}/{concept}/USD/{period}.json").get("data", [])
    except Exception as e:
        stats["errors"] += 1
        print("frame", concept, period, "failed:", str(e)[:80])
        return []


def quarters_back(n):
    """Calendar quarters ending at the latest one that has had time to be filed (about 45 days)."""
    t = time.gmtime(time.time() - 50 * 86400)
    y, q = t.tm_year, (t.tm_mon - 1) // 3  # q = last complete quarter number (0 means Q4 of last year)
    if q == 0:
        y, q = y - 1, 4
    out = []
    for _ in range(n):
        out.append((y, q))
        q -= 1
        if q == 0:
            y, q = y - 1, 4
    return out[::-1]


def pct_ranks(vals):
    s = sorted(vals.values())
    n = len(s)
    import bisect
    return {k: round(100 * (bisect.bisect_left(s, v) + bisect.bisect_right(s, v)) / 2 / max(n - 1, 1)) if n > 1 else 50
            for k, v in vals.items()}


def revenue(cik2t):
    qs = quarters_back(11)
    years = sorted({y for y, _ in qs})
    per = {}  # cik -> {(y,q): val}
    for y, q in qs:
        for concept in ("RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues"):
            for d in frames(concept, f"CY{y}Q{q}"):
                per.setdefault(d["cik"], {}).setdefault((y, q), {})[concept] = d["val"]
    pick = lambda m: m.get("Revenues", m.get("RevenueFromContractWithCustomerExcludingAssessedTax"))
    annual = {}  # cik -> {(y,q) of the period's last quarter: {concept: val}}
    for y in sorted(set(years) | {years[-1] + 1}):
        for concept in ("RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues"):
            for d in frames(concept, f"CY{y}"):
                e = str(d.get("end") or "")
                if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", e):
                    continue
                ey, em, ed = int(e[:4]), int(e[5:7]), int(e[8:])
                if ed <= 7:  # periods ending in the first days of a month belong to the quarter before
                    em -= 1
                    if em == 0:
                        ey, em = ey - 1, 12
                annual.setdefault(d["cik"], {}).setdefault((ey, (em - 1) // 3 + 1), {})[concept] = d["val"]
    rows = {}
    for cik, m in per.items():
        t = cik2t.get(cik)
        if not t:
            continue
        v = {k: pick(x) for k, x in m.items()}
        for (ey, eq), am in annual.get(cik, {}).items():  # the fiscal year's last quarter is often only inside the annual figure
            four, yy, qq = [], ey, eq
            for _ in range(4):
                four.append((yy, qq)); qq -= 1
                if qq == 0:
                    yy, qq = yy - 1, 4
            miss = [k for k in four if k not in v]
            if len(miss) == 1 and pick(am):
                v[miss[0]] = pick(am) - sum(v[k] for k in four if k in v)
        have = [k for k in qs if k in v]
        if not have:
            continue
        last = have[-1]
        if qs.index(last) < len(qs) - 2:  # stale
            continue
        prev = (last[0] - 1, last[1])
        if prev not in v or v[prev] <= 0 or v[last] < 5e7:
            continue
        yoy = (v[last] / v[prev] - 1) * 100
        i = qs.index(last)
        ttm = None
        if i >= 7 and all(qs[k] in v for k in range(i - 7, i + 1)):
            a = sum(v[qs[k]] for k in range(i - 3, i + 1))
            b = sum(v[qs[k]] for k in range(i - 7, i - 3))
            if b > 0:
                ttm = (a / b - 1) * 100
        rows[t] = {"q": f"{last[0]}Q{last[1]}", "rev": round(v[last] / 1e8, 1), "yoy": round(yoy, 1),
                   "ttm": None if ttm is None else round(ttm, 1), "trend": [round(v[k] / 1e8, 1) for k in have[-8:]]}
    clip = lambda x: max(-80.0, min(200.0, x))
    r1 = pct_ranks({t: clip(r["yoy"]) for t, r in rows.items()})
    r2 = pct_ranks({t: clip(r["ttm"]) for t, r in rows.items() if r["ttm"] is not None})
    for t, r in rows.items():
        r["h"] = round((r1[t] + r2[t]) / 2) if t in r2 else r1[t]
    print("us revenue", len(rows), "quarters", qs[0], "-", qs[-1])
    return rows


def public_float(cik2t):
    y = time.gmtime().tm_year
    out = {}
    for yy, q in [(yy, q) for yy in (y - 1, y) for q in (1, 2, 3, 4)]:  # float date follows each company's fiscal year
        for d in frames("EntityPublicFloat", f"CY{yy}Q{q}I", "dei"):
            t = cik2t.get(d["cik"])
            if t and d["val"] > 0:
                out[t] = d["val"]
    print("public float", len(out))
    return out


def main():
    if "@" not in UA:
        print("SEC_UA not set; skipping EDGAR")
        return
    tick = getj("https://www.sec.gov/files/company_tickers.json")
    rows = [tick[k] for k in sorted(tick, key=int)]
    cik2t, t2cik, names = {}, {}, {}
    for r in rows:
        t = r["ticker"].upper()
        cik2t.setdefault(r["cik_str"], t)
        t2cik.setdefault(t, r["cik_str"])
        names.setdefault(t, r["title"])
    flt = public_float(cik2t)
    rank = {r["ticker"].upper(): i for i, r in enumerate(rows)}
    for t in list(flt):  # a few filers report float in the wrong unit; the SEC list is roughly largest first
        est = 4.5e12 / (rank.get(t, 9999) + 1) ** 0.85
        flt[t] = min(flt[t], 2 * est)
    print("largest by float:", " ".join(sorted(flt, key=lambda t: -flt[t])[:40]))
    rev = revenue(cik2t)

    # Taiwan names, checked against the official listing
    tw = []  # without the official listing to check names against, draw no links
    idx = ROOT / "data" / "index.json"
    if idx.exists():
        nm = {r[0]: r[1] for r in json.loads(idx.read_text())["rows"] if r[2] == "tw"}
        bad = [c for c, n, _ in TW if not nm.get(c, "").startswith(n.split("-")[0])]
        if bad:
            print("tw name check dropped:", bad)
        tw = [x for x in TW if x[0] not in bad]

    graph = json.loads((ROOT / "data" / "graph.json").read_text())
    mine = [c["code"] for c in graph["companies"] if c.get("market") == "us"]
    order = [t for t in mine if t in t2cik]
    big = sorted(flt, key=lambda t: -flt[t]) if flt else [r["ticker"].upper() for r in rows]
    seen_cik = {t2cik[t] for t in order}
    for t in big:
        if len(order) >= UNIVERSE:
            break
        c = t2cik.get(t)
        if c and c not in seen_cik:
            order.append(t); seen_cik.add(c)

    HIST.mkdir(parents=True, exist_ok=True)
    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    # check oldest-checked first so every company is revisited in turn
    order.sort(key=lambda t: (t not in mine, cache.get(str(t2cik[t]), {}).get("checked", "")))
    docs = 0
    f4 = json.loads(F4_CACHE.read_text()) if F4_CACHE.exists() else {}
    budget = [F4_MAX]
    for t in order:
        if time.time() - T0 > TIME_LIMIT or (docs >= MAX_DOCS and budget[0] <= 0):
            break
        cik = t2cik[t]
        ent = cache.get(str(cik), {})
        try:
            sub = getj(f"https://data.sec.gov/submissions/CIK{cik:010d}.json")
            f = latest_annual(cik, sub)
        except Exception as e:
            stats["errors"] += 1
            continue
        if sub.get("sic"):
            ent["sic"] = int(sub["sic"])
        if t in mine:
            ent["recent"] = recent_filings(cik, sub)  # SEC industry code, used to place the company in an industry
        try:
            ins = insider(cik, sub, f4, budget)
            if ins is not None:
                ent["ins"] = ins
        except Exception as e:
            stats["errors"] += 1
            print("insider", t, "failed:", str(e)[:100])
        if docs >= MAX_DOCS:
            ent["ticker"] = t
            cache[str(cik)] = ent
            continue
        ent["checked"] = time.strftime("%Y-%m-%d %H:%M", time.gmtime())
        ent["ticker"] = t
        if not f:
            ent["none"] = True
            cache[str(cik)] = ent
            continue
        if ent.get("acc") == f["acc"] and ent.get("v") == 3:
            cache[str(cik)] = ent
            continue
        nd = f["acc"].replace("-", "")
        url = f"https://www.sec.gov/Archives/edgar/data/{cik}/{nd}/{f['doc']}"
        try:
            ex = exhibit(cik, f["acc"], f["form"])
            subs = parse_subs(get(ex)) if ex else None
            body = get(url)
            hits = scan_mentions(text_of(body), tw)
        except Exception as e:
            stats["errors"] += 1
            print("annual report", t, "failed:", str(e)[:100])
            cache[str(cik)] = ent
            continue
        docs += 1
        ent.update({"acc": f["acc"], "form": f["form"], "date": f["date"], "url": url, "ex": ex, "subs": subs, "hits": hits, "v": 3})
        ent.pop("none", None)
        cache[str(cik)] = ent
    CACHE.write_text(json.dumps(cache, ensure_ascii=False, separators=(",", ":")))
    cut = time.strftime("%Y-%m-%d", time.gmtime(time.time() - (F4_DAYS + 10) * 86400))
    f4 = {a: r for a, r in f4.items() if r.get("d", "") >= cut}
    F4_CACHE.write_text(json.dumps(f4, ensure_ascii=False, separators=(",", ":")))

    subs, links, ins = {}, [], {}
    old_ins = time.strftime("%Y-%m-%d", time.gmtime(time.time() - 7 * 86400))
    for cik, e in cache.items():
        t = cik2t.get(int(cik)) or e.get("ticker")
        if t and e.get("ins") and e["ins"].get("upto", "") >= old_ins:  # a summary more than a week old is dropped
            ins[t] = e["ins"]
    for cik, e in cache.items():
        t = cik2t.get(int(cik)) or e.get("ticker")
        if not t or "acc" not in e:
            continue
        if e.get("subs"):
            subs[t] = {**e["subs"], "date": e["date"], "url": e["ex"], "form": e["form"]}
        for h in (e.get("hits", []) if e.get("v") == 3 else []):  # older reads used looser wording rules
            if h["code"] not in {c for c, _, _ in tw}:
                continue
            a, b = (t, h["code"]) if h["kind"] != "cust" else (h["code"], t)
            links.append({"a": a, "b": b, "type": "合作夥伴" if h["kind"] == "part" else "客戶", "label": label_of(h["kind"], h["quote"]), "quote": h["quote"],
                          "url": e["url"], "date": e["date"], "form": e["form"], "us": t})
    read = sum(1 for e in cache.values() if "acc" in e)
    sic = {(cik2t.get(int(c)) or e.get("ticker")): e["sic"] for c, e in cache.items() if e.get("sic") and (cik2t.get(int(c)) or e.get("ticker"))}
    filings = {e["ticker"]: e["recent"] for e in cache.values() if e.get("ticker") in mine and e.get("recent")}
    print("own results filings for", len(filings), "of", len(mine), "map companies; MRVL", filings.get("MRVL"))
    out = {"float": {t: round(v) for t, v in flt.items()}, "rev": rev, "subs": subs, "links": links, "ins": ins, "sic": sic, "filings": filings,
           "names": {t: names[t] for t in set(subs) | {l["us"] for l in links} | set(rev) if t in names},
           "tw_names": {c: n for c, n, _ in tw},
           "coverage": {"universe": len(order), "read": read},
           "note": "美國證管會 EDGAR 公開資料（年報、財報 XBRL）。"}
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")))
    print(f"edgar: read {docs} new annual reports this run, {read} in cache of {len(order)}; "
          f"{len(subs)} with subsidiaries, {len(links)} TW links; insider summaries {len(ins)} (form 4 read {F4_MAX - budget[0]}); requests {stats['requests']} errors {stats['errors']} "
          f"{time.time() - T0:.0f}s")


if __name__ == "__main__":
    main()
