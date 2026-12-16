# JAPANIMATION キャラクター検証

[インストール後の準備と作品に依存しない試作](SakugaTools.md)を先に確認する。Endroll の原画、モデル、検証済みテイクは別途必要。

[合格済みの工程](SakugaFields.md)を保存したまま、4方式を比較する。既存の入力と出力は上書きしない。実験用のコードは `tools/japanimation` に置いた。

## 再現方法

Apple silicon、Blender 5.3、Swift、C++20、OpenCV、NumPy、Pillow、FFmpeg、libpng、RIFE-Metal v4.25 が必要。既存の Endroll 原画、撮影用の studio、120 Hz の world、V3 の editable.blend、合格版のレポートと動画を用意する。リポジトリのルートで実行する。出力先には未使用のディレクトリを指定する。スクリプトはローカルのスタジオのソースをコンパイルし、指定したライブラリを読み込む。信頼できる入力を使う。

```sh
bash tools/japanimation/run_quality_study.sh \
  "$PWD/build/new-quality-study" \
  "${ENDROLL_ART:?set ENDROLL_ART}" \
  "${ENDROLL_REVIEW:?set ENDROLL_REVIEW}" \
  "${RIFE_MODEL:?set RIFE_MODEL}" \
  "$PWD/build/sakuga-fields-review/fields.dylib"
```

`lock_study.py` は既存のロックがあれば照合する。初回は旧版の動画、診断、原画、コードのハッシュを記録する。過去の合格版は 0b0d1da。ローカルで作業中のファイルも含むので、内容を再現するときはファイル別ハッシュを優先する。生成済みの保管用コピーを検査するには次を使う。

```sh
study=build/sakuga-quality-study
python tools/japanimation/lock_study.py \
  "$study/frozen" "$study/frozen/art" "$study/frozen/stage" "$study/baseline.json"
```

## 方式と検査項目

- standalone は従来の RIFE-Metal 単体。透過原画から中割りを作る。
- registered は既存の合格版。作画エンジンと RIFE 由来の座標場を使う。
- geometry は新しいリグの三角形上で現在の点を原画時刻に投影する。深度が一致しない箇所は近くの有効な変位と部位の移動量で補う。RIFE を呼び出さない。
- mixed は RIFE の推定に、可視性と座標の整合度で重み付けした形状由来の移動量を加える。毛束の所有者を分け、線形光で色を補間する。新しい2方式では旧版のショット別肘曲線を使わない。

4方式とも同じシーン、時間、比較映像、撮影条件、評価用エンコーダーを使用する。追加の3方式は120 Hzから偶数時刻を取り出して60 Hzの人物レイヤーにする。60 Hzの撮影とエンコードは別に行う。独立した再描画による一致検査と区別する。

`verified-motion.json` の held 欄は中央の原画を入力から外した結果。登録済み方式でも、原画由来の肘補正が採点対象を漏らさないよう、ここだけは両端から計算した色と被覆率を評価する。既存のリグや3D軌道には制作時の原画情報が含まれ得る。独立した人間の作画承認には使わない。4本の追加カットには対応する3D登録がないため、原画を伏せる試験は standalone のみ。輪郭誤差は最寄りのエッジまでの距離で、意味上の対応を保証しない。

`joint_catalog.json` の各行は関節角度4値と9個の形状係数。補正は20頂点の断面リングに対応し、腕、手、指、袖のレスト形状に適用する。腕の曲げ、ひねり、カメラの方位、仰角を変えたら `joint_bake.py` で係数と接触キャッシュを再生成する。既存の補正形状・ウェイトを保持し、新しいキーは PSD. で始まる。値は検証用で、作画監督の承認は受けていない。

`stream_study.py` は人物を非圧縮で撮影プロセスに渡し、Metal から共有ピクセルバッファに書き込む。ハードウェア出力は無音の別試験。SSIM 採点には使わない。全工程の GPU 常駐や 500 倍の高速化は達成していない。

## 試写

`review/index.html` と同じフォルダにある MP4 を一緒に保つ。試写順は開くたびに変わる。60 Hz 環境では「60 fps・等速」と「120 fps → 60 fps・半速」を使い分ける。半速は全コマの検査用。120 Hz の等速視聴は別に記録する。保存した JSON はローカルにのみ残る。再生終了やドロップ数を人間の承認として扱わない。
