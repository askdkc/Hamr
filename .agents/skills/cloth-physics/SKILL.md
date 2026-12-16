---
name: cloth-physics
description: Astrally で面密度、曲げ、伸縮やピン拘束を Blender のシミュレーションで検証する。
---

# 布の力学

面密度と静止面積から総質量を求め、頂点数変更後も総質量を比較する。引張試験と片持ち試験を別に行い、ソルバーの係数を実測剛性と混同しない。固定辺からのずれと接触後の収束を記録する。

```sh
astrally surface fiber build pattern drape --lod mid
```

[実寸と入力形式](../../../docs/FiberProduction.md)と[共通の検証スクリプト](../../../examples/fiber/study.py)を参照する。
