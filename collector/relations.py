#!/usr/bin/env python3
"""Build data/relations.json: shareholding links between listed Taiwan companies, from official filings.

Sources (TWSE / TPEx OpenAPI, government open data, attribution OGDL-Taiwan-1.0):
  t187ap02  持股逾 10% 大股東名單   -> a listed company that holds over 10% of another
  t187ap11  董監事持股餘額明細       -> a listed company that sits on another's board (法人董事) and its shares
Holder names are matched to listed companies by their registered full name, so only exact company matches count.
"""
import json, re, sys, time, urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "relations.json"
UA = "stock-map/0.1 (personal, non-commercial)"
TW = timezone(timedelta(hours=8))
SRC = {
    "info_L": "https://openapi.twse.com.tw/v1/opendata/t187ap03_L",
    "info_O": "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O",
    "big_L": "https://openapi.twse.com.tw/v1/opendata/t187ap02_L",
    "big_O": "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap02_O",
    "dir_L": "https://openapi.twse.com.tw/v1/opendata/t187ap11_L",
    "dir_O": "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap11_O",
}


def getj(url, tries=3):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.loads(r.read())
        except Exception as e:
            print("FAIL" if i == tries - 1 else "retry", url, str(e)[:120], file=sys.stderr)
            time.sleep(5 * (i + 1))
    return []


def col(row, *subs, avoid=()):
    for s in subs:
        for k in row:
            if s in k and not any(a in k for a in avoid):
                return k
    return None


def num(v):
    try:
        return float(str(v).replace(",", "").replace("%", "").strip())
    except ValueError:
        return None


SUFFIX = re.compile(r"(股份有限公司|有限公司|公司)$")


def norm(name):
    n = re.sub(r"\s+", "", str(name or "")).replace("臺", "台").replace("（", "(").replace("）", ")")
    n = re.sub(r"^\(?法人\)?", "", n)
    n = re.sub(r"(代表人.*|\(代表.*)$", "", n)
    return SUFFIX.sub("", n)


def main():
    data = {k: getj(u) for k, u in SRC.items()}
    for k, rows in data.items():
        print("keys", k, len(rows), list(rows[0].keys()) if rows else None, file=sys.stderr)
        for r in rows[:2]:
            print("  row", k, json.dumps(r, ensure_ascii=False)[:300], file=sys.stderr)

    names, short, issued = {}, {}, {}
    for k in ("info_L", "info_O"):
        for r in data[k]:
            c = r.get(col(r, "公司代號", "SecuritiesCompanyCode", "代號") or "", "")
            full = r.get(col(r, "公司名稱", "CompanyName", avoid=("英文", "簡稱")) or "", "")
            ab = r.get(col(r, "公司簡稱", "CompanyAbbreviation", "簡稱") or "", "")
            if re.fullmatch(r"\d{4}", str(c).strip()) and full:
                names[norm(full)] = str(c).strip()
                short[str(c).strip()] = ab or full
                cap = num(r.get(col(r, "實收資本額", "Paidin", "PaidIn", "Capital") or "", ""))
                par = re.search(r"[\d.]+", str(r.get(col(r, "普通股每股面額", "ParValue") or "", "")))
                par = float(par.group()) if par and float(par.group()) > 0 else 10.0
                if cap:
                    issued[str(c).strip()] = cap / par  # shares in issue, roughly (capital / par value)
    print("listed full names", len(names), file=sys.stderr)

    links = {}

    def add(holder, target, kind, pct, shares, date, src):
        h = names.get(norm(holder))
        if not h or h == target:
            return
        key = (h, target)
        cur = links.get(key)
        rec = {"a": h, "b": target, "kind": kind, "pct": pct, "shares": shares, "date": date, "src": src}
        if not cur or (pct or 0) > (cur.get("pct") or 0) or (cur["kind"] == "board" and kind == "big"):
            if cur and cur["kind"] != kind:
                rec["kind"] = "big+board"
                rec["shares"] = rec["shares"] or cur["shares"]
            links[key] = rec

    for k in ("big_L", "big_O"):
        for r in data[k]:
            t = str(r.get(col(r, "公司代號", "SecuritiesCompanyCode") or "", "")).strip()
            holder = r.get(col(r, "大股東名稱", "股東名稱", "姓名", "Name", avoid=("公司名稱",)) or "", "")
            pct = num(r.get(col(r, "持股比例", "比例", "Ratio", "Percent") or "", ""))
            sh = num(r.get(col(r, "持有股數", "持股數", "股數", "Shares") or "", ""))
            d = r.get(col(r, "出表日期", "資料日期", "Date") or "", "")
            add(holder, t, "big", pct, sh, d, SRC[k])
    for k in ("dir_L", "dir_O"):
        for r in data[k]:
            t = str(r.get(col(r, "公司代號", "SecuritiesCompanyCode") or "", "")).strip()
            holder = r.get(col(r, "姓名", "Name", "名稱", avoid=("公司名稱",)) or "", "")
            sh = num(r.get(col(r, "目前持股", "持股數", "股數", "Shares") or "", ""))
            d = r.get(col(r, "出表日期", "資料日期", "Date") or "", "")
            add(holder, t, "board", None, sh, d, SRC[k])

    for l in links.values():  # board shares -> rough holding percentage
        n = issued.get(l["b"])
        if l["shares"] and n and l["pct"] is None:
            l["pct"] = round(100 * l["shares"] / n, 1)
    out = {
        "generated": datetime.now(TW).isoformat(timespec="seconds"),
        "names": {c: short[c] for c in {x for l in links.values() for x in (l["a"], l["b"])} if c in short},
        "links": sorted(links.values(), key=lambda l: (l["b"], -(l["pct"] or 0))),
        "note": "上市櫃公司之間的持股與法人董事關係，取自證交所、櫃買中心公開資料（政府資料開放授權條款第 1 版）。",
    }
    if links:
        OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")))
    print("relations", len(links), "companies", len(out["names"]), file=sys.stderr)
    for l in out["links"][:15]:
        print("  link", short.get(l["a"]), "->", short.get(l["b"]), l["kind"], l["pct"], file=sys.stderr)
    for c in ("2330", "2327", "2317", "2454"):
        print("  about", c, [(short.get(l["a"]), short.get(l["b"]), l["kind"], l["pct"]) for l in out["links"] if c in (l["a"], l["b"])][:8], file=sys.stderr)


if __name__ == "__main__":
    main()
