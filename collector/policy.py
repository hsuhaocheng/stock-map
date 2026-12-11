#!/usr/bin/env python3
"""Political force on industries: is current official action supporting or pressuring them?

Only official records are read, and every item keeps its link:
  - US Federal Register API (no key; public domain): rules, proposed rules, notices and presidential documents
    from trade, export-control, chip-incentive and securities agencies.
  - US Senate/House Lobbying Disclosure (LDA.gov REST API, anonymous): which issues each company lobbies on.
    Terms ask that the access date is cited and that the Senate Office of Public Records cannot vouch for
    data or analyses derived from the data; both are shown on the page.
  - Taiwan Executive Yuan Gazette (行政院公報) daily XML, government open data (OGDL-Taiwan-1.0).
  - Taiwan Legislative Yuan bill proposals (立法院 法律提案 API; reuse allowed with attribution).

Each item is labelled support (+1), pressure (-1) or neutral (0) by simple word rules, and tagged with the
industries it names. Unclear items stay neutral. This is a description of official activity, not a judgement
of any party and not investment advice. Writes data/policy.json; keeps history in history/policy/.
"""
import json, os, re, sys, time, urllib.parse, urllib.request, xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

R = Path(__file__).resolve().parent.parent
HIST = R / "history" / "policy"
OUT = R / "data" / "policy.json"
UA = "stock-map/0.1 (personal, non-commercial)"
TW = timezone(timedelta(hours=8))
NOW = datetime.now(TW)
DAYS = 30

# Topics: words that name an industry, and where that industry lives in each market.
# tw = official TWSE/TPEx 產業別 names; sic = US SEC industry codes (ranges); us = tickers named directly.
TOPICS = {
    "半導體": {"kw": r"semiconductor|integrated circuit|\bchips?\b|wafer|lithograph|\bGPUs?\b|advanced computing|artificial intelligence|\bAI\b|半導體|晶片|積體電路|晶圓|人工智慧",
             "tw": ["半導體業"], "sic": [[3674, 3674]], "us": ["NVDA", "AMD", "AVGO", "MRVL", "QCOM", "LRCX", "INTC", "MU", "AMAT", "KLAC", "TSM", "ASML", "ARM"]},
    "電子與電腦": {"kw": r"electronic|computer|server|data cent(er|re)|printed circuit|telecommunication|smartphone|電子|伺服器|資料中心|電腦|通訊設備|電信|手機",
              "tw": ["電子零組件業", "電腦及週邊設備業", "通信網路業", "光電業", "其他電子業", "電子通路業", "資訊服務業"],
              "sic": [[3570, 3579], [3661, 3669], [3670, 3673], [3675, 3679], [7370, 7379]], "us": ["AAPL", "DELL", "HPQ", "SMCI", "MSFT", "GOOGL", "AMZN"]},
    "加密資產": {"kw": r"crypto|digital asset|stablecoin|bitcoin|blockchain|虛擬資產|加密|穩定幣|區塊鏈",
             "tw": [], "sic": [], "us": ["COIN", "CLSK", "HIVE", "RIOT", "MARA", "MSTR"]},
    "汽車": {"kw": r"electric vehicle|automobile|motor vehicle|auto parts|passenger vehicle|電動車|汽車",
           "tw": ["汽車工業"], "sic": [[3711, 3716]], "us": ["TSLA", "RACE", "GM", "F"]},
    "能源電力": {"kw": r"electricity|power grid|solar|wind energy|offshore wind|crude oil|natural gas|nuclear|renewable|能源|電力|電價|太陽能|風電|離岸風|核能|天然氣|綠電|再生能源",
             "tw": ["油電燃氣業", "綠能環保"], "sic": [[4911, 4991], [1311, 1389], [2911, 2911]], "us": []},
    "生技醫藥": {"kw": r"pharmaceutical|\bdrugs?\b|medical device|biologic|vaccine|藥品|醫療器材|生技|疫苗|藥物",
             "tw": ["生技醫療業"], "sic": [[2833, 2836], [3841, 3845]], "us": []},
    "鋼鐵原料": {"kw": r"\bsteel\b|alumin(um|ium)|copper|critical mineral|rare earth|鋼鐵|鋼品|鋁|銅|稀土|關鍵礦",
             "tw": ["鋼鐵工業"], "sic": [[3310, 3399], [1000, 1099]], "us": []},
    "航運": {"kw": r"shipping|vessel|maritime|port fee|shipbuild|航運|港口|船舶|造船",
           "tw": ["航運業"], "sic": [[4400, 4499]], "us": []},
}
# Direction words. Easing words are checked first, so "removal from the Entity List" reads as support.
EASE = re.compile(r"removal of .{0,60}from|removed from|exclusions?\b|exemptions?\b|tariff relief|preferential tariff|suspen(d|sion of) (the )?(tariff|duties|duty)|"
                  r"lift(s|ed|ing)? (the )?(restriction|sanction|tariff)|rescission of|解除|豁免|放寬|暫停課徵|免徵|延後課徵", re.I)
