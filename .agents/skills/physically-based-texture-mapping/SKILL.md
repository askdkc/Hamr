---
name: physically-based-texture-mapping
description: Astrally で衣装に UV 接線と色・数値マップを結び付ける。
---

# 繊維方向と物性マップ

画像のハッシュと対象スロットを固定する。色は sRGB、方向と粗さは Non-Color。方向は U 接線基準で一周を 1 とする。UV の反転、法線 Y、変形時の滑りを調べる。数値マップで生地の力学は変わらない。

```sh
astrally surface texture cloth/panel.blend Render silk_satin maps.json mapped --uv Pattern --uv-span 18 14
```

[実寸と入力形式](../../../docs/FiberProduction.md)と[共通の検証スクリプト](../../../examples/fiber/study.py)を参照する。
