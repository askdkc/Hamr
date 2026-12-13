---
name: hierarchical-hair-grooming
description: Astrally で三角形の頭皮と造形ガイドからシミュレーション用と描画用の毛を分けて生成する。
---

# 頭皮からの毛髪補間

頭皮の頂点とガイドの根元を同じ順で対応させる。分け目を横切る三角形は分割する。密度ゼロの領域を残し、毛根の重心座標、親ガイド、描画 ID が詳細度を変えても一致するか確認する。

```sh
astrally surface groom generate groom --guides guides.json --template wavy --sim-guides 120 --strands 4800
```

[実寸と入力形式](../../../docs/FiberProduction.md)と[共通の検証スクリプト](../../../examples/fiber/study.py)を参照する。
