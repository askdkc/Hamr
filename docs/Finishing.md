# 彩色・撮影・本編集・納品

`astrally finish` は既存のワールドから取り出した連番、原画、色指定、音声を読み、
工程ごとに新しいディレクトリへ保存する。原画、ワールド、シミュレーション、従来の
`direct` や `movie` の納品条件には変更を加えない。カットの承認状態は引き継がない。
技術検査後も `review` は `pending` のまま。

## 最初の動作確認

Python 環境に `pip install -e '.[finish]'` で追加する。映像の書き出しと検査には
FFmpeg と ffprobe が必要。Metal のぼかしを使う場合は `.[finish,mlx]` を選ぶ。
リポジトリのルートから次のコマンドで、30秒、6カットの検査用チャートを作れる。
フォントの指定を省くと字幕は別ファイルだけに出る。

```sh
python tools/check_finish.py output/chart24 --fps 24 \
  --font '/System/Library/Fonts/ヒラギノ角ゴシック W4.ttc' \
  --profile prores-hq --profile ffv1 --profile h264
python tools/check_finish.py output/chart60 --fps 60 --profile hevc
python tools/check_finish.py output/chart120 --fps 120 --profile av1
astrally --json finish verify output/chart24/take output/chart24/encodes
python tools/benchmark_finish.py output/compute.json --metal
python -m pytest -q tests/test_finish.py tests/test_finish_contacts.py
```

検査用の円、格子、移動する縦線、フレーム番号、字幕と同期用の短音を使う。
各レートで位置を計算する。画面は320×180。実作品の画質や人物の動作を判定する素材には使わない。
`check.png` は各カットの確認画像。生成した `paint.json` と `edit.json` を個別に編集できる。

## 色台本と領域

```sh
astrally finish paint paint.json paint-a
astrally finish paint revised.json paint-b --reuse paint-a
```

```json
{
  "line": "ink/frame-{frame:06d}.png", "start": 0, "end": 48, "gap": 1,
  "palette": {
    "coat.base": "#846552", "coat.ink": "#352846",
    "coat.shadow.1": "#553F49", "coat.bounce": "#DCA588"
  },
  "regions": {
    "lead.coat": {
      "id": 17, "fill": "coat.base", "ink": "coat.ink",
      "seeds": {"0": [80, 146]},
      "shades": {"coat.shadow.1": "shade/{frame}.png", "coat.bounce": "bounce/{frame}.png"}
    }
  },
  "script": [
    {"start": 0, "name": "inside", "intent": "室内の落ち着き"},
    {"start": 24, "name": "sunset", "intent": "窓辺で赤みを増す",
     "overrides": {"coat.base": "#985F43"}}
  ]
}
```

パスの基準はレシピの隣。連番は `{frame}` または `{frame:06d}`、固定画像はファイル名だけ。
線・マスクは同寸の8ビットグレースケールPNG。白が線または対象部、黒が透明。
輪郭は画面の端から離す。`gap` は水平・垂直の短い切れ目を内部でつなぐ上限画素数。
補正画素数と部位面積を `colors.json` で確認する。

部位ごとに1〜65535の固定IDを割り当てる。色IDを別に持つため複数部位で色を共有できる。
最初のコマは領域内の座標か `mask` を指定する。次のコマでは前の領域が過半を占める場合に
追跡する。重なりが不十分な箇所には追加の座標を置く。意図的な切り替えは
`"resets": [24]` のように宣言し、そのコマで全領域を再指定する。部位数が変わる区間は分ける。
マスクは境界検査も兼ねる。影同士の重なりや越境、漏れ、前コマとのID矛盾はエラーになる。
`reference` を指定すると承認済みの彩色連番とRGBAを全画素照合する。
同じ部位の内部にある共通画素について、隣接コマのRGB最大差と変化画素数を記録する。
色台本の切り替えとリセットは比較から除く。静止色の検査には `"max_color_delta": 0` を指定できる。
この場合に影が動くと差が出る。共通画素がない場合も検査を止める。
色だけ変えた場合、`indices/*.npz` の領域配列を再利用する。PNGだけを後から加工しない。

