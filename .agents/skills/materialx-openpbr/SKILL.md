---
name: materialx-openpbr
description: Astrally で出典付き材質マスターを検査し、対応する光学定数を交換する。
---

# MaterialX と OpenPBR

先に master check で単位と証拠を検査する。mapped と unmapped を区別し、交換先で色空間と粗さを確認する。織り構造、画像、力学、カーブは別途受け渡す。未測定値をゼロで埋めない。

```sh
astrally surface master mtlx pattern/master.json satin.mtlx
```

[実寸と入力形式](../../../docs/FiberProduction.md)と[共通の検証スクリプト](../../../examples/fiber/study.py)を参照する。
