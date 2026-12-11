"""Shared directors between companies on the map, from government open data.

Sources (data.gov.tw, resolved through the platform's own dataset API, OGDL-Taiwan-1.0):
  22811  上市公司董監事持股餘額明細資料 (TWSE)
  22812  上櫃公司董監事持股餘額明細資料 (TPEx)
  104212 公發公司董監事持股餘額明細資料 (other public companies)
A pair is kept only when both companies are on the map. A company that sits on a board through its
representative (法人董事) is matched by its name; a person is matched by full name, which can be a namesake,
so the card says "同名" rather than claiming it is the same person.
Writes data/directors.json.
"""
import csv, io, json, re, sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
import urllib.request

R = Path(__file__).resolve().parent.parent
OUT = R / "data" / "directors.json"
UA = "stock-map/0.1 (personal, non-commercial)"
TW = timezone(timedelta(hours=8))
DATASETS = ("22811", "22812", "104212")


def get(url, timeout=120):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json,text/csv,*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def rows_of(ds):
    meta = json.loads(get(f"https://data.gov.tw/api/v2/rest/dataset/{ds}")).get("result", {})
    print("dataset", ds, meta.get("title"), [(d.get("resourceFormat"), (d.get("resourceDownloadUrl") or "")[:90]) for d in meta.get("distribution", [])], file=sys.stderr)
    for want in ("JSON", "CSV"):
        for d in meta.get("distribution", []):
            url = d.get("resourceDownloadUrl") or ""
            if (d.get("resourceFormat") or "").upper() != want or not url.startswith("http"):
                continue
            raw = get(url.replace("http://", "https://", 1))
            if want == "JSON":
                j = json.loads(raw)
                return j if isinstance(j, list) else next((v for v in j.values() if isinstance(v, list)), [])
            for enc in ("utf-8-sig", "big5", "cp950"):
                try:
                    text = raw.decode(enc)
                    break
                except UnicodeDecodeError:
                    continue
            return list(csv.DictReader(io.StringIO(text)))
    return []


def col(r, *subs):
    for s in subs:
        for k, v in r.items():
            if s in k and v not in (None, ""):
                return str(v).strip()
    return ""


def main():
    g = json.loads((R / "data/graph.json").read_text())
    tw = {c["code"]: c for c in g["companies"] if c.get("market") == "tw" and c.get("code")}
    seats = defaultdict(set)  # holder name -> codes
    titles, date, n = {}, "", 0
    for ds in DATASETS:
        try:
            rows = rows_of(ds)
        except Exception as e:
            print("FAIL", ds, str(e)[:150], file=sys.stderr)
            continue
        if rows:
            print("keys", ds, list(rows[0].keys()), "rows", len(rows), file=sys.stderr)
        for r in rows:
            code = col(r, "公司代號", "代號")
            if code not in tw:
                continue
            title = col(r, "職稱")
            if not re.search(r"董事|監察人|獨立", title):
                continue
            name = re.sub(r"\s+", "", col(r, "姓名"))
            if not name:
                continue
            # "X股份有限公司代表人：Y" style rows: keep the company that holds the seat
            m = re.match(r"(.+?(?:公司|基金|基金會|管理會|銀行|投資|控股))(?:代表人|：|:|\(|（)", name)
            holder = m[1] if m else name
            seats[holder].add(code)
            titles[(holder, code)] = title
            date = date or col(r, "出表日期", "資料日期", "日期")
            n += 1
    pairs = []
    for holder, codes in seats.items():
        if len(codes) < 2 or len(codes) > 8:  # a holder on very many boards is a fund or a government body; too broad to mean much
            continue
        person = not re.search(r"公司|基金|管理會|銀行|投資|控股", holder)
        cs = sorted(codes)
        for i, a in enumerate(cs):
            for b in cs[i + 1:]:
                pairs.append([a, b, holder, "person" if person else "company"])
    OUT.write_text(json.dumps({"date": date, "checked": datetime.now(TW).strftime("%Y-%m-%d"), "pairs": pairs}, ensure_ascii=False, separators=(",", ":")))
    print("directors seats on map", n, "holders", len(seats), "pairs", len(pairs), file=sys.stderr)
    for p in pairs[:15]:
        print("  pair", p[0], tw[p[0]]["name"], p[1], tw[p[1]]["name"], p[3], file=sys.stderr)  # names of people are not printed


if __name__ == "__main__":
    main()
