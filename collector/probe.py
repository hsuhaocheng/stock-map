"""One-off: list TWSE / TPEx OpenAPI endpoints whose names suggest company relations."""
import json, urllib.request, sys
UA = "stock-map/0.1 (personal, non-commercial)"
def get(u):
    return json.loads(urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": UA}), timeout=90).read())
KW = ("關係", "轉投資", "子公司", "背書", "資金貸與", "取得", "處分", "合併", "董事", "持股", "重大", "衍生", "投資")
for name, u in [("twse", "https://openapi.twse.com.tw/v1/swagger.json"), ("tpex", "https://www.tpex.org.tw/openapi/swagger.json")]:
    try:
        sw = get(u)
    except Exception as e:
        print("FAIL", name, e); continue
    paths = sw.get("paths", {})
    print(name, "paths", len(paths))
    for p, v in paths.items():
        s = json.dumps(v, ensure_ascii=False)
        summ = next(iter(v.values())).get("summary", "")
        if any(k in summ for k in KW):
            print(" ", name, p, summ)
