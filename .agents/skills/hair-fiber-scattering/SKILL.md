---
name: hair-fiber-scattering
description: Astrally でChiang と Huang の毛髪シェーダーを同じ形状で評価する。
---

# 毛髪の光散乱

色素と粗さの根元・毛先の差を別に調整する。接線方向の反射と逆光での透過を観察する。Metal の楕円断面はシェーディングの近似で、交差判定は円形。比較時には吸収係数、光源、画角をそろえる。

```sh
astrally surface groom blender groom hair --model HUANG
```

[実寸と入力形式](../../../docs/FiberProduction.md)と[共通の検証スクリプト](../../../examples/fiber/study.py)を参照する。
