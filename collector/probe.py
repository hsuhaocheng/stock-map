#!/usr/bin/env python3
"""Research helper (run log only): list TWSE / TPEx OpenAPI endpoints and show the columns of a few candidates,
to decide which extra data is worth adding. Writes nothing."""
import json, sys, urllib.request
UA = "mom-stock-app/0.1 (personal, non-commercial)"


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=60) as r:
        return r.read()


for base in ("https://openapi.twse.com.tw/v1", "https://www.tpex.org.tw/openapi/v1"):
    for sw in ("/swagger.json", "/openapi.json"):
        try:
            d = json.loads(get(base.rsplit("/v1", 1)[0] + "/v1" + sw))
        except Exception as e:
            print("swagger fail", base, sw, str(e)[:80]); continue
        for path, ops in d.get("paths", {}).items():
            op = ops.get("get", {})
            print("PATH", base.split("/")[2], path, "|", (op.get("summary") or op.get("description") or "").replace("\n", " ")[:80])
        break
for url in ["https://openapi.twse.com.tw/v1/exchangeReport/BWIBBU_ALL",
            "https://openapi.twse.com.tw/v1/opendata/t187ap45_L",
            "https://openapi.twse.com.tw/v1/opendata/t187ap06_L_ci",
            "https://openapi.twse.com.tw/v1/exchangeReport/MI_MARGN"]:
    try:
        rows = json.loads(get(url))
        r0 = next((r for r in rows if "2330" in json.dumps(r, ensure_ascii=False)), rows[0] if rows else {})
        print("COLS", url, len(rows), json.dumps(r0, ensure_ascii=False)[:500])
    except Exception as e:
        print("FAIL", url, str(e)[:120])
