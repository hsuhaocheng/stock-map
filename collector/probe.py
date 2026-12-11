#!/usr/bin/env python3
"""Research helper (run log only, writes nothing): check open-data endpoints for the heat/market-environment feature."""
import json, urllib.request, urllib.parse
UA = "stock-map/0.1 (personal, non-commercial)"
def get(url, n=600):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"}), timeout=60) as r:
            b = r.read(); print("OK", url, r.status, len(b)); return b
    except Exception as e:
        print("FAIL", url, str(e)[:150]); return b""
def show(url, n=700):
    b = get(url)
    if b: print("  ", b[:n].decode("utf-8", "replace").replace("\n", " "))
    return b
# 1. NDC business-cycle signal dataset metadata on data.gov.tw
for ds in ("6099", "31564"):
    show(f"https://data.gov.tw/api/v2/rest/dataset/{ds}", 1500)
# 2. data.gov.tw search for TAIFEX VIX and NDC signal
for q in ("波動率指數", "景氣對策信號", "三大法人", "融資融券"):
    show("https://data.gov.tw/api/v2/rest/dataset?" + urllib.parse.urlencode({"q": q, "limit": 10}), 1200)
# 3. TPEx OpenAPI swagger
for u in ("https://www.tpex.org.tw/openapi/swagger.json", "https://www.tpex.org.tw/openapi/v1/swagger.json"):
    b = get(u)
    try:
        d = json.loads(b)
        for p, ops in d.get("paths", {}).items():
            op = ops.get("get", {}); print("TPEX", p, "|", (op.get("summary") or op.get("description") or "")[:70].replace("\n", " "))
        break
    except Exception as e:
        print("  not json", b[:200])
# 4. TWSE index history and market totals
for u in ("https://openapi.twse.com.tw/v1/indicesReport/MI_5MINS_HIST", "https://openapi.twse.com.tw/v1/exchangeReport/FMTQIK",
          "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_AVG_ALL", "https://openapi.twse.com.tw/v1/exchangeReport/MI_INDEX"):
    b = get(u)
    try:
        rows = json.loads(b); print("  rows", len(rows), "first", json.dumps(rows[0], ensure_ascii=False)[:300], "last", json.dumps(rows[-1], ensure_ascii=False)[:300])
    except Exception as e:
        print("  parse fail", str(e)[:80])
