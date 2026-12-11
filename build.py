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
                           "evidence": {"source": SRCN[src], "url": "", "date": d, "quote": lab}})
        linked.add(frozenset((a, b)))
        added += 1
    print("auto links", added, "companies", len(G["companies"]))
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
        G["links"].append({"a": a, "b": b, "label": l["label"], "type": l.get("type", "客戶"), "level": "filing", "auto": True, "cust": a,
                           "evidence": {"source": f"{un} {form}，美國證管會", "url": l["url"], "date": l["date"], "quote": l["quote"]}})
        linked.add(frozenset((a, b)))
        added += 1
    flt = US.get("float", {})
    keep = {c["code"] for c in G["companies"] if c.get("market") == "us"} | set(sorted(flt, key=lambda t: -flt[t])[:800])
    data["us"] = {"rev": {t: r for t, r in US.get("rev", {}).items() if t in keep},
                  "subs": {t: s for t, s in US.get("subs", {}).items() if t in keep}, "note": US.get("note", "")}
    print("us links", added, "rev", len(data["us"]["rev"]), "subs", len(data["us"]["subs"]), "coverage", US.get("coverage"))
mk = R / "data/market.json"  # market heat + environment (collector/market.py); optional
data["market"] = json.loads(mk.read_text()) if mk.exists() else None
mc = R / "data/macro.json"  # big-picture indicators (collector/macro.py); optional
data["macro"] = json.loads(mc.read_text()) if mc.exists() else None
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
for f in (R / "app/pwa").iterdir():  # home-screen app files
    if f.name == "sw.js":
        (R / "dist/sw.js").write_text(f.read_text().replace("/*BUILD*/dev", time.strftime("%Y%m%d%H%M%S")))
    else:
        shutil.copy(f, R / "dist" / f.name)
print("dist/index.html", len(html.encode()), "bytes")
