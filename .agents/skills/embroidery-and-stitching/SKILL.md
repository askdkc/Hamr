---
name: embroidery-and-stitching
description: Astrally で生地の UV に沿って並縫い、返し縫い、ジグザグ刺繍を作る。
---

# 刺繍と縫製

panel.json の stitches を縫い線ごとに分ける。path_uv は針の進行方向に並べ、pitch_mm は実寸で測る。刺繍の金属度は下地と別に指定する。折れ目で糸が潜り過ぎないか変形前後を見比べる。

```sh
astrally surface fiber build pattern seams --lod near
```

[実寸と入力形式](../../../docs/FiberProduction.md)と[共通の検証スクリプト](../../../examples/fiber/study.py)を参照する。
