"""Render a local human-readable index from bounded package data."""

from html import escape as h
from importlib.resources import files
from pathlib import Path
from urllib.parse import urlparse

from . import catalog

CSS = """
:root{color-scheme:light;--ink:#1e1833;--accent:#493095;--bg:#f7f5fe;--white:#fff}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.6 system-ui}
main{max-width:1120px;margin:auto;padding:5vw 4vw 6rem}
header{max-width:780px;margin:0 0 2.5rem}
h1{font-size:clamp(2.2rem,5vw,4.2rem);letter-spacing:-.06em;line-height:1.02;margin:.6rem 0}
nav{display:flex;gap:.75rem;flex-wrap:wrap}
a{color:var(--accent)}
nav a,small{display:inline-block;border:1px solid #d8cfef;border-radius:30px;padding:.2rem .7rem}
section{margin-top:2.5rem}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:.9rem}
article{padding:1rem;border:1px solid #dfd7f3;border-radius:16px;
background:var(--white);break-inside:avoid}
img{width:100%;height:130px;object-fit:contain;background:#f6f1fa;border-radius:9px}
h3{margin:.3rem 0}.id{font:13px ui-monospace,monospace;color:var(--accent)}
p{margin:.3rem 0;color:#43395d}li{margin:.3rem 0;overflow-wrap:anywhere}
"""


def build(out: Path) -> dict:
    counts = catalog.validate()
    a, p = catalog.atlas(), catalog.pixar()
    source = files("astrally.surface").joinpath("data")
    cards = {k: [] for k in catalog.CATEGORIES}
    out.mkdir(parents=True, exist_ok=False)
    for row in a["templates"]:
        rel = row["preview"]
        path = out / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(source.joinpath(*rel.split("/")).read_bytes())
        cards[row["category"]].append(
            f'<article><img loading="lazy" src="{h(rel)}" alt="{h(row["name"])}">'
            f'<div class="id">{h(row["id"])}</div><h3>{h(row["name"])}</h3>'
            f"<p>{h(row['construction'])}</p></article>"
        )
    sections = []
    titles = {"groom": "毛髪・睫毛・毛皮", "material": "材質", "garment": "衣装構造"}
    for key, title in titles.items():
        sections.append(
            f'<section id="{key}"><h2>{h(title)} <small>{len(cards[key])}</small></h2>'
            '<div class="grid">' + "".join(cards[key]) + "</div></section>"
        )
    profiles = "".join(
        f'<article><div class="id">{h(row["id"])}</div><h3>{h(row["name"])}</h3>'
        f"<p>{h(row['construction'])}</p></article>"
        for row in p["profiles"]
    )
    refs = []
    for record in a["sources"] + p["sources"]:
        url = record["url"]
        if urlparse(url).scheme in ("http", "https"):
            refs.append(f'<li><a rel="noreferrer" href="{h(url)}">{h(record["title"])}</a></li>')
    html = f"""<!doctype html><html lang="ja"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy"
 content="default-src 'none'; img-src 'self' file:; style-src 'unsafe-inline'; base-uri 'none'">
<title>Astrally | Character Surface Atlas</title><style>{CSS}</style>
<main><header><div class="id">ASTRALLY · 研究資料 / V1</div><h1>キャラクターの造形と質感</h1>
<p>20の毛髪設計、26の材質、23の衣装構造。図は設計用の初期値で、実物の計測値や完成レンダーではありません。</p></header>
<nav><a href="#groom">毛髪</a><a href="#material">材質</a>
<a href="#garment">衣装</a><a href="#pixar">Pixar研究</a></nav>
{"".join(sections)}
<section id="pixar"><h2>Pixar関連の設計プロファイル <small>8</small></h2>
<p>公開研究を基にした提案です。Pixarの内部コード・アセットではありません。</p>
<div class="grid">{profiles}</div></section>
<section><h2>出典</h2><ol>{"".join(refs)}</ol></section></main></html>"""
    (out / "index.html").write_text(html, encoding="utf-8")
    for key in ("atlas.v1.json", "pixar.v1.json"):
        (out / key).write_bytes(source.joinpath(key).read_bytes())
    return {"index": str(out / "index.html"), **counts}