## 編集と撮影

```sh
astrally finish render edit.json take-a
astrally finish revise edit.json edit-b.json --changes changes.json
astrally finish render edit-b.json take-b --reuse take-a
```

```json
{
  "fps": "24000/1001", "size": [1920, 1080],
  "clips": [
    {"id": "wide", "start": 0, "end": 48, "nodes": [
      {"id": "bg", "op": "source", "source": "cg/frame-{frame:06d}.exr"},
      {"id": "cel", "op": "source", "source": "paint-a/frame-{frame:06d}.png"},
      {"id": "plate", "op": "over", "base": "bg", "layer": "cel"},
      {"id": "light", "op": "transmission", "base": "plate", "mask": "light.png",
       "protect": "ink/frame-{frame:06d}.png", "strength": 0.12, "sigma": 6}
    ]},
    {"id": "close", "start": 42, "end": 96, "first": 10, "transition": "dissolve",
     "nodes": [{"id": "plate", "op": "source", "source": "close/frame-{frame:06d}.png"}]}
  ],
  "audio": [{"stem": "dialogue", "path": "line.wav", "start": 4, "end": 32, "delay": 10}],
  "font": "fonts/approved.ttc",
  "titles": [{"start": 4, "end": 32, "text": "夕暮れ", "ruby": "ゆうぐれ", "size": 42}],
  "grade": [{"id": "final", "op": "lut", "base": "edit", "field": "grade.cube"}]
}
```

- 区間はすべて開始を含み終了を含まない。時刻は整数フレーム、fpsと速度は有理数の文字列。
  `track` は0から順に上へ合成する。0は全尺必須。同一トラックの重なりは3コマ以上、
  後続側で `dissolve`、`wipe`、`dip` を指定。重ならない場合は `cut`。
  `fade_in` と `fade_out` はフレーム数。意図した黒と止めは
  `"black": [{"start": 0, "end": 1}]`、`"holds": [{"start": 1, "end": 4}]` で明示する。
- `first` は素材の先頭番号。`speed` は例えば `"1/2"`、`"0"`、`"-1"`。
  `ramp` は終端速度。各位置の小数部を切り捨てて元コマを選ぶ。音声は独立して指定する。
  素材の不足を補間しない。ネイティブの高fpsには同レートの元連番を使う。
- `changes.json` は例として
  `{"changes":[{"op":"slip","clip":"close","frames":2}]}`。
  `split` は絶対フレームと新しい `right` ID、ほかは符号付きの差分を取る。
  `trim` は終点、`roll` は次との境界、`slide` は前後の境界、`slip` は素材番号を動かす。
  `ripple` は主トラックの終点以降の映像、字幕、音声と検査区間も一緒にずらす。
  境界をまたぐ音声などは先に分ける。複雑な速度・重なりのハンドルは元JSONで編集する。
- `--proxy` は `proxy_size` を使う。カットに低解像度の `proxy_nodes`、または各入力に
  `proxy` を設定する。マスク、深度、最終補正も同寸が必要。プロキシは納品できない。
- ノードは依存順に並べ、末尾を出力する。`base` は先行ノードのID。全編の `grade` では
  `edit` が合成済み映像。カット内のパスは素材番号、全編のパスは編集番号で展開する。
  `--reuse` は同じカットID・素材番号・設定・入力ハッシュ・デバイスの撮影結果を再利用する。
  音声と字幕、編集後の合成は再計算する。元のワールドへの書き戻しは行わない。

### 画素の扱い

PNGはsRGB、EXRはシーンリニアのRGBまたはRGBA。入力はストレートアルファ。
作業空間はリニアsRGBを基準に、必要な色域変換を明示する。ガンマやトーンマップの自動追加はない。
`mask` は効果または発光源の範囲、`protect` は効果を受けない線などの範囲。
`strength` は差分の倍率、`rgb` は3成分の係数。`--device metal` はMLXでガウス畳み込みを
実行する。OCIO、入出力、再マッピングなどはCPUを使う。