PRESS = re.compile(r"export control|smuggl|adversar|national security|loophole|export administration regulations|remote access|license requirement|tighten|crack ?down|counterintelligence|entity list|收緊|緊縮|嚴管|反情報|restrict|prohibit|\bban\b|sanction|tariff|section 232|section 301|duty|duties|antidumping|anti-dumping|"
                   r"countervailing|investigation|penalt|outbound investment|管制|限制|禁止|制裁|加徵|課徵|反傾銷|平衡稅|調查|罰鍰|處罰|裁罰|關稅", re.I)
HELP = re.compile(r"\bgrants?\b|award|incentive|subsid|tax credit|funding opportunit|loan guarantee|補助|獎勵|優惠|抵減|減免|補貼|投資抵減|推動|扶植|發展條例|創新條例", re.I)


# A news headline counts as political only when it names a government actor or a government action.
POLCTX = re.compile(r"政府|國會|議員|立委|立法院|行政院|經濟部|商務部|財政部|白宮|總統|法案|聽證|政策|行政命令|關稅|出口管制|制裁|補助|禁令|"
                    r"Congress|Senate|House committee|lawmaker|senator|White House|Commerce Department|Treasury|tariff|export control|sanction|"
                    r"subsid|regulator|executive order|hearing|legislation|\bbill\b", re.I)
# Short Chinese names for what an official item does, first match wins.
WHAT = [(r"export control|export administration|remote access|出口管制", "出口管制"), (r"entity list|實體清單", "實體清單"), (r"outbound investment|對外投資", "對外投資限制"),
        (r"section 232|232", "232 調查"), (r"section 301|301", "301 調查"), (r"antidumping|anti-dumping|反傾銷", "反傾銷"),
        (r"countervailing|平衡稅", "平衡稅"), (r"tariff|duty|duties|關稅", "關稅"), (r"sanction|制裁", "制裁"),
        (r"exclusion|exempt|豁免|排除", "豁免"), (r"tax credit|抵減|租稅", "租稅優惠"), (r"CHIPS|grant|award|incentive|subsid|補助|獎勵|補貼", "補助"),
        (r"stablecoin|穩定幣", "穩定幣規範"), (r"digital asset|crypto|虛擬資產|加密", "加密資產規範"), (r"electricity|電價|電力", "電力政策"),
        (r"investigation|調查", "調查"), (r"條例", "條例修法"), (r"法|rule|regulation", "法規")]
FR_WHO = {"industry-and-security-bureau": "美國商務部工業安全局", "trade-representative-office-of-united-states": "美國貿易代表署",
          "international-trade-administration": "美國商務部國際貿易局", "national-institute-of-standards-and-technology": "美國國家標準技術研究院",
          "securities-and-exchange-commission": "美國證管會", "foreign-assets-control-office": "美國財政部外國資產管制辦公室",
          "investment-security-office": "美國財政部投資安全辦公室", "commerce-department": "美國商務部", "executive-office-of-the-president": "美國總統"}


