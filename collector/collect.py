#!/usr/bin/env python3
"""Collect news for the app from the source registry and write data/news.json.

Usage:
  python3 collect.py                 # fetch live sources listed in data/sources.json
  python3 collect.py --fixtures DIR  # read saved copies instead (for testing / offline)

Only the Python standard library is used, so it runs anywhere (e.g. a free
GitHub Actions schedule). What it keeps from each source: headline, link,
time, source name, and the short summary the feed itself publishes (cut to
EXCERPT_MAX characters). Never the article body.
"""
import argparse, html, json, re, sys, urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TPE = timezone(timedelta(hours=8))
UA = "mom-stock-app/0.1 (personal, non-commercial news reader)"

# Headline words that usually mean hype rather than news. Items are kept but tagged,
# so the app can push them down or hide them.
HYPE = ["驚人", "飆", "狂", "爆", "噴發", "千萬別", "必看", "大補丸", "翻倍", "鐵口", "老先覺",
        "這檔", "這3檔", "這5檔", "可賺多少", "變6萬", "狠甩", "!", "！？", "？！"]

EXCERPT_MAX = 160  # characters of the feed's own summary to keep

# Price-only quick quotes ("X ADR 18日上漲… 折台股…"): tagged, not removed.
TICK = [re.compile(r"ADR\s*\d{1,2}日(上漲|下跌|收)"), re.compile(r"(漲幅|跌幅)\s*\d+(\.\d+)?%"),
        re.compile(r"折台股\s*\d"), re.compile(r"(開盤|收盤)(報|價)\s*\d")]


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def parse_rss(raw, src):
    out = []
    root = ET.fromstring(raw)
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        link = html.unescape((it.findtext("link") or "").strip())
        pub = it.findtext("pubDate")
        try:
            t = parsedate_to_datetime(pub).astimezone(TPE).isoformat() if pub else ""
        except Exception:
            t = ""
        desc = re.sub(r"<[^>]+>", "", it.findtext("description") or "")
        desc = re.sub(r"\s+", " ", html.unescape(desc)).strip()
        if src.get("no_excerpt"):
            desc = ""
        if len(desc) > EXCERPT_MAX:
            desc = desc[:EXCERPT_MAX].rstrip() + "…"
        if link.startswith("http://"):
            link = "https://" + link[7:]
        if title and link.startswith("https://"):
            out.append({"title": title, "url": link, "time": t, "source": src["id"], "excerpt": desc})
    return out


def roc_to_iso(d, t=""):
    # 1151210 -> 2026-12-10 ; 173903 -> 17:39
    try:
        y, m, dd = int(d[:-4]) + 1911, int(d[-4:-2]), int(d[-2:])
        hh, mm = (int(t[:2]), int(t[2:4])) if len(t) >= 4 else (0, 0)
        return datetime(y, m, dd, hh, mm, tzinfo=TPE).isoformat()
    except Exception:
        return ""


COUNTERPARTY = re.compile(r"交易相對人[：:]\s*([^；;，,。\n]+)")


def parse_material(raw, src):
    out = []
    for r in json.loads(raw):
        subj = (r.get("主旨 ") or r.get("主旨") or "").strip()
        desc = r.get("說明") or ""
        m = COUNTERPARTY.search(desc)
        cp = m.group(1).strip() if m else ""
        out.append({
            "title": f"{r.get('公司名稱','')}：{subj}" + (f"（交易對象：{cp}）" if cp and cp not in subj else ""),
            "url": "https://mops.twse.com.tw/",  # official site for reading the full notice
            "time": roc_to_iso(r.get("發言日期", ""), r.get("發言時間", "")),
            "source": src["id"],
            "code": r.get("公司代號", ""),
            "counterparty": cp,
            "excerpt": desc.strip(),  # official notice text, government open data licence
        })
    return out


# Item types: each source has a default; official notices are split by their subject line.
CALL = re.compile(r"法人說明會|法說會|業績說明會|投資人會議|earnings call|Earnings Conference|Financial Results.*(Call|Webcast)", re.I)
EARN = re.compile(r"財務報告|財務報表|財報|自結|營業收入|營收|每股盈餘|盈餘|Financial Results|Quarterly Results|Fiscal (Year|Quarter)", re.I)
FILTERS = {
    "industry": re.compile(r"半導體|晶片|晶圓|出口|外銷訂單|產業|投資|供應鏈|人工智慧|AI|電子|科技|關稅|貿易|景氣|工業生產"),
    "fed": re.compile(r"FOMC|Federal Open Market|monetary policy|discount rate|interest rate|Beige Book|balance sheet", re.I),
    "hearing": re.compile(r"semiconductor|chip|export control|CHIPS|Entity List|China|Chinese|Taiwan|artificial intelligence|\bAI\b|Nvidia|TSMC|supply chain|tariff", re.I),
}


