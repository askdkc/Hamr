---
name: cycles-production-rendering
description: Astrally で衣装や毛髪のサンプル数、バウンス、デノイズを決定する。
---

# Cycles の繊維描画

同じカメラと乱数種で照明を切り替え、各列の上下で細い毛と縫い目を比べる。標準プロファイルは収束試験の初期値。Metal デバイスと保存画像を確認し、作品の本番レンダーには既存の映像審査を適用する。

```sh
astrally surface fiber inspect hair/groom.blend lights --samples 192
```

[実寸と入力形式](../../../docs/FiberProduction.md)と[共通の検証スクリプト](../../../examples/fiber/study.py)を参照する。
