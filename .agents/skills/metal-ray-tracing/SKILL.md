---
name: metal-ray-tracing
description: Astrally でApple GPU 上でカーブ交差、加速構造、毛髪間の多重散乱を測る。
---

# Metal の曲線レイトレーシング

同一の ID 画像とカメラで shadow と path の線形 RGB を比較する。光量ゼロの対照も残す。構築時間と追跡時間を分け、光源への不透明な遮蔽と最大四回の打ち切りを記録する。

```sh
astrally surface metal-curves groom/groom.astrgroom native --lod near --match-blender hair/worker.json --hair-model chiang --hair-transport path
```

[実寸と入力形式](../../../docs/FiberProduction.md)と[共通の検証スクリプト](../../../examples/fiber/study.py)を参照する。