def item_type(it, src):
    t = src.get("type", "news")
    if t in ("material", "company"):
        if CALL.search(it["title"]):
            return "call"
        if EARN.search(it["title"]):
            return "earnings"
    return t


def num(v):
    try:
        return float(str(v).replace(",", "").strip())
    except ValueError:
        return None


def ym(v):
    """ROC year-month like 11511 -> (2026, 11)."""
    v = str(v).strip()
    try:
        return int(v[:-2]) + 1911, int(v[-2:])
    except ValueError:
        return None


def parse_revenue(raw, src, graph):
    """Monthly revenue for Taiwan companies in the graph, written as one short official-data line each."""
    rows = json.loads(raw)
    if rows:
        print("twse_revenue keys:", list(rows[0])[:20], file=sys.stderr)
    codes = {c["code"]: c for c in graph["companies"] if c["market"] == "tw"}
    out = []
    for r in rows:
        code = str(r.get("公司代號", "")).strip()
        if code not in codes:
            continue
        p = ym(r.get("資料年月", ""))
        rev = num(r.get("營業收入-當月營收") or r.get("當月營收"))
        yoy = num(r.get("營業收入-去年同月增減(%)") or r.get("去年同月增減(%)"))
        if not p or rev is None:
            continue
        y, m = p
        title = f"{codes[code]['name']} {y} 年 {m} 月營收 {rev / 1e5:,.1f} 億元" + (f"，年{'增' if yoy >= 0 else '減'} {abs(yoy):.1f}%" if yoy is not None else "")
        out.append({"title": title, "url": "https://mops.twse.com.tw/", "time": roc_to_iso(str(r.get("出表日期", "")).strip()) or datetime.now(TPE).isoformat(timespec="minutes"),
                    "source": src["id"], "code": code, "excerpt": re.sub(r"^[-－\s]*$", "", str(r.get("備註", "")).strip())[:EXCERPT_MAX]})
    return out


def parse_eps(raw, src, graph):
    """Latest EPS summary for Taiwan companies in the graph. Column names are read defensively."""
    rows = json.loads(raw)
    if rows:
        print("twse_eps keys:", list(rows[0])[:25], file=sys.stderr)
    codes = {c["code"]: c for c in graph["companies"] if c["market"] == "tw"}
    out = []
    for r in rows:
        code = str(r.get("公司代號", "")).strip()
        if code not in codes:
            continue
        k = {name: next((x for x in r if name in x), None) for name in ("年度", "季別", "基本每股盈餘", "營業收入", "稅後淨利", "營業利益")}
        eps = num(r.get(k["基本每股盈餘"])) if k["基本每股盈餘"] else None
        if eps is None:
            continue
        yr, q = str(r.get(k["年度"], "")).strip(), str(r.get(k["季別"], "")).strip()
        try:
            yr = str(int(yr) + 1911) if yr and int(yr) < 1911 else yr
        except ValueError:
            pass
        period = f"{yr} 年第 {q} 季" if yr and q else (f"{yr} 年" if yr else "最新一期")
        title = f"{codes[code]['name']} {period}財報：每股盈餘 {eps:g} 元"
        out.append({"title": title, "url": "https://mops.twse.com.tw/", "source": src["id"], "code": code, "excerpt": "",
                    "time": roc_to_iso(str(r.get("出表日期", "")).strip()) or datetime.now(TPE).isoformat(timespec="minutes")})
    return out


def parse_fedreg(raw, src):
    out = []
    for r in json.loads(raw).get("results", []):
        url = r.get("html_url", "")
        if not url.startswith("https://"):
            continue
        out.append({"title": r.get("title", "").strip(), "url": url, "source": src["id"],
                    "time": (r.get("publication_date") or "") + "T00:00:00+00:00" if r.get("publication_date") else "",
                    "excerpt": (r.get("abstract") or "")[:EXCERPT_MAX]})
    return out


def norm(s):
    return re.sub(r"[\s\W_]+", "", s.lower())


def bigrams(s):
    s = norm(s)
    return {s[i:i + 2] for i in range(len(s) - 1)}


def similar(a, b):
    A, B = bigrams(a), bigrams(b)
    return len(A & B) / max(1, len(A | B))


def tag(item):
    tags = []
    t = item["title"]
    if any(w in t for w in HYPE):
        tags.append("聳動標題")
    if any(p.search(t) for p in TICK):
        tags.append("行情快訊")
    return tags