def what_of(text):
    return next((w for p, w in WHAT if re.search(p, text, re.I)), "其他")


def get(url, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json,application/xml,text/xml,*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def topics_of(text):
    return [k for k, t in TOPICS.items() if re.search(t["kw"], text, re.I)]


def direction(text, head=None):
    if EASE.search(head if head is not None else text):
        return 1
    if PRESS.search(text):
        return -1
    if HELP.search(text):
        return 1
    return 0


CO = []  # (ticker, compiled name pattern) for US companies on the map, filled in main()


def co_of(text):
    return [t for t, rx in CO if rx.search(text)]


# Congress titles are broad, so words that mostly mean something else there are left out of the industry match.
CG_LOOSE = re.compile(r"artificial intelligence|\bAI\b|electronic(ally)?\b|computer (crime|fraud|abuse)|veterans?|health record", re.I)


def item(src, date, title, url, who, kind, text, weight, extra=None, head=None):
    tp, cos = topics_of(CG_LOOSE.sub(" ", text) if src in ("congress", "hearing") else text), co_of(text)
    if not tp and not cos:
        return None
    it = {"src": src, "date": date, "title": title[:160], "url": url, "who": who, "kind": kind, "dir": direction(text, head), "topics": tp, "cos": cos, "w": weight,
          "what": what_of(text)}
    if extra:
        it.update(extra)
    return it


# ---------- US Federal Register ----------
FR = "https://www.federalregister.gov/api/v1"
FR_AGENCIES = ["industry and security", "trade representative", "international trade administration", "standards and technology",
               "securities and exchange", "investment security"]
OTHER_LAND = re.compile(r"Brazil|India|Vietnam|Mexico|Canada|Korea|Japan|Indonesia|Thailand|Malaysia|Turkey|T[üu]rkiye|Nicaragua|European Union|Argentina|"
                        r"South Africa|Oman|Philippines|Cambodia|Russia|Germany|Italy|Spain|France|Netherlands|Ukraine|Egypt|Pakistan", re.I)
FR_KIND = {"Rule": ("規則", 2), "Proposed Rule": ("草案", 1), "Notice": ("公告", 1), "Presidential Document": ("總統文件", 2)}


def fr_docs():
    names = json.loads(get(f"{FR}/agencies.json"))
    slugs = sorted({a["slug"] for a in names if any(k in a["name"].lower() for k in FR_AGENCIES)})
    print("fr agencies", slugs, file=sys.stderr)
    since = (NOW - timedelta(days=DAYS)).strftime("%Y-%m-%d")
    fields = ["title", "type", "abstract", "publication_date", "html_url", "agencies", "action", "document_number"]
    q = [("per_page", "1000"), ("order", "newest"), ("conditions[publication_date][gte]", since)] + [("fields[]", f) for f in fields]
    out = []
    for qs in ([("conditions[agencies][]", s) for s in slugs], [("conditions[type][]", "PRESDOCU")]):
        d = json.loads(get(f"{FR}/documents.json?" + urllib.parse.urlencode(q + qs)))
        print("fr count", d.get("count"), "got", len(d.get("results") or []), file=sys.stderr)
        out += d.get("results") or []
    items, seen = [], set()
    for d in out:
        if d.get("document_number") in seen:
            continue
        seen.add(d.get("document_number"))
        title = d.get("title") or ""
        text = f"{title} {d.get('action') or ''} {d.get('abstract') or ''}"
        # Antidumping and countervailing notices name one product and one country: keep only those about Taiwan.
        if re.search(r"antidumping|anti-dumping|countervailing", title, re.I) and "taiwan" not in title.lower():
            continue
        if re.search(r"foreign-trade zone|\bFTZ\b|sunshine act|privacy act|information collection|paperwork reduction|meeting|binational panel", title, re.I):
            continue  # routine administrative notices
        if OTHER_LAND.search(title) and not re.search(r"taiwan|china|chinese", title, re.I):
            continue  # a trade action about another country only
        kind, w = FR_KIND.get(d.get("type"), ("公告", 1))
        ags = d.get("agencies") or []
        who = next((FR_WHO[a["slug"]] for a in sorted(ags, key=lambda a: a.get("slug") == "commerce-department") if a.get("slug") in FR_WHO), None) or ("美國總統" if d.get("type") == "Presidential Document" else
               "、".join(a.get("name", "") for a in ags if a.get("name"))[:80])
        it = item("fr", d.get("publication_date", ""), title, d.get("html_url", ""), who, kind, text, w, head=f"{title} {d.get('action') or ''}")
        if it and any(a.get("slug") == "securities-and-exchange-commission" for a in ags) and it["topics"] != ["加密資產"]:
            it = None if "加密資產" not in it["topics"] else {**it, "topics": ["加密資產"]}  # SEC: only crypto rules matter here
        if it:
            items.append(it)
    return items


# ---------- US lobbying disclosures ----------
LDA = ["https://lda.gov/api/v1", "https://lda.senate.gov/api/v1"]
LDA_ISSUE = {"TRD": "貿易", "TAX": "稅務", "SCI": "科技研究", "CPI": "電腦與資訊", "TEC": "電信", "DEF": "國防", "HOM": "國土安全",
             "ENG": "能源", "FIN": "金融", "BAN": "銀行", "CSP": "消費者保護", "IMM": "移民", "LBR": "勞工", "MAN": "製造業",
             "AUT": "汽車", "TRA": "運輸", "ENV": "環境", "FOR": "外交", "BUD": "預算", "GOV": "政府", "CPT": "智慧財產", "HCR": "醫療", "PHA": "藥品"}


PERIOD = {"first_quarter": "第 1 季", "second_quarter": "第 2 季", "third_quarter": "第 3 季", "fourth_quarter": "第 4 季",
          "mid_year": "上半年", "year_end": "下半年"}


def lda(clients):
    out, base = {}, None
    year = NOW.year
    for t, name in clients:
        rows = None
        for b in ([base] if base else LDA):
            try:
                url = f"{b}/filings/?" + urllib.parse.urlencode({"client_name": name, "filing_year": year, "page_size": 25, "ordering": "-dt_posted"})
                rows = json.loads(get(url, 40)).get("results") or []
                base = b
                break
            except Exception as e:
                print("lda", b, name, "failed:", str(e)[:100], file=sys.stderr)
        time.sleep(4.5)  # anonymous limit is 15 requests a minute
        if not rows:
            continue
        first = name.split()[0].lower()
        rows = [r for r in rows if first in ((r.get("client") or {}).get("name") or "").lower()]
        if not rows:
            continue
        r0 = rows[0]
        issues, bills = {}, set()
        for r in rows:
            if r.get("filing_period") != r0.get("filing_period") or r.get("filing_year") != r0.get("filing_year"):
                continue
            for a in r.get("lobbying_activities") or []:
                c = a.get("general_issue_code") or ""
                issues[c] = issues.get(c, 0) + 1
                for m in re.finditer(r"\b(H\.\s?R\.|S\.)\s?(\d{1,5})\b", a.get("description") or ""):
                    bills.add(f"{m.group(1).replace(' ', '')} {m.group(2)}")
        out[t] = {"year": r0.get("filing_year"), "period": PERIOD.get(r0.get("filing_period"), r0.get("filing_period_display") or ""),
                  "posted": (r0.get("dt_posted") or "")[:10], "issues": [LDA_ISSUE.get(c, c) for c, _ in sorted(issues.items(), key=lambda x: -x[1])][:4],
                  "bills": sorted(bills)[:4], "url": r0.get("filing_document_url") or "", "n": len(rows)}
    print("lda clients", len(clients), "with filings", len(out), "base", base, file=sys.stderr)
    return out, base


# ---------- Taiwan Executive Yuan Gazette ----------
TW_GOV = re.compile(r"經濟部|國際貿易署|產業發展署|能源署|財政部|關務署|金融監督管理委員會|國家科學及技術委員會|數位發展部|行政院|國家發展委員會|國家金融安全")


def gazette():
    raw = get("https://gazette.nat.gov.tw/egFront/OpenData/downloadXML.jsp", 90)
    root = ET.fromstring(raw)
    recs = [r for r in root.iter() if r.find("Title") is not None]
    print("gazette records", len(recs), "tags", [c.tag for c in recs[0]][:12] if recs else None, file=sys.stderr)
    items = []
    for r in recs:
        g = lambda k: (r.findtext(k) or "").strip()
        gov = g("PubGovName")
        if not TW_GOV.search(gov):
            continue
        title = re.sub(r"\s+", "", g("Title"))
        text = f"{title} {g('Keyword')} {g('Explain')[:300]}"
        d = g("Date_Published")
        m = re.search(r"(\d{2,3})\D+(\d{1,2})\D+(\d{1,2})", d)
        d = f"{int(m.group(1)) + 1911}-{int(m.group(2)):02d}-{int(m.group(3)):02d}" if m and int(m.group(1)) < 1000 else d.replace("/", "-")[:10]
        url = g("PreviewStageURL") or (f"https://gazette.nat.gov.tw/egFront/detail.do?metaid={g('MetaId')}" if g("MetaId") else "")
        it = item("tw_gazette", d, title, url, gov.split(";")[0].split("、")[0], g("Doc_Style_SName") or "公報", text, 1, head=title)
        if it:
            items.append(it)
    return items


# ---------- Taiwan Legislative Yuan bill proposals ----------
def roc(d):
    return f"{d.year - 1911}{d:%m%d}"


def ly_term_new():
    """New bill proposals of the current Legislative Yuan term, dated by the day this site first saw them."""
    term = (NOW.year - 2024) // 4 + 11  # the 11th term started in February 2024
    url = f"https://data.ly.gov.tw/odw/ID20Action.action?term={term:02d}&sessionPeriod=&sessionTimes=&meetingTimes=&billName=&billOrg=&billProposer=&billCosignatory=&fileType=json"
    raw = get(url, 150).decode("utf-8-sig", "replace")
    rows = (json.loads(raw) or {}).get("dataList") or []
    SF = HIST / "ly_seen.json"
    first = not SF.exists()
    seen = set(json.loads(SF.read_text())) if SF.exists() else set()
    today = NOW.strftime("%Y-%m-%d")
    new = []
    for r in rows:
        k = r.get("billNo") or r.get("billName")
        if not k or k in seen:
            continue
        seen.add(k)
        if not first:  # on the very first read every bill is old news, so nothing is dated today
            new.append({**r, "date": today, "billProposer": r.get("billProposer") or r.get("billOrg") or ""})
    SF.write_text(json.dumps(sorted(seen), ensure_ascii=False))
    print("ly term", term, "rows", len(rows), "new", len(new), "first read" if first else "", file=sys.stderr)
    return new


def ly_bills():
    url = f"https://www.ly.gov.tw/WebAPI/LegislativeBill.aspx?from={roc(NOW - timedelta(days=DAYS))}&to={roc(NOW)}&mode=json"
    raw = get(url, 90).decode("utf-8-sig", "replace")
    data = json.loads(raw)
    if not data:  # this API can return nothing; the open-data platform's bill list for the current term is the fallback
        data = ly_term_new()
    rows = data if isinstance(data, list) else next((v for v in data.values() if isinstance(v, list)), [])
    if not rows:
        print("ly raw", raw[:400], file=sys.stderr)
    print("ly rows", len(rows), "keys", list(rows[0])[:12] if rows else None, file=sys.stderr)
    items = []
    for r in rows:
        k = lambda *names: next((str(r[n]).strip() for n in names if r.get(n)), "")
        title = k("billName", "提案名稱", "議案名稱", "title")
        who = k("billProposer", "主提案", "提案人", "proposer")
        d = k("date", "提案日期")
        if re.fullmatch(r"\d{7}", d):
            d = f"{int(d[:3]) + 1911}-{d[3:5]}-{d[5:]}"
        it = item("ly", d, title, k("pdfUrl", "docUrl") or "https://www.ly.gov.tw/Pages/List.aspx?nodeid=153", who[:60], "法律提案", title, 0.5,
                  {"cosign": k("billCosignatory", "連署提案", "連署人")[:120]})
        if it:
            items.append(it)
    return items


# ---------- US Congress (congress.gov API; key kept in the repository secret CONGRESS_KEY, sent as a header, never printed) ----------
CG = "https://api.congress.gov/v3"
PARTY = {"R": "共和黨", "D": "民主黨", "I": "無黨籍", "ID": "無黨籍"}
BILL_ZH = {"HR": "眾議院法案", "S": "參議院法案", "HRES": "眾議院決議案", "SRES": "參議院決議案", "HJRES": "眾議院聯合決議案",
           "SJRES": "參議院聯合決議案", "HCONRES": "眾議院共同決議案", "SCONRES": "參議院共同決議案"}
CG_CALLS = [0]
COMMITTEE_ZH = [("Chinese Communist Party", "美中戰略競爭特別委員會"), ("Strategic Competition", "美中戰略競爭特別委員會"),
                ("Energy and Commerce", "能源與商業委員會"), ("Commerce, Science", "商業科學運輸委員會"), ("Foreign Affairs", "外交委員會"),
                ("Foreign Relations", "外交關係委員會"), ("Financial Services", "金融服務委員會"), ("Banking", "銀行委員會"),
                ("Armed Services", "軍事委員會"), ("Homeland Security", "國土安全委員會"), ("Ways and Means", "籌款委員會"),
                ("Finance", "財政委員會"), ("Judiciary", "司法委員會"), ("Intelligence", "情報委員會"), ("Appropriations", "撥款委員會"),
                ("Science", "科學委員會"), ("Agriculture", "農業委員會"), ("Small Business", "小企業委員會"), ("Oversight", "監督委員會"),
                ("Budget", "預算委員會"), ("Energy and Natural Resources", "能源與天然資源委員會"), ("Health, Education", "衛生教育勞工委員會")]


def committee_zh(name):
    house = "參議院" if "senate" in name.lower() else "眾議院" if "house" in name.lower() else ""
    return next((house + zh for en, zh in COMMITTEE_ZH if en.lower() in name.lower()), "美國國會委員會")


def cget(path, **q):
    key = os.environ.get("CONGRESS_KEY", "").strip()
    if not key:
        raise RuntimeError("CONGRESS_KEY not set")
    q["format"] = "json"
    path = re.sub(r"^https://api\.congress\.gov/v3", "", path).split("?")[0]
    req = urllib.request.Request(f"{CG}{path}?{urllib.parse.urlencode(q)}", headers={"User-Agent": UA, "X-Api-Key": key, "Accept": "application/json"})
    CG_CALLS[0] += 1
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())