| op | 補助入力と動作 |
| --- | --- |
| diffusion / focus | マスク内の拡散。focusは深度と `threshold` の距離で混合 |
| bloom / halation | 輝度しきい値を超えたマスク内の光を3段階または単一半径で拡散 |
| transmission / contact | 指定マスクの光を加算、または接地部を減光 |
| rays / rim / flare | `center` の正規化座標から放射状の光、輪郭光、発光点を生成 |
| fog / motion | 奥行きに応じた散乱、または動きベクトルに沿った9点露光 |
| grain | 素材フレーム番号で固定したノイズ |
| grade / lut / ocio | RGB倍率、OCIO対応のLUT、設定ファイルと `src_space`・`dst_space` による変換 |

最後の3種類だけは全体に適用できる。他はマスク必須。`sigma` はぼかしの標準偏差を画素で指定し、
霧では深度の減衰距離を指定する。`field` に深度なら H×W、動きなら H×W×2 の数値NPY、
LUTやOCIOなら各ファイルのパスを与える。モーションはXY画素単位。被写界深度は近似で、
隠れている背景の復元や複数の焦点面の再構成は行わない。

### 音・字幕・交換

音声は48 kHz、16/24/32ビット整数PCM、モノまたはステレオのWAV。区間境界ごとに
絶対サンプル位置を丸める。`offset` は素材の読み始め、`delay` は開始からの遅延でともに
サンプル単位。終点は固定。`gain` は線形倍率。ステムとミックスのクリップを拒否する。
`mix.wav` とステム別WAVは24ビットステレオ。

`titles` は `x`、`y` に画面内の比率を指定する。`vertical` は文字単位の縦組み、
`ruby` は行全体の読み、`roll` は縦スクロール。`burn:false` は別ファイルのみ。
禁則処理や縦用字形の自動選択には未対応。SRTは本文、WebVTTはルビと縦指定、ASSは位置と
文字サイズを記録する。表示の一致が必要な場合は焼き込みを確認する。
OTIOには時間を確定したEXR連番を編集点で分けて載せ、個別のステムを音声トラックに置く。
元のノードと速度情報はメタデータにも保存する。再編集の原本はJSON。外部OTIOの読み込みは未対応。

## マスターと納品検査

```sh
astrally finish deliver take-b files --profile prores-hq --profile ffv1 --profile h264
astrally finish verify take-b files
astrally finish cinema take-b cinema --name Sample --ratio 185
```

`shots/` と `master/` はRGBA半精度EXR。`frames.json` に各コマの素材番号、音声位置、
範囲外画素数と透明画素数を残す。未指定の黒・重複は終了コード1で報告し、その版の納品を止める。
入力不備や処理失敗は2。成功は0。`report.json` は入力・成果物のSHA-256、経過時間、
再利用件数を持つ。元ファイルと記録を一緒に保管する。

- `ffv1` は表示用16ビットRGBAの可逆MKV。EXRのHDR値は元の連番に保存する。
- `prores-hq`、`prores-4444`、`prores-xq`、`dnxhr-hqx`、`dnxhr-444` はMOVとPCM。
  透過はFFV1とProRes 4444系で扱う。
- `h264`、`hevc`、`av1` はMP4とAAC。HEVCとAV1は10ビット。
  H.264とHEVCに限り `--videotoolbox` を選べる。エンコーダの利用可否はローカルのFFmpegに依存する。
- 動画の出力はSDRで、原色はBT.709、伝達はsRGB。範囲外の値は明示的にグレーディングする。
  自動クリップやHDR10のタグ付けは行わない。全尺の時刻、形式、色、音声、字幕のパケット、
  意図しない黒と重複を調べ、PCMとFFV1は復号データを照合する。視聴による判断は別途必要。