def match_companies(item, companies):
    hits = []
    for c in companies:
        if item.get("code") and item["code"] == c["code"]:
            hits.append(c["id"]); continue
        if any(a in item["title"] for a in c["aliases"]):
            hits.append(c["id"]); continue
        if item.get("counterparty") and any(a in item["counterparty"] for a in c["aliases"]):
            hits.append(c["id"]); continue
        # Weaker: only the feed's own summary mentions the company.
        if item.get("source_kind") == "rss" and any(a in item.get("excerpt", "") for a in c["aliases"]):
            hits.append(c["id"]); item.setdefault("in_excerpt_only", []).append(c["id"])
    return hits


def dedupe(items, tier):
    """Group near-identical headlines; keep the most reliable source, count the rest."""
    items = sorted(items, key=lambda x: (tier[x["source"]], x["time"]), reverse=False)
    kept = []
    for it in items:
        for k in kept:
            # Same source = separate notices/articles; only merge the same story told by different sources.
            if k["source"] != it["source"] and similar(it["title"], k["title"]) >= 0.55:
                k.setdefault("also", []).append({"source": it["source"], "url": it["url"]})
                break
        else:
            kept.append(it)
    return kept


def collect(fixtures=None):
    reg = json.loads((ROOT / "data/sources.json").read_text())
    graph = json.loads((ROOT / "data/graph.json").read_text())
    sources = [s for s in reg["sources"] if s["enabled"] and s["kind"] != "edgar_build"]  # edgar_build items are added by build.py
    tier = {s["id"]: s["tier"] for s in reg["sources"]}
    items, report = [], []
    for s in sources:
        try:
            if fixtures:
                ext = "xml" if s["kind"] == "rss" else "json"
                fx = Path(fixtures) / f"{s['id']}.{ext}"
                if not fx.exists():
                    continue
                raw = fx.read_bytes()
            else:
                raw = fetch(s["url"])
            k = s["kind"]
            got = (parse_material(raw, s) if k.endswith("openapi") else parse_revenue(raw, s, graph) if k == "twse_revenue"
                   else parse_eps(raw, s, graph) if k == "twse_eps" else parse_fedreg(raw, s) if k == "fedreg" else parse_rss(raw, s))
            f = FILTERS.get(s.get("filter"))
            if f:
                got = [g for g in got if f.search(g["title"] + " " + g.get("excerpt", ""))]
            if s.get("keep_all"):
                got = got[:15]
            for g in got:
                g["source_kind"] = k
                g["type"] = item_type(g, s)
            items += got
            report.append({"source": s["id"], "ok": True, "count": len(got)})
            if got:  # one sample per source in the run log, to check links by eye
                print("sample", s["id"], got[0]["title"][:60], got[0]["url"], got[0]["time"], file=sys.stderr)
        except Exception as e:  # one broken source never stops the others
            report.append({"source": s["id"], "ok": False, "error": str(e)[:200]})
    news = []
    src_by = {s["id"]: s for s in sources}
    for it in items:
        s = src_by[it["source"]]
        hits = [s["company"]] if s.get("company") else match_companies(it, graph["companies"])
        if not hits and not s.get("keep_all"):  # market-wide items (policy, hearings) are kept without a company
            continue
        it["companies"] = hits
        it["tags"] = tag(it)
        it.pop("source_kind", None)
        it["tier"] = tier[it["source"]]
        news.append(it)
    news = dedupe(news, tier)
    news.sort(key=lambda x: x["time"], reverse=True)
    # Counterparties named in official notices that are not yet in the graph: for review.
    known = {(l["a"], l["b"]) for l in graph["links"]} | {(l["b"], l["a"]) for l in graph["links"]}
    by_code = {c["code"]: c["id"] for c in graph["companies"] if c["code"]}
    candidates = []
    for it in items:
        if not it.get("counterparty"):
            continue
        a = by_code.get(it.get("code"))
        bs = [c["id"] for c in graph["companies"] if any(x in it["counterparty"] for x in c["aliases"])]
        candidates.append({"company": it["code"], "counterparty": it["counterparty"], "title": it["title"],
                           "time": it["time"], "in_graph": bool(a and any((a, b) in known for b in bs))})
    out = {"generated": datetime.now(TPE).isoformat(timespec="minutes"),
           "mode": "fixtures" if fixtures else "live", "sources": report, "items": news,
           "link_candidates": candidates}
    (ROOT / "data/news.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--fixtures")
    a = ap.parse_args()
    o = collect(a.fixtures)
    print(json.dumps(o["sources"], ensure_ascii=False))
    print(len(o["items"]), "items;", len(o["link_candidates"]), "link candidates")
