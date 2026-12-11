#!/usr/bin/env python3
"""Inline data/*.json into app/index.html -> dist/index.html (one file, works offline and as a claude.ai preview)."""
import json, os, re, shutil, time
from pathlib import Path
R = Path(__file__).resolve().parent
data = {k: json.loads((R / f"data/{f}").read_text()) for k, f in
        [("graph", "graph.json"), ("news", "news.json"), ("sources", "sources.json")]}
mk = R / "data/market.json"  # market heat + environment (collector/market.py); optional
data["market"] = json.loads(mk.read_text()) if mk.exists() else None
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
    (R / "dist/index.json").write_text(idx.read_text())
for f in (R / "app/pwa").iterdir():  # home-screen app files
    if f.name == "sw.js":
        (R / "dist/sw.js").write_text(f.read_text().replace("/*BUILD*/dev", time.strftime("%Y%m%d%H%M%S")))
    else:
        shutil.copy(f, R / "dist" / f.name)
print("dist/index.html", len(html.encode()), "bytes")
