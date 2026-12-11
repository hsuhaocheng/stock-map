#!/usr/bin/env python3
"""Counterparties named in TWSE daily material announcements (重大訊息, government open data).

Each run reads the day's notices, finds other listed/OTC companies named in the subject or text by their
full registered name (or the official '交易相對人' field), and adds the pair to a running file on the history
branch, so links build up day by day. Output: data/material.json for build.py.
"""
import json, re, sys, urllib.request, time
from pathlib import Path

R = Path(__file__).resolve().parent.parent
HIST = R / "history" / "material"
UA = "stock-map/0.1 (personal, non-commercial)"
NOTICES = "https://openapi.twse.com.tw/v1/opendata/t187ap04_L"
INFO = [("https://openapi.twse.com.tw/v1/opendata/t187ap03_L", "公司代號", "公司名稱", "公司簡稱"),
        ("https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O", "SecuritiesCompanyCode", "CompanyName", "CompanyAbbreviation")]

# Notices that name other companies only in passing (meetings, dividends, routine reports) are skipped.
SKIP = re.compile(r"法人說明會|法說會|股東會|股東常會|股東臨時會|股利|除權|除息|營收|自結|財務報告|財報|澄清|媒體報導|"
                  r"更正|補充|董事會召開|董事會日期|發言人|代理發言人|會計主管|稽核主管|簽證會計師|獨立董事|董事長|總經理|"
                  r"法人董事|法人代表|改派|辭任|解任|選任|異動")
KINDS = [  # (kind, link type, wording) checked in order
    ("merge", "合併收購", re.compile(r"合併|收購|股份轉換|公開收購|分割")),
    ("coop", "合作夥伴", re.compile(r"策略聯盟|合作|合資|共同投資|技術授權|授權")),
    ("guar", "背書保證", re.compile(r"背書保證|背書|保證")),
    ("loan", "資金貸與", re.compile(r"資金貸與")),
    ("trade", "交易往來", re.compile(r"取得|處分|購置|購買|出售|買賣|租賃|承租|出租|承攬|工程|合約|契約|採購|訂單|交易")),
]
CP = re.compile(r"交易相對人[^：:]{0,8}[：:]\s*([^；;，,。\n]+)")
SUFFIX = re.compile(r"(股份有限公司|有限公司|\(股\)公司|（股）公司|\(股\)|（股）|公司)$")


def get(url):
    for i in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=90) as r:
                return json.loads(r.read().decode("utf-8-sig"))
        except Exception as e:
            print("retry" if i < 2 else "FAIL", url, str(e)[:120], file=sys.stderr)
            time.sleep(5 * (i + 1))
    return None


def norm(s):
    return re.sub(r"\s+", "", str(s or "")).replace("臺", "台").replace("（", "(").replace("）", ")")


def names():
    """code -> (core registered name, short name). Core = full name without the company-type suffix."""
    out = {}
    for url, kc, kf, ks in INFO:
        for r in get(url) or []:
            c = str(r.get(kc, "")).strip()
            full = norm(r.get(kf, ""))
            if not re.fullmatch(r"\d{4}", c) or not full:
                continue
            core = SUFFIX.sub("", full)
            if len(core) >= 3:
                out[c] = (core, str(r.get(ks, "")).strip() or core)
    return out


