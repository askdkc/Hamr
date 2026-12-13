---
name: garment-pattern-generation
description: Astrally で衣装の規則的な四角形パネルを編集可能な三つのメッシュに展開する。
---

# 型紙から描画面まで

元の島の頂点順を保つ。切り欠きや閉じた輪は別の型紙に切り分ける。再割当した UV の二軸寸法と地の目を型紙に照合してから細分化し、固定辺が実際の縫製位置か調べる。

```sh
astrally surface fiber init pattern --garment outfit/garment.json --piece cape --island 0 --material denim
```

[実寸と入力形式](../../../docs/FiberProduction.md)と[共通の検証スクリプト](../../../examples/fiber/study.py)を参照する。
