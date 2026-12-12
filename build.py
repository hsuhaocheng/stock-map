#!/usr/bin/env python3
"""Inline data/*.json into app/index.html -> dist/index.html (one file, works offline and as a claude.ai preview)."""
import json, os, re, shutil, time
from pathlib import Path
R = Path(__file__).resolve().parent
data = {k: json.loads((R / f"data/{f}").read_text()) for k, f in
        [("graph", "graph.json"), ("news", "news.json"), ("sources", "sources.json")]}
rel = R / "data/relations.json"  # official shareholding links between listed TW companies (collector/relations.py)
if rel.exists():
    RJ = json.loads(rel.read_text())
    G = data["graph"]
    have = {c["id"] for c in G["companies"]}
    linked = {frozenset((l["a"], l["b"])) for l in G["links"]}
    SRCN = {"t187ap02": "證交所／櫃買中心公開資料：持股逾 10% 大股東名單",
            "t187ap11": "證交所／櫃買中心公開資料：董監事持股餘額明細"}
    added = 0
    for l in RJ["links"]:
        a, b = l["a"], l["b"]
        if frozenset((a, b)) in linked:
            continue  # hand-checked link with a richer source wins
        for c in (a, b):
            if c not in have:
                nm = RJ["names"].get(c, c)
                G["companies"].append({"id": c, "code": c, "name": nm, "aliases": [nm], "what": "", "market": "tw", "auto": True})
                have.add(c)
        an, bn = RJ["names"].get(a, a), RJ["names"].get(b, b)
        pct = l.get("pct")
        if "big" in l["kind"]:
            lab = f"{an}持股逾 10%" + (f"（約 {pct:g}%）" if pct and pct >= 10 else "")
        else:
            lab = f"{an}為{bn}法人董事" + (f"，持股約 {pct:g}%" if pct else "")
        src = "t187ap02" if "big" in l["kind"] else "t187ap11"
        d = str(l.get("date") or "")
        if re.fullmatch(r"\d{7}", d):
            d = f"{int(d[:3]) + 1911}-{d[3:5]}-{d[5:]}"
        G["links"].append({"a": a, "b": b, "label": lab, "type": "持股", "level": "filing", "auto": True,
                           "evidence": {"source": SRCN[src], "url": "", "date": d, "period": f"申報資料（{d}）" if d else "", "quote": lab}})
        linked.add(frozenset((a, b)))
        added += 1
    print("auto links", added, "companies", len(G["companies"]))
mt = R / "data/material.json"  # counterparties named in TWSE material announcements (collector/material.py)
data["notice"] = None
if mt.exists():
    MT = json.loads(mt.read_text())
    data["notice"] = MT.get("latest")  # each company's latest notice and earnings-call notice, for its fact rows
    G = data["graph"]
    have = {c["id"] for c in G["companies"]}
    linked = {frozenset((l["a"], l["b"])) for l in G["links"]}
    added = 0
    for l in sorted(MT["links"], key=lambda l: l.get("date", ""), reverse=True):
        a, b = l["a"], l["b"]
        if frozenset((a, b)) in linked:
            continue
        for c in (a, b):
            if c not in have:
                nm = MT["names"].get(c, c)
                G["companies"].append({"id": c, "code": c, "name": nm, "aliases": [nm], "what": "", "market": "tw", "auto": True})
                have.add(c)
        an = MT["names"].get(a, a)
        lab = f"{l['type']}（{an}重大訊息" + (f"，{l['n']} 次" if l.get("n", 1) > 1 else "") + "）"
        G["links"].append({"a": a, "b": b, "label": lab, "type": l["type"], "level": "filing", "auto": True,
                           "evidence": {"source": "公開資訊觀測站重大訊息（證交所開放資料）", "url": "https://mops.twse.com.tw/",
                                        "date": l.get("date", ""), "period": f"{l.get('date', '')} 公告", "quote": l.get("quote", "")}})
        linked.add(frozenset((a, b)))
        added += 1
    print("material links", added, "of", len(MT["links"]))
