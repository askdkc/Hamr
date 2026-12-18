# 都市・景観のCG制作

[Cinematic City の制作事例](https://github.com/Prithvi-Web/cinematic-city-blender/tree/e507bb439a4e7f8b549265dad5738ed6b8b5b3d0)
から、カメラと大きな形を先に合わせ、距離別に作り込む手順を採用する。
完成済みのマンハッタンモデルや映像は同梱しない。

| 段階 | 造形と検査 |
| --- | --- |
| 構図・カメラ | 原画または許可された素材を固定。尺、投影、近景・中景・遠景の位置を決める。実写に合わせるなら[実写再構築](FootageReconstruction.md)でレンズ、カメラ、尺度を先に確認。 |
| 灰色の仮組み | 都市は道路、街区、入口、高さ。自然景観は地形断面、水面、高低差、植生帯。移動の始点・中間・終点と、脇から見た視点で輪郭、視差、遮蔽を確認。 |
| 部品と材質 | 近景は窓枠・手すり・枝など輪郭に出る形を立体化。中景は部品をインスタンス化し色や粗さを変える。遠景は影や反射に必要な奥行きを残し、映らない微細形状は省く。 |
| 光と動き | 太陽、空、大気の向きを揃える。霧・水蒸気は奥行きと光源を共有し、形を隠すために使わない。風・人・乗り物は共通の時間と世界座標で動かす。 |
| 検査と書き出し | 本番解像度の静止画を100%で検査してから、等速の全コマでちらつき・抜け・衝突・露出・切り替えを確認。長尺は再開可能な既存の書き出し手順を使用する。 |

[既存のプロシージャル部品と背景工程](ProceduralWorld.md)、
[ワールドのカメラ・接触・再開手順](WorldHarness.md)、
[既存の最終出力工程](Finishing.md)を使う。アニメの場合も背景を作画素材で
塗り潰さず、キャラクターと同じカメラ・接地面で合成する。

速度比較には入力、フレーム範囲、解像度、設定、GPU、キャッシュ有無を残す。
総時間と部品単位の時間は別にする。同一品質で分けて比較できない取組を
「高速化」とは判定しない。縮小プレビューを納品画質に算入しない。

配布物にも入っている編集用の[街区レシピ](../examples/procedural/cinematic-district.json)で
既存の生成ルートを試せる。これは画質見本ではなく、画角、街区の高さ、移動を
比較する仮組み。数値を編集してから同じ3視点で検査する。

```sh
SKILL="$(astrally docs skills astrally-cinematic-landscapes --path)"
ROOT="$(cd "$(dirname "$SKILL")/../../.." && pwd)"
astrally world generate "$ROOT/examples/procedural/cinematic-district.json" --coarse --out build/district
astrally world inspect build/district --all-views --times 0 0.5 --out build/district-check
```
