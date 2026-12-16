# SkyChime R10 の Metal 後処理

R10 の素材を読み、別の出力先に 1920×1080 の `Master/SDR/*.png`、`Master/PQ/*.422`、`Master/exposures.json` を作る。既存の出力先には上書きしない。R10 の `src/finish.py final` に相当する範囲を処理する。Blender、編集、音声、動画エンコードは従来の工程で行う。

## 実行

Astrally のルートで次を実行する。出力先には未使用の名前を指定する。

```sh
R10=/Volumes/dkdata/Movies/SkyChime/Production/R10
.venv/bin/python -B tools/skychime/run.py "$R10" "$R10-Metal-next" --verify
```

- 既定では PNG のフィルターと圧縮を省く。800 枚で SDR は約 4.99 GB、PQ は約 6.64 GB。元の PNG 圧縮レベル 1 に戻す場合は `--compact` を付ける。
- `--frames 840 999 1000 1142` で指定したタイムライン番号だけを別フォルダに出力できる。C14 は 880〜1039 の全番号を使い、ほかは偶数のみ。部分出力は対応する露出記録だけを含む。
- `--verify` は保存後に入力側の `Master` と照合する。SDR の全チャンネル、PQ の Y、Cb、Cr 全サンプル、露出記録を比較する。差があれば終了コードは非ゼロとなる。差のある画像は `report.json` に異なるサンプル数と最大差を記録する。PNG ファイルの圧縮バイト列は比較しない。
- 既定の `--workers 5` ではフレームごとに独立した共有バッファを再利用する。メモリが少ない場合は並列数を下げる。

Apple M6、macOS、Command Line Tools、Astrally の Python 3.12 環境、OpenCV 5.1.0、NumPy 2.5.5、OpenEXR 3.5.5 で確認した。Metal へのアクセスが必要。R10 の Python とネイティブライブラリを読み込むため、信頼できる制作フォルダを指定する。元の R06、R09、R10 の相対配置を維持する。R10 固有の投影、レイヤー、画調を使うため、対応するソースのハッシュを起動時に確認する。他の版での動作は未検証。

## GPU用のアニメーション素材

`R10-Metal-04/skychime` には動きの指定をまとめた `motion.zip` を同梱する。`run.py` は同じディレクトリにあるファイルを自動で読み込む。リポジトリ側のコードでは次のように指定できる。

```sh
R10=/Volumes/dkdata/Movies/SkyChime/Production/R10
TRACKS="$R10-Metal-04/skychime/motion.zip"
.venv/bin/python -B tools/skychime/run.py "$R10" "$R10-Metal-check" --motion "$TRACKS" --frames 202 600 999 1000 1120 1360 --verify
```

- 表情セルは原画と同じ座標系で扱う。初回に元の C++ リグをサンプリングし、変化する画素の位置と各色の符号付き変化量を保存する。Metal の `morphCel` がこの差分を未加工の原画に加算し、カメラから投影する。口やまぶたの変形曲線の生成自体は CPU に残る。新しい表情を作る際は再生成が必要。
- 粒子の乱数列と三角関数の係数、発光とフェードの曲線、字幕の強度は初回に CPU で準備する。GPU が投影グリッドから発光点を読み、粒子の位置と有効範囲を計算する。タイルごとに描画 ID をビット列に記録し、昇順に展開するので、粒子が重なっても元の描画順を保てる。
- ファイルには投影後の絵、照明パス、完成した SDR・HDR 画像を含めない。生成にも照合用の完成原版を使わない。別の画角や照明でも投影と合成を再計算する。画素の完全一致を検証したのは R10 の既存カットのみ。
- 元の原画、リグ、時間指定や関連する実装が変わったときは、ハッシュの不一致を検出して停止する。信頼できる制作データだけを使用する。

再生成するには次のコマンドで新規のファイル名を指定する。同梱ファイルや `--motion` の指定がない場合、各フレームで CPU による準備からやり直す。

```sh
.venv/bin/python -B tools/skychime/motion.py "$R10" output/motion-new.zip
```

## ディスク入出力を除く描画速度

```sh
.venv/bin/python -B tools/skychime/compute.py "$R10" output/compute-run.json \
  --stride 1 --repeats 5 --backends cpu previous metal clip --motion "$TRACKS"
```

- `cpu` は R10 の元の CPU 実装。
- `previous` は前回保存した `R10-Metal-03/skychime`。照合したソースから別ライブラリをビルドする。`--previous DIR` で旧版の保存先を指定できる。
- `metal` は今回の版。表情リグのサンプリング、粒子と字幕の準備も各回の時間に含める。
- `clip` は今回の版で準備済みの素材を使う。レコードの取り出し、GPU への転送、表情差分の適用、粒子の座標計算と並べ替えは計測範囲に含む。素材の初回生成とファイルの読み込みは計測外。

5 ワーカーで 10 枚ずつ処理する。最初の組で各実装を 1 回ウォームアップし、実行順を回ごとに交代する。各組の実時間を合計し、1 回分の秒数とする。fps は全ワーカーを合わせた処理能力を示す。単一フレームの応答時間は別の指標になる。

入力の読み込みとデコード、共通の静止画像とマスクの準備、ビルドと初期化、出力の書き込み、動画エンコード、検証を除外する。Blender の間接照明は計算済みの EXR が入力となる。処理完了を待って計測を止め、各回の SDR・PQ・露出を原版と比較する。差があれば停止する。引数を省略すると CPU と新版の準備込みの 2 条件で 10 枚ごとに抽出した 80 枚を比較する。

## Metal の処理別計測

```sh
.venv/bin/python -B tools/skychime/gpu_profile.py "$R10" output/gpu-run.json --stride 10 --repeats 5
```

Metal のタイムスタンプカウンターが使える環境で実行する。計測時に限りカーネルごとにエンコーダーを分け、開始と終了を記録する。各フレーム内で同じ名前の処理時間をまとめ、繰り返しの中央値を取る。`mean_ms` は処理のないフレームをゼロとして全対象フレームで平均した値。`command` はコマンドバッファ全体の GPU 実行時間。実行区間は重なることがあり、個々の時間の合計とは異なる。通常の描画性能には計測を外した `compute.py` の値を使う。

## 入出力を含む再測定

```sh
.venv/bin/python -B -m pytest -q tools/skychime
.venv/bin/python -B tools/skychime/benchmark.py "$R10" "$R10-Metal-next" output/fast-run.json
.venv/bin/python -B tools/skychime/benchmark.py "$R10" "$R10-Metal-next" output/compact-run.json --compact
```

第 2 引数は既存の作業ディレクトリ、第 3 引数は新規の結果ファイル。既定のベンチマークは先頭から 10 枚ごとに全 20 カットの 80 枚を取り、元の CPU 版と Metal 版を交互に各 5 回実行する。`--stride 1` で全枚を測定できる。毎回入力画像と文字の Python キャッシュをクリアし、別の一時ディレクトリへ実際に書き込む。OS のファイルキャッシュは維持する。時間には読み込み、処理、両形式と露出記録の書き出しを含む。ビルド、起動、保存後の照合、一時ファイルの削除は除く。各回とも原版と照合してから一時出力を片付ける。