SHARE = re.compile(r"(\d+(?:\.\d+)?)\s?%\s+of\s+(?:our\s+|its\s+|the\s+company'?s\s+)?(?:total\s+|net\s+|consolidated\s+)?(?:revenue|revenues|sales|net sales)", re.I)
us = R / "data/us.json"  # SEC EDGAR: US quarterly revenue heat, subsidiaries, TW companies named in US annual reports
US = json.loads(us.read_text()) if us.exists() else None
data["us"] = None
if US:
    G = data["graph"]
    have = {c["id"] for c in G["companies"]}
    linked = {frozenset((l["a"], l["b"])) for l in G["links"]}
    def clean(n):
        n = re.sub(r"\s*/[A-Z]{2,3}/?$", "", n.strip())
        n = n.title() if n.isupper() else n
        return re.sub(r",?\s+(Inc\.?|Corp\.?|Corporation|Ltd\.?|Co\.?|Plc|N\.V\.|S\.A\.|Holdings?)$", "", n, flags=re.I)
    added = 0
    for l in US.get("links", []):
        a, b = l["a"], l["b"]
        if frozenset((a, b)) in linked:
            continue
        t = l["us"]
        if t not in have:
            nm = clean(US["names"].get(t, t))
            G["companies"].append({"id": t, "code": t, "name": nm, "aliases": [nm, t], "what": "", "market": "us", "auto": True})
            have.add(t)
        tw = b if a == t else a
        if tw not in have:
            twn = US.get("tw_names", {}).get(tw)
            if not twn:
                continue
            G["companies"].append({"id": tw, "code": tw, "name": twn, "aliases": [twn], "what": "", "market": "tw", "auto": True})
            have.add(tw)
        un = next((c["name"] for c in G["companies"] if c["id"] == t), t)
        form = "年報（10-K）" if l.get("form") == "10-K" else "年報（20-F）"
        nl = {"a": a, "b": b, "label": l["label"], "type": l.get("type", "客戶"), "level": "filing", "auto": True, "cust": a,
              "evidence": {"source": f"{un} {form}，美國證管會", "url": l["url"], "date": l["date"], "period": f"會計年度（截至 {l['date']}）", "quote": l["quote"]}}
        m = SHARE.search(l["quote"] or "")
        if m and float(m.group(1)) <= 100:
            nl["share"] = float(m.group(1))
        G["links"].append(nl)
        linked.add(frozenset((a, b)))
        added += 1
    flt = US.get("float", {})
    keep = {c["code"] for c in G["companies"] if c.get("market") == "us"} | set(sorted(flt, key=lambda t: -flt[t])[:800])
    data["us"] = {"rev": {t: r for t, r in US.get("rev", {}).items() if t in keep},
                  "subs": {t: s for t, s in US.get("subs", {}).items() if t in keep},
                  "ins": {t: s for t, s in US.get("ins", {}).items() if t in keep},
                  "sic": US.get("sic", {}), "note": US.get("note", "")}
    print("us links", added, "rev", len(data["us"]["rev"]), "subs", len(data["us"]["subs"]), "coverage", US.get("coverage"))
# Each US company's own results filings (EDGAR), so its page has its own reports, not only its partners' news.
if US and US.get("filings") and data.get("news"):
    nm = {c["id"]: c["name"] for c in data["graph"]["companies"]}
    FORM = {"10-Q": "季報（10-Q）", "10-K": "年報（10-K）", "20-F": "年報（20-F）", "40-F": "年報（40-F）"}
    nf = 0
    for t, fl in US["filings"].items():
        if t not in nm:
            continue
        for f in fl:
            p = f.get("period") or ""
            per = f"截至 {int(p[:4])} 年 {int(p[5:7])} 月" if len(p) >= 7 else ""
            title = (f"{nm[t]}公布財報（8-K 業績新聞稿）" if f["form"] == "8-K"
                     else f"{nm[t]}{per}的{FORM.get(f['form'], f['form'])}")
            data["news"]["items"].append({"title": title, "url": f["url"], "time": f["date"],
                                          "source": "sec_filings", "type": "earnings", "companies": [t], "tags": [], "tier": 1,
                                          "excerpt": "公司向美國證管會申報的原始文件（英文）。" + ("業績新聞稿通常與法說會同一天發布。" if f["form"] == "8-K" else "")})
            nf += 1
    data["news"]["items"].sort(key=lambda x: x["time"], reverse=True)
    print("us own filings added to news", nf)
# News headlines about government action get a support/pressure mark, by the same word rules as the policy items.
import importlib.util
_sp = importlib.util.spec_from_file_location("policy", R / "collector/policy.py")
POL = importlib.util.module_from_spec(_sp); _sp.loader.exec_module(POL)
npol = 0
for it in data["news"].get("items", []):
    t = f'{it.get("title", "")} {it.get("excerpt", "")}'
    if POL.POLCTX.search(t):
        d = POL.direction(t)
        if d:
            it["pol"] = d; npol += 1
