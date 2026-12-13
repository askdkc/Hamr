---
name: visual-quality-validation
description: Astrally で衣装・毛髪の検査証跡と視覚的な採否を分けて記録する。
---

# 繊維の品質検査

保存時の receipt_sha256 を別に保持し、再検証の --pin に渡す。review.md の各項目に対象フレーム、領域、観察と保留理由を残す。高周波成分の減少にはノイズ除去と繊維の消失が混在するため、数値だけで合格にしない。

```sh
astrally surface fiber verify lights --source hair/groom.blend
```

[実寸と入力形式](../../../docs/FiberProduction.md)と[共通の検証スクリプト](../../../examples/fiber/study.py)を参照する。