def congress_bills():
    since = (NOW - timedelta(days=DAYS)).strftime("%Y-%m-%dT00:00:00Z")
    cut = (NOW - timedelta(days=DAYS)).strftime("%Y-%m-%d")
    bills, off = [], 0
    while off < 1500:
        b = cget("/bill", fromDateTime=since, sort="updateDate desc", limit=250, offset=off).get("bills") or []
        bills += b
        if len(b) < 250:
            break
        off += 250
    items, looked = [], 0
    for b in bills:
        title = b.get("title") or ""
        la = b.get("latestAction") or {}
        date = (la.get("actionDate") or "")[:10]
        if not date or date < cut or not (topics_of(title) or co_of(title)) or looked >= 120:
            continue
        looked += 1
        c, t, n = b.get("congress"), (b.get("type") or "").lower(), b.get("number")
        try:
            det = cget(f"/bill/{c}/{t}/{n}").get("bill") or {}
            sp = det.get("sponsors") or []
            parties = {x.get("party") for x in sp}
            if (det.get("cosponsors") or {}).get("count"):
                parties |= {x.get("party") for x in cget(f"/bill/{c}/{t}/{n}/cosponsors", limit=250).get("cosponsors") or []}
        except Exception as e:
            print("congress bill detail failed:", str(e)[:80], file=sys.stderr)
            continue
        lead = PARTY.get(sp[0].get("party"), "") if sp else ""
        both = {"R", "D"} <= parties
        side = "兩黨都有議員支持" if both else (f"只有{lead}議員" if lead else "")
        it = item("congress", date, title, det.get("legislationUrl") or "", f"{lead}議員提出" if lead else "美國國會",
                  BILL_ZH.get(t.upper(), "法案"), f"{title} {la.get('text') or ''}", 0.5,
                  {"party": lead, "both": both, "side": side}, head=title)
        if it:
            items.append(it)
    print("congress bills updated", len(bills), "looked at", looked, "kept", len(items), file=sys.stderr)
    return items


