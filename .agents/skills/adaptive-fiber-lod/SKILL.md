---
name: adaptive-fiber-lod
description: Astrally で画面上の投影サイズからショット内で安定する繊維密度を選ぶ。
---

# 繊維の詳細度

画角と出力解像度から各フレームで布全体が占める幅を求める。斜めから見た糸間隔も確認する。preview はヒステリシスを含む試算、locked は全区間共通の最大詳細度。フレーム単位で生成し直さない。

```sh
astrally surface fiber build pattern shot --projected-widths 120 260 480
```

[実寸と入力形式](../../../docs/FiberProduction.md)と[共通の検証スクリプト](../../../examples/fiber/study.py)を参照する。