def main():
    NM = names()
    data = get(NOTICES)
    if not NM or data is None:
        print("material: no data", file=sys.stderr)
        return
    # longest names first so '台灣積體電路製造' wins over any shorter name inside it
    cores = sorted(((v[0], c) for c, v in NM.items()), key=lambda x: -len(x[0]))
    rx = re.compile("|".join(re.escape(n) for n, _ in cores) + r"(?=股份有限公司|\(股\)|公司|$)") if cores else None
    by_core = {n: c for n, c in cores}
    by_short = {norm(v[1]): c for c, v in NM.items() if len(norm(v[1])) >= 2}
    HIST.mkdir(parents=True, exist_ok=True)
    f = HIST / "links.json"
    old = json.loads(f.read_text()) if f.exists() else {"links": {}, "seen": []}
    seen = set(old["seen"])
    LF = HIST / "latest.json"
    latest = json.loads(LF.read_text()) if LF.exists() else {}
    links = old["links"]
    read = added = 0
    for r in data:
        a = str(r.get("公司代號", "")).strip()
        raw = re.sub(r"\s+", " ", str(r.get("主旨 ") or r.get("主旨") or "")).strip()
        subj = norm(raw)
        desc = norm(r.get("說明"))
        key = f'{a}|{r.get("發言日期","")}|{r.get("發言時間","")}|{subj[:30]}'
        if a not in NM:
            continue
        d0 = str(r.get("發言日期", "")).strip()
        d0 = f"{int(d0[:-4]) + 1911}-{d0[-4:-2]}-{d0[-2:]}" if re.fullmatch(r"\d{7}", d0) else d0
        kind = None if SKIP.search(subj) else next(((k, t) for k, t, p in KINDS if p.search(subj)), None)
        lt = latest.setdefault(a, {})
        if d0 >= (lt.get("m") or ["", ""])[0]:
            lt["m"] = [d0, raw[:80], 1 if kind else 0]  # 1: a deal-type notice (merger, partnership, guarantee, loan, trade)
        if re.search(r"法人說明會|法說會|業績說明會", subj):
            m = re.search(r"(?:召開)?法人說明會之?日期[：:]\s*(\d{2,3})[/年.](\d{1,2})[/月.](\d{1,2})", desc)
            ev = f"{int(m.group(1)) + 1911}-{int(m.group(2)):02d}-{int(m.group(3)):02d}" if m else ""
            lt["call"] = [d0, ev]
        if key in seen:  # each company's latest notice is refreshed above; pairs are only looked for once
            continue
        seen.add(key)
        read += 1
        if not kind:
            continue
        found = set()
        for m in rx.finditer(subj + "\n" + desc) if rx else []:
            found.add(by_core[m.group(0)])
        m = CP.search(desc)
        if m:  # the official counterparty field may give the short name
            v = SUFFIX.sub("", norm(m.group(1)))
            c = by_core.get(v) or by_short.get(v)
            if c:
                found.add(c)
        found.discard(a)
        sub = re.match(r"代(?:重要)?子公司(.+?)公告", subj)
        if sub:  # notice filed on behalf of the announcer's own subsidiary: that company is not a counterparty
            found = {c for c in found if NM[c][0] not in sub.group(1)}
        if len(found) > 3:  # a list of many companies is a roster, not a counterparty
            continue
        d = str(r.get("發言日期", "")).strip()
        d = f"{int(d[:-4]) + 1911}-{d[-4:-2]}-{d[-2:]}" if re.fullmatch(r"\d{7}", d) else d
        for b in found:
            k = f"{a}|{b}|{kind[0]}"
            e = links.get(k)
            if not e:
                added += 1
                e = links[k] = {"a": a, "b": b, "kind": kind[0], "type": kind[1], "n": 0}
            e.update(n=e["n"] + 1, date=d, quote=raw[:120])
    LF.write_text(json.dumps(latest, ensure_ascii=False, separators=(",", ":")))
    old["seen"] = sorted(seen)[-20000:]
    f.write_text(json.dumps(old, ensure_ascii=False, separators=(",", ":")))
    out = {"latest": latest, "links": list(links.values()), "names": {c: NM[c][1] for l in links.values() for c in (l["a"], l["b"]) if c in NM}}
    (R / "data/material.json").write_text(json.dumps(out, ensure_ascii=False))
    from collections import Counter
    print("material latest", len(latest), "calls", sum(1 for v in latest.values() if v.get("call")), file=sys.stderr)
    print("material read", read, "of", len(data), "new pairs", added, "total", len(links),
          Counter(l["type"] for l in links.values()), file=sys.stderr)
    for l in list(links.values())[-8:]:
        print("  ", l["a"], NM.get(l["a"], ("",))[0], "->", l["b"], NM.get(l["b"], ("",))[0], l["type"], l["quote"][:60], file=sys.stderr)


if __name__ == "__main__":
    main()
