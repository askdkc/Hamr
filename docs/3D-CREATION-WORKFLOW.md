# 3D creation workflow

原画を承認したら、部品ごとに寸法、変形の有無、接続先、カメラの最接近距離を決める。
同じステージでも、床の反復部材とマイクの筐体は Sculta、歌い手の身体、髪、衣装、口の動きは Blender で作る。
留め具は Sculta で形を作り、Blender で衣装への取り付けと変形時の接触を確認する。
承認済みの身体やリグは保存済みのマスターを再利用する。

## 部品表を作る

| `kind` | 制作工程 | 重点的に見る箇所 |
| --- | --- | --- |
| `mechanical`, `architecture`, `prop` | Sculta → Blender | 筐体や配管の肉厚、穴、面取り、部材の継ぎ目、縮尺 |
| `accessory` | Sculta → Blender で取り付け | 金具や宝飾の接点、屈曲時の貫通、反射 |
| `vehicle` | Blender | 外装の曲面とハイライトの連続性。規格部品は別に分ける |
| `character`, `face`, `hair`, `cloth` | Blender | 全身8方向、顔の斜めと側面、生え際、布の輪郭、変形 |
| `nature`, `fx` | Blender | 植生の分布、地形の視差、水・煙・発光の時間変化 |
| `rig`, `shot` | Blender | 関節、接地、カメラ移動、光と影、カットのつながり |

以下を `parts.json` に保存する。計画時は `kind` だけでもよい。
`--plan` は担当と確認項目を表示する。ファイルの検査や Blender の起動は行わない。

```json
{
  "version": "astrally.creation/1",
  "parts": {
    "floor": {
      "kind": "architecture",
      "source": "floor.sculta",
      "size_m": [1, 0.5, 0.04],
      "positions_m": [[0, 0, 0], [1, 0, 0], [2, 0, 0]]
    }
  }
}
```

```sh
astrally --json create-3d parts.json --plan
sculta spec
printf '%s\n' 'units("mm")' 'floor=box(1000,500,40)' > floor.sculta
astrally --json create-3d parts.json -o stage-01.blend
```

## 既存のシーンに組み込む

`version` と同じ階層に `"master": "performer.blend"` を追加し、
`parts` に `"singer": {"kind": "character", "objects": ["Body", "Rig"]}`
を追加する。名前は保存済みのアクティブシーンに合わせる。既に仕上げた部品には
種類を問わず `objects` を指定する。元のシーン全体を保持し、指定したオブジェクトの型、
ボーン名、シェイプキー名、材質スロット名、アクション名を再読込時に照合する。
キャラクターの新規造形や自動バインドは行わない。リンク先のライブラリや素材は別途保管する。

- 入力は部品表のディレクトリ内の相対パス。出力は新しい `.blend` にする。
  再試行は同じマスターから始めて、以前の配置を二重に取り込まない。
- Sculta はスクリプトごとに1回だけ、全体を厳密モードで生成する。
  [隣接する PBR 設定](Sculta.md#pbr-texture-maps)を利用できる。
  リグ付きの `.transfer.glb` は単体の `astrally model` で検証してからマスターで管理する。
  完成した Blender シーンを Sculta に戻すと、リグ、アニメーション、法線マップなどを失うおそれがある。
- `size_m` は配置前のアセンブリ全体の軸に沿った外寸。Blender の X、Y、Z 順にメートルで指定する。
  `tolerance_m` の既定値は 0.0001 m。シーンの単位スケールは 1 にする。
  `positions_m` は原点からの平行移動で、省略時は原点に1個置く。
  同一ファイルを参照する配置はコレクションを共有する。個別の形状変更には別の原本を使う。
- 開いた面、巻き方向の不整合、非多様体、退化面、正の体積を持たない形状、近似ブーリアンは差し戻す。
  Blender を1回起動して組み立て、保存後に開き直して外寸と配置を確認する。
  不合格なら出力を確定しない。Sculta の `solids` 内の寸法は原本の単位、
  `reopened.size_m` はメートル。外寸だけでは穴径、内部の隙間や干渉を保証できない。
  `section` や `clearance` と断面の目視で確認する。

## 仕上げと計測

`visual_review: pending` は目視確認が残っている状態。
[Blender 工程](../.agents/skills/astrally-blender-workflow/SKILL.md)で法線、UV、接点を点検し、
[表面の再照明](SurfaceProduction.md#artwork-to-3d)と動作確認に進む。
セル調なら Eevee、光の輸送を重視する場合は Cycles を候補にして、同じカメラと時刻で比較する。
既存の World や Metal の制作指定を維持する。
[原画照合・原動画比較・独立審査](../AGENTS.md)を経て本番に進む。

チェックアウトで `.venv/bin/python tools/benchmark_creation.py --count 500` を実行すると、
同じ GLB の反復読込とコレクション共有を比較できる。各方式で Sculta を1回、Blender を1回起動し、
形状生成から保存・再読込までを測る。別プロセスで両方の配置、外寸、面数、材質の有無を確認する。
反復回数の削減と実時間の倍率を分ける。最終レンダーは計測に含まない。

制作全体を比較するときは同じ仕様、原画、照明、解像度、時刻、機材を固定する。
Sculta CLI の形状生成、Blender CLI、常駐 Blender＋MCP、両ツール併用を分けて記録し、
形状のみの結果は同じ形状工程で比較する。初回と再実行を分け、ピークメモリ、入出力トークン、
ツール呼び出し、修正回数、寸法誤差、画面上の不具合、承認までの総時間を残す。未測定は空欄にする。
