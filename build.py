#!/usr/bin/env python3
"""Inline data/*.json into app/index.html -> dist/index.html (one file, works offline and as a claude.ai preview)."""
import json
from pathlib import Path
R = Path(__file__).resolve().parent
data = {k: json.loads((R / f"data/{f}").read_text()) for k, f in
        [("graph", "graph.json"), ("news", "news.json"), ("sources", "sources.json")]}
blob = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
html = (R / "app/index.html").read_text().replace("/*DATA*/null", blob)
(R / "dist").mkdir(exist_ok=True)
(R / "dist/index.html").write_text(html)
idx = R / "data/index.json"
if idx.exists():  # full-market search list, fetched by the page on first search
    (R / "dist/index.json").write_text(idx.read_text())
print("dist/index.html", len(html.encode()), "bytes")
