---
name: hair-volume-modeling
description: Astrally で設定画の分け目、前髪や後頭部の厚みを造形ガイドに移す。
---

# 髪型の立体設計

正面だけで潰れた毛束を見落とさないよう側面、背面も照合する。各ガイドを根元から毛先へ同点数で並べる。毛先のカールはガイドに残し、産毛を足す前に外形を確認する。

```sh
astrally surface groom extract-styles actor.blend Locks styles.json
```

[実寸と入力形式](../../../docs/FiberProduction.md)と[共通の検証スクリプト](../../../examples/fiber/study.py)を参照する。
