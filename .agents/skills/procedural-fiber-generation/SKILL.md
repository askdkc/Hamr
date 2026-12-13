---
name: procedural-fiber-generation
description: Astrally で繊維の半径、撚り方向、毛羽や根元からの弧長を制御する。
---

# 曲線繊維の生成

繊維径は µm、糸径は mm、カーブの半径は m。単位変換と直径から半径への変換は各一回だけ行う。毛羽の根元を糸に載せ、乱数種を固定して再生成する。点数上限に達したら撮影領域を絞る。

```sh
astrally surface fiber init pattern --material cotton
```

[実寸と入力形式](../../../docs/FiberProduction.md)と[共通の検証スクリプト](../../../examples/fiber/study.py)を参照する。
