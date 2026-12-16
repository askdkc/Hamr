---
name: fabric-microgeometry
description: Astrally で布の接写に経糸、緯糸、撚りや編み目を配置する。
---

# 織り組織と編み目

U に沿う経糸の間隔は V 上で測る。平織りは交互、綾織りは二本ずつ、朱子織りは五本のうち四本が表に来るか一周期を見る。編み目は折返し部の自己交差も調べる。大きな衣装は region_uv を撮影範囲に絞る。

```sh
astrally surface fiber build pattern close --lod macro
```

[実寸と入力形式](../../../docs/FiberProduction.md)と[共通の検証スクリプト](../../../examples/fiber/study.py)を参照する。