print("news with a policy mark", npol)
dj = R / "data/directors.json"  # shared directors between companies on the map (collector/directors.py); optional
data["directors"] = json.loads(dj.read_text()) if dj.exists() else None
FUND = R / "data/fund.json"  # fundamentals for the owner-only strategy tab (collector/fund.py); served as its own file, fetched on use
pf = R / "data/policy.json"  # official policy activity by industry (collector/policy.py); optional
data["policy"] = json.loads(pf.read_text()) if pf.exists() else None
if data["policy"]:
    print("policy items", len(data["policy"]["items"]), "lobby", len(data["policy"].get("lobby") or {}))
mk = R / "data/market.json"  # market heat + environment (collector/market.py); optional
data["market"] = json.loads(mk.read_text()) if mk.exists() else None
def industries():
    """Official 產業別 groups over every listed/OTC company's monthly revenue: color = median company heat
    (how broad the growth is), number = the industry's summed revenue growth (big companies weigh more)."""
    M = data["market"]
    if not M or not M.get("rev"):
        return None
    nm = {}
    ip = R / "data/index.json"
    if ip.exists():
        nm = {r[0]: r[1] for r in json.loads(ip.read_text())["rows"] if r[2] == "tw"}
    for c in data["graph"]["companies"]:
        if c.get("market") == "tw":
            nm.setdefault(c["code"], c["name"])
    grp = {}
    for c, r in M["rev"].items():
        if r.get("i"):
            grp.setdefault(r["i"], []).append((c, r))
    out = []
    for name, rs in grp.items():
        if len(rs) < 3:
            continue
        hs = sorted(r["h"] for _, r in rs if r.get("h") is not None)
        cur = prev = 0.0
        for _, r in rs:
            y = r.get("yoy")
            if y is None or y <= -95 or not r.get("rev"):
                continue
            cur += r["rev"]; prev += r["rev"] / (1 + y / 100)
        up = sum(1 for _, r in rs if (r.get("yoy") or 0) > 0)
        top = sorted(rs, key=lambda x: -(x[1].get("rev") or 0))[:5]
        out.append({"name": name, "n": len(rs), "h": hs[len(hs) // 2] if hs else None,
                    "yoy": round((cur / prev - 1) * 100, 1) if prev else None, "up": up,
                    "ym": max(r["ym"] for _, r in rs),
                    "top": [[c, nm.get(c, c), r.get("yoy"), r.get("h")] for c, r in top]})
    out.sort(key=lambda x: -(x["h"] if x["h"] is not None else -1))
    ind_of = {c: r["i"] for c, r in M["rev"].items() if r.get("i")}
    for c in data["graph"]["companies"]:
        if c.get("market") == "tw" and not c.get("what") and ind_of.get(c["code"]):
            c["what"] = ind_of[c["code"]]
    print("industries", len(out), [(x["name"], x["n"], x["h"], x["yoy"]) for x in out])
    return out


data["industry"] = industries()
mc = R / "data/macro.json"  # big-picture indicators (collector/macro.py); optional
data["macro"] = json.loads(mc.read_text()) if mc.exists() else None
# Market size for node size: log10 of US dollars x10. TW = official shares outstanding x latest close (collector/listing.py);
# US = public float reported to the SEC. Only relative size matters, so the fixed exchange rate in listing.py is fine.
import math
cap = {}
_ix = R / "data/index.json"
if _ix.exists():
    for r in json.loads(_ix.read_text())["rows"]:
        if r[2] == "tw" and r[3]:
            cap[r[0]] = round(math.log10(r[3]) * 10)
if US and US.get("float"):
    _fl = US["float"]
    _usg = {c["code"] for c in data["graph"]["companies"] if c.get("market") == "us"}
    for t in set(sorted(_fl, key=lambda t: -_fl[t])[:1500]) | (_usg & set(_fl)):
        if _fl[t] > 0:
            cap[t] = round(math.log10(_fl[t]) * 10)
data["cap"] = cap
print("market size for", len(cap), "stocks")
blob = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
# Optional account sync: the Firebase web config (public by design; Firestore rules protect the data) comes
# from the FIREBASE_CONFIG repository variable or data/firebase.json. Without it, sign-in stays hidden.
fbc = os.environ.get("FIREBASE_CONFIG", "").strip() or (
    (R / "data/firebase.json").read_text() if (R / "data/firebase.json").exists() else "")
fb = "null"
if fbc:
    # accepts JSON or the snippet the Firebase console shows (const firebaseConfig = { apiKey: "...", ... };)
    body = fbc[fbc.find("{"):fbc.rfind("}") + 1]
    body = re.sub(r'([{,]\s*)([A-Za-z_][A-Za-z0-9_]*)\s*:', r'\1"\2":', body)
    body = re.sub(r",\s*}", "}", body).replace("'", '"')
    cfg = json.loads(body)
    cfg = {k: cfg[k] for k in ("apiKey", "authDomain", "projectId", "appId", "messagingSenderId", "storageBucket") if k in cfg}
    fb = json.dumps(cfg).replace("</", "<\\/")
html = (R / "app/index.html").read_text().replace("/*DATA*/null", blob).replace("/*FB*/null", fb)
(R / "dist").mkdir(exist_ok=True)
(R / "dist/index.html").write_text(html)
# The same public data as a plain file, readable without signing in (no account or watchlist data is in it).
pub = {"about": "Stock Map public data: company relations with sources, news headlines, revenue heat, macro indicators. "
                "Sources and licences are listed under sources. Descriptive only, not investment advice.",
       "generated": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime()), **data}