def congress_hearings():
    since = (NOW - timedelta(days=DAYS)).strftime("%Y-%m-%dT00:00:00Z")
    ms = cget("/committee-meeting", fromDateTime=since, limit=250).get("committeeMeetings") or []
    items, types = [], {}
    for m in ms[:150]:
        try:
            d = cget(m.get("url") or "").get("committeeMeeting") or {}
        except Exception as e:
            print("congress meeting detail failed:", str(e)[:80], file=sys.stderr)
            continue
        types[d.get("type")] = types.get(d.get("type"), 0) + 1
        ty = (d.get("type") or "").lower()
        if "hearing" not in ty or "closed" in ty or (d.get("meetingStatus") or "").lower() in ("canceled", "cancelled", "postponed"):
            continue
        title = re.sub(r"\s+", " ", d.get("title") or "").strip()
        docs = [x.get("url") for x in (d.get("meetingDocuments") or []) + (d.get("videos") or []) if x.get("url")]
        c0 = (d.get("committees") or [{}])[0]
        com = committee_zh(f"{c0.get('chamber') or d.get('chamber') or ''} {c0.get('name') or ''}")
        it = item("hearing", (d.get("date") or "")[:10], title, docs[0] if docs else "", com, "聽證會", title, 0.5, head=title)
        if it:  # a hearing is questioning, not an action, and its titles list many bill numbers, so it stays neutral
            it["dir"], it["what"] = 0, "其他"
            items.append(it)
    print("congress meetings", len(ms), "types", types, "hearings kept", len(items), file=sys.stderr)
    return items


