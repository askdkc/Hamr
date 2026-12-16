---
name: astrally-cinematography
description: Astrally の撮影設計。シーンジャンル別にカメラワーク、照明配置、視角・入射角に応じた物理シェーダーとセル調の陰影を選び、動きの中で検証する。Use for shot planning, cinematography, lighting placement and view-dependent shading.
---

# カットごとに撮影を設計する

1. 演出指示から「いつ、何を初めて見せ、何を見続けてもらうか」を一文にする。承認済みの原画、画風、カメラ、尺、音、誇張、守る部位を固定する。新作や改訂では企画前から[映像レビュー](../astrally-cinematic-review/SKILL.md)と[CG 制作](../astrally-cg-production/SKILL.md)を適用する。
2. 制作指示に `scene_skills` があれば、`essence` と `shots` の当該 ID が指す `applications` を使う。`rigging.shots` に対象があれば、同梱の `rigging.guide` で動作を検査する。単独の依頼は `task` を見る。別のカットに移るたびに選び直す。なければ `astrally docs scene --task "夜の会話"` で取得する。CLI がない時は[研究のエッセンス](references/essence.md)と[該当ジャンルの応用](references/scenes.md)を読む。
3. 自動選択は日英の語句による候補。否定、比喩、別カットの指示を除き、合わなければ `astrally docs scene --genre dialogue --genre night` のように明示する。複合シーンでは芝居の目的を主にし、夜景などの条件を重ねる。矛盾する演出を折衷しない。未指定の芸術判断は監督に残す。
4. まず[構図](../blender-camera-framing/SKILL.md)と移動、次に[光源](../blender-lighting-lookdev/SKILL.md)、最後に[物理材質](../blender-pbr-materials/SKILL.md)または[セル調](../blender-stylized-npr/SKILL.md)を一条件ずつ比較する。接触やポーズの問題は[リギング](../astrally-rigging/SKILL.md)で切り分ける。ツールの保守や調査だけなら制作やレンダーを開始しない。
5. 案ごとに版、時刻、注目点、固定条件、変更値、採否と未確認点を記録する。[移動中の奥行き](../../../docs/WorldHarness.md#camera-motion-and-depth)と隣接カットを通して見直す。制作資料と選択理由はブラインド評価に渡さない。提案を承認や自動的なシーン変更として扱わない。