(R / "dist/data.json").write_text(json.dumps(pub, ensure_ascii=False, separators=(",", ":")))
idx = R / "data/index.json"
if idx.exists():  # full-market search list, fetched by the page on first search
    ix = json.loads(idx.read_text())
    rows = ix["rows"]
    if US and US.get("float"):  # rank US stocks by public float reported to the SEC
        for r in rows:
            if r[2] == "us" and r[0] in US["float"]:
                r[3] = US["float"][r[0]]
        rows.sort(key=lambda r: -(r[3] or 0))
    (R / "dist/index.json").write_text(json.dumps(ix, ensure_ascii=False, separators=(",", ":")))
    # every stock code drawn in the graph is checked against the official listings
    off = {r[0]: r[1] for r in rows}
    sec = set(US["names"]) | set(US.get("float", {})) if US else set()
    bad = []
    for c in data["graph"]["companies"]:
        if c.get("auto") or not c.get("code"):
            continue
        if c["market"] == "tw" and (c["code"] not in off or not (off[c["code"]][:1] == c["name"][:1] or c["name"] in off[c["code"]] or off[c["code"]] in c["name"])):
            bad.append((c["code"], c["name"], off.get(c["code"])))
        if c["market"] == "us" and sec and c["code"] not in sec and c["code"] not in off:
            bad.append((c["code"], c["name"], "not in SEC list"))
    print("code check", "all ok" if not bad else bad)
if FUND.exists():
    # a few names printed in the run log, to check the strategy numbers by hand
    _f = json.loads(FUND.read_text())
    _tw = (_f.get("tw") or {}); _us = (_f.get("us") or {})
    _mk = (data.get("market") or {}).get("rev", {}) if isinstance(data.get("market"), dict) else {}
    print("fund sample", json.dumps({"cols": _tw.get("cols"), "years": _us.get("years"), "quarters": _us.get("quarters"),
        "tw": {c: [_tw.get("rows", {}).get(c), (_tw.get("px") or {}).get(c), _mk.get(c), ((data.get("market") or {}).get("val") or {}).get(c), data.get("cap", {}).get(c)] for c in ("2330", "2454", "2303", "2002", "2603", "1301", "3037", "2317", "2412", "5347", "6505", "2327", "2481", "2313", "5381", "3711", "2308", "2881", "1216", "2382")},
        "us": {t: _us.get("rows", {}).get(t) for t in ("NVDA", "MRVL", "AAPL", "MSFT", "INTC", "AMD", "MU", "KO")},
        "macro": ((data.get("macro") or {}).get("ind") or {}).get("ust10")}, ensure_ascii=False))
    _M = data.get("market") or {}
    print("val all", json.dumps({c: [v, (_M.get("rev") or {}).get(c, {}).get("i"), data.get("cap", {}).get(c)] for c, v in (_M.get("val") or {}).items()}, ensure_ascii=False, separators=(",", ":")))
    shutil.copy(FUND, R / "dist/fund.json")
    print("dist/fund.json", FUND.stat().st_size, "bytes")
for f in (R / "app/pwa").iterdir():  # home-screen app files
    if f.name == "sw.js":
        (R / "dist/sw.js").write_text(f.read_text().replace("/*BUILD*/dev", time.strftime("%Y%m%d%H%M%S")))
    else:
        shutil.copy(f, R / "dist" / f.name)
print("dist/index.html", len(html.encode()), "bytes")
