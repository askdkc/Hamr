# 作画の試作と検証

インストール済みの環境を有効にして次を実行する。最初のコマンドは新しいディレクトリにガイドとツールをコピーする。既存のファイルは上書きしない。幾何学的な線の試験には C++20 コンパイラが必要。Blender、RIFE、Sculta、企画固有の原画は不要。

```sh
astrally docs sakuga study
cd study
python tools/japanimation/line_study.py line
astrally direct cut-report line
```

標準の試験では 64×64 の透過原画に幅 1px の赤い線を置く。半分に縮小して 1/16px ずつ動かし、両端を含む17枚を出力する。各コマのアルファ合計は 4096。自分の絵を使うには `python tools/japanimation/line_study.py trial --cel cel.png --scale 0.5` を実行する。比較用の画像全体が同じサイズになるように余白を残す。右端で画面外に出た部分は失われる。これは試作専用で、ハッシュは自動計算する。承認記録は発行しない。

## 作品ごとの入力

- `astrally check-env` は Blender、Sculta、rife-metal の検出結果を表示する。各エンジンの実行には対応機器や重みが別途必要。Blender 未導入の場合は終了コードが 1 でも上記の試験は可能。
- Endroll の手順には `ENDROLL_ART`（原画ディレクトリ）、`ENDROLL_REVIEW`（検証済みの world と素材のルート）、Fields には `RIFE_MODEL`（.rmw）を設定する。これらの素材や過去の build ディレクトリは配布しない。人物の部品名や断面を固定した endroll_* と v3_* は事例用。別作品の試作は上記または `direct motion` から始める。検証に使うネイティブコードは実行前に確認する。
- `direct sakuga` の strokes の width は 0〜64px、0.5 刻み。0 は位置合わせのみ。samples に 3〜512 を指定すると、各原画の同名ガイドを弧長で再サンプルして向きを合わせる。閉曲線には closed を true にする。同じ部品で自動対応を指定した線の交差や分岐を検出すると停止する。その箇所では samples を外して対応点を明記する。原画の画素からすべての線を推定する機能ではない。
- `direct motion` の hair の avoid は複数指定できる。各項目に同じボーン座標系の end を足すと center から end までがカプセルになる。repel に先に定義した束の ID を列挙すると、その束の各区間を障害物として扱う。2D の片方向の拘束で、Z 順は自動変更しない。
- `astrally eyes build eyes --left T19 --blink 0 0.5 1 --gaze 0 0 --gaze 0.06 0.02 --gaze 0.06 0.02` は目幅を単位として右と下を正とする。視線は全体に1組または各コマに1組。まぶたの曲線に虹彩とハイライトをクリップする。`--blender` は左右の眼球表面、虹彩、まつげをそれぞれ別オブジェクトにし、編集可能な形状キーを作る。目の開口部を曲面として扱うため、眼球の裏側や眼窩の形状は含まれない。

## 口パク

`astrally direct motion motion.json take --dialogue dialogue.json`。音声に合わせた元のフレーム番号を使い、終了は区間に含めない。口専用ボーン mouth の cels を空にし、承認済みの素材を次の形式で登録する。ファイルは motion.json 基準。例のハッシュと承認者は実際の記録に置き換える。a、i、u、e、o のうち使用する母音と closed を用意する。空白区間では閉じる。音声の自動認識は行わない。

```json
{
  "character": "lead", "fps": 24,
  "mouths": [{
    "bone": "mouth",
    "cels": {
      "closed": {"path":"closed.png","sha256":"<sha256>","approved_by":"<name>","pivot":[12,8],"z":5},
      "a": {"path":"a.png","sha256":"<sha256>","approved_by":"<name>","pivot":[12,8],"z":5}
    },
    "intervals": [{"start":12,"endExclusive":16,"vowel":"a"}]
  }]
}
```

## 光と質感

- hybrid の人物ごとに shadow、light、matte、normals のディレクトリを指定できる。プレートと同じ寸法とフレーム名の8ビット RGB PNG を置く。shadow は白で維持、黒で遮光。light と乗算し、アルファと奥行きは変えない。通常セルの max_scale を例えば 2 に設定すると、その倍率を超えたときだけ high_res ディレクトリの同名 RGBA 原画に切り替える。同じ構図と縦横比が必要。解像度不足なら停止する。投影済みセルは等倍で使う。
- プレートの各フレームと Metal の astrmesh/1 の source に同じ lighting を指定できる。例は `{"direction":[-0.63,-0.89,0.52],"shadow":[0.72,0.67,0.83],"rim":[1,0.9,0.8],"ramp":[-0.09,0.02]}`。方向は光源へ向かうベクトル。Metal はモデル座標、セルは画面右・下・手前。normals は各成分を −1〜1 から 0〜255 に変換する。continuous の診断付きテイクでは normals 省略時に保存済み法線を使う。Sakuga の透過原画には別途法線か light を用意する。Blender のシーンプロパティ astrally_key に Sun の名前を指定すると、プレート書き出し時にその方向をカメラ座標に変換する。Sun オブジェクトの astrally_shadow、astrally_rim、astrally_ramp で調整できる。
- 再構築時に appearance.atlas_size を指定すると、三角形ごとに余白付き UV を作り、可視テクセルを albedo.png に焼く。上限 2048、最低一辺5画素のタイルが必要。lights に加え shadows（L、線形透過率）、reflections（RGB、sRGB の加算光）に視点 ID ごとの file と sha256 を指定できる。登録した反射を線形光で引き、照明と影を補正した各視点の中央値を使う。未観測部は頂点色を補間し、余白を含む未観測数を記録する。光源や補助画像のない単一の絵からは顔料と照明を一意に分離できない。world には出力レポートの material と model を一緒に登録する。

## 判定と比較

`astrally direct cut-report take --reference reference` は同じカットのテイク間で、表示範囲の乗算済み RGB の平均絶対差、最も差が大きいコマ、作画キー数、余白や位置を除いた重複、連続重複、接点誤差を出す。時間パスがあれば線の時間誤差と細部も測る。`--clip take.mov --baseline old.mov --roi 20 20 128 128` を加えると髪の残差改善率を出す。時間と髪の検証には astrally[motion] が必要。null は未測定。目視の承認は自動化しない。

board fit と quality は暗い細線の幅の推定値、濃さの総量、線とシルエットの双方向平均距離を別に表示する。幅と総量は小さい方を大きい方で割る。初期90%での許容平均距離は線0.5px、外形1px。quality は95%を使う。顔と手などは品質計画の crops で矩形を指定する。写真の陰影や太い塗りを線と誤認する場合は元画像と領域を確認する。

新規の比較用 H.264 は yuv444p。旧 yuv420p 素材のみの編集は元の色差形式を維持する。混在する場合は原画から同じ形式で出力し直す。配信用プレビューは yuv420p、RGBA 一致の判定は PNG で行う。