- 劇場用は別工程。整数fpsの短編を対象にDCP-o-maticの `dcpomatic2_create` と
  `dcpomatic2_cli` を使い、SMPTE形式で作成する。比率は185または239。
  libdcpの `dcpverify` とCPLのリール別映像・音声尺の照合を必須とする。
  外部ツールがない場合は停止する。劇場での色、チャンネル割当、実上映の検証は別に行う。

## 物理ワールド

`direct world` の既存の `characters.<id>.surface` に `"quality":"precise","friction":0.25`
を追加すると、毛髪頂点・区間中点と移動する布三角形で、厚みを考慮した連続衝突判定と
接線方向の摩擦補正を行う。既定は `preview`、摩擦0。拡張接触はCPUまたはMetalで利用できる。
Metalは法線拘束を計算し、候補探索、連続判定、摩擦はホスト側に残る。

ワールドの最上位に `patches` 配列を追加できる。各項目の `node` は既存ノード、
`faces_m` はローカル空間の三角形の配列。頂点の順で外側を指定する。
`thickness_m` を含む移動面を毛髪・布の頂点と照合する。手や環境などの面は運動学的に動く。
小道具を持たせる場合の例を示す。

```json
{
  "node": "prop", "faces_m": [[[0,0,0],[0.1,0,0],[0,0.1,0]]],
  "grip": {
    "start": 0, "endExclusive": 24, "tolerance_m": 0.001,
    "pads": [
      {"joint":"thumb","face":0,"bary":[0.8,0.1,0.1],"radius_m":0.008},
      {"joint":"index","face":0,"bary":[0.2,0.7,0.1],"radius_m":0.008},
      {"joint":"middle","face":0,"bary":[0.2,0.1,0.7],"radius_m":0.008}
    ]
  }
}
```

2本以上の指、同一直線上にない3点以上の指腹中心で、子ノードを持たない小道具の剛体姿勢を求める。
`offset_m` は各関節から指腹中心までのローカル変位。各コマの `grips` に残差を記録し、許容値を超えると停止する。
把持区間外の物体の運動はノードで指定する。自動IK、指の変形、手を離した後の動力学、
全要素の自己衝突は扱わない。

参考にした [OpenToonz の彩色](https://opentoonz.readthedocs.io/en/latest/painting_animation_levels.html)
は閉領域と輪郭のスタイルを分けて管理する。
[IPC](https://ipc-sim.github.io/) と [C-IPC](https://ipc-sim.github.io/C-IPC/) は
厚み、摩擦、異なる次元の接触を検討する際に参照した。今回の実装は既存の位置拘束法を拡張したもので、
IPCの障壁エネルギー最小化や全形状の非交差保証は含まない。

## Estimate storage and resume shot composites

```sh
astrally finish render edit.json takes/one --checkpoint work/cache --estimate
astrally finish render edit.json takes/one --checkpoint work/cache
```

The estimate groups raw half-float RGBA shot and master frames, optional
cache copies and 24-bit stereo PCM by filesystem. It makes no writes.
Compression, metadata, duplicate source exposures, existing cache entries
and delivery formats can change the actual peak. Check free space again
before encoding.

Use a dedicated cache directory separate from the take. An interrupted
render can repeat the second command while the output directory is absent.
After a completed take choose a fresh output path. The cache stores decoded
and verified shot EXRs with receipts keyed by input content, frame, node
settings, device, proxy mode and dimensions. A missing or damaged entry is
rebuilt. Shared shot inputs can hit the same entry. Master composition,
grading, titles and audio run again. This cache does not resume simulations
or delete old takes.

See [event review](EventReview.md) for comparing source cels and final edit
samples. To reproduce the scheduling benchmark, export the trusted pre-change
`src/astrally/finish/timeline.py` to a separate file and run
`python tools/benchmark_edit_schedule.py /path/to/baseline.py`.