def safe(f, *a):
    try:
        return f(*a)
    except Exception as e:
        print("FAIL", f.__name__, str(e)[:200], file=sys.stderr)
        return None


def main():
    HIST.mkdir(parents=True, exist_ok=True)
    HF = HIST / "items.json"
    hist = json.loads(HF.read_text()) if HF.exists() else []
    g = json.loads((R / "data/graph.json").read_text())
    ix = R / "data/index.json"  # the search list has the SEC's English names (collector/listing.py runs first)
    en = {r[0]: r[1] for r in json.loads(ix.read_text())["rows"] if r[2] == "us"} if ix.exists() else {}
    names = {}
    for c in g["companies"]:
        if c.get("market") == "us" and c.get("code"):
            n = en.get(c["code"]) or (c["name"] if c["name"].isascii() else None)
            if n:
                names[c["code"]] = re.sub(r"\b(Inc|Corp|Corporation|Co|Ltd|Plc|N\.?V|Holdings?|Technology|Technologies|Platforms)\b\.?,?", "", n).strip(" ,.")
    for t, n in names.items():
        ws = n.split()
        w = " ".join(ws[:2]) if len(ws) > 1 else n  # two words ("Super Micro", "Applied Materials") are specific enough
        if len(w) < 4:
            continue
        CO.append((t, re.compile(rf"\b{re.escape(w)}\b", re.I)))
    fresh = []
    for f in (fr_docs, gazette, ly_bills, congress_bills, congress_hearings):
        r = safe(f)
        if r is not None:
            fresh += r
            if f in (fr_docs, congress_bills, congress_hearings):  # read in full for the whole window each run, so old copies are replaced
                src = {fr_docs: "fr", congress_bills: "congress", congress_hearings: "hearing"}[f]
                hist = [x for x in hist if x["src"] != src]
            print(f.__name__, "items", len(r), "dirs", {d: sum(1 for x in r if x["dir"] == d) for d in (1, 0, -1)}, file=sys.stderr)
            for x in r[:4]:
                print("  ", x["date"], x["dir"], x["topics"], x["title"][:90], file=sys.stderr)
    key = lambda x: (x["src"], x["date"], x["title"])
    have = {key(x) for x in hist}
    hist += [x for x in fresh if key(x) not in have]
    cut = (NOW - timedelta(days=DAYS)).strftime("%Y-%m-%d")
    hist = sorted([x for x in hist if re.match(r"\d{4}-\d\d-\d\d", x.get("date", "")) and x["date"] >= cut], key=lambda x: x["date"], reverse=True)
    HF.write_text(json.dumps(hist, ensure_ascii=False, separators=(",", ":")))

    score = {}
    for x in hist:
        for t in x["topics"]:
            s = score.setdefault(t, {"s": 0.0, "up": 0, "down": 0})
            s["s"] = round(s["s"] + x["dir"] * x["w"], 1)
            if x["dir"]:
                s["up" if x["dir"] > 0 else "down"] += 1

    co_score = {}
    for x in hist:
        for t in x.get("cos") or []:
            s = co_score.setdefault(t, {"s": 0.0, "up": 0, "down": 0})
            s["s"] = round(s["s"] + x["dir"] * x["w"], 1)
            if x["dir"]:
                s["up" if x["dir"] > 0 else "down"] += 1
    prev = json.loads(OUT.read_text()) if OUT.exists() else {}
    lob, base = safe(lda, sorted(names.items())) or (None, None)
    out = {"generated": NOW.isoformat(timespec="minutes"), "days": DAYS,
           "topics": {k: {"tw": t["tw"], "sic": t["sic"], "us": t["us"]} for k, t in TOPICS.items()},
           "score": score, "co_score": co_score, "items": hist[:300],
           "lobby": lob if lob else prev.get("lobby", {}), "lobby_checked": NOW.strftime("%Y-%m-%d") if lob else prev.get("lobby_checked"),
           "note": "只整理官方紀錄：美國聯邦公報、美國國會法案與聽證會（congress.gov）、國會遊說申報（LDA.gov）、行政院公報、立法院法律提案。正面、負面由簡單字詞規則判斷，"
                   "不確定的列為中性；不評論政黨，也不是買賣建議。"
                   "遊說資料取自 LDA.gov，美國參議院公共紀錄辦公室無法擔保下載後的資料或據此所做的分析。"}
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")))
    print("policy items", len(hist), "score", score, "company", co_score, "congress calls", CG_CALLS[0], file=sys.stderr)
    for x in hist:
        if x["dir"]:
            print("  scored", x["src"], x["date"], x["dir"], x["topics"], x.get("cos"), x["what"], x["who"][:20], x.get("side", ""), x["title"][:100], file=sys.stderr)
    print("lobby", {t: (v["period"], v["issues"]) for t, v in (lob or {}).items()}, file=sys.stderr)


if __name__ == "__main__":
    main()
