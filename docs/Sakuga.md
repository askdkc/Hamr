# JAPANIMATION の原画拘束付き変形

[インストール後の準備と作品に依存しない試作](SakugaTools.md)を先に確認する。Endroll の原画、モデル、検証済みテイクは別途必要。

`astrally direct sakuga` は既存の 120 Hz world から人物の透過 PNG を直接生成する試写用コマンド。
元の 240 Hz 物理計算と編集時刻を使う。60 fps では偶数 tick を描画する。
フレーム生成速度や作品の合否を指定するオプションではない。

## 全身の多視点登録と Endroll の試写

元のロックは上書きしない。Endroll のシート専用の切り出し、断面と骨格の初期値を使う。
Blender 5.3、OpenCV、C++20 が必要。原画の再登録と3Dの検査は独立した工程。

```sh
original="${ENDROLL_ART:?set ENDROLL_ART}"
review="${ENDROLL_REVIEW:?set ENDROLL_REVIEW}"
out=build/sakuga-body-new
python tools/japanimation/endroll_body.py "$original" "$out/sources"
python tools/japanimation/endroll_sections.py "$out/sources"
for actor in akari nagi ritsu
do
  blender -b --factory-startup --python-exit-code 1 \
    -P tools/japanimation/endroll_blender.py -- "$out/sources" "$out/models" "$actor"
done
python tools/japanimation/review_endroll_body.py "$out/models" "$out/sources"
python tools/japanimation/endroll_sakuga.py "$review" "$out/rig" --bodies "$out/sources"
```

続いて下の shot と rate のループを実行する。各キャラクターの sections.json は
頭頂から足元を 620 単位にそろえた断面設定。1.65 m は作業用の仮の身長。
各行の順は上からの位置、左右中心、奥行き中心、左右半径、奥行き半径。
ボーン、手指、袖の裏地、髪を編集し、別の出力先へモデルと試写を再生成する。
Blender のフレーム 1〜8 は正面から45度ごとの登録確認用。実際のカットの時刻とは別。
メッシュの view_bits はその面を確認した方向のビット列。source_方向名 はその方向で
使うテクスチャ番号。番号は正面から1〜8で、観測のない面の0には推定色が入る。
設定画に残った照明や陰影も投影するため、再照明用の物性は未確定。

人物の試写は同じ断面データに紐づけた原画メッシュを使う。Blender で手作業で変更した
頂点を自動転送する機能はない。body.surfaces は部品名から断面名への対応。
body.scale は画面内の頭の高さから選んだ倍率で、body.sha256 は断面ファイルのハッシュ。
断面の厚みから相対深度を求め、関節に沿った重みを局所半径で調整する。
同じ部品で往復誤差が小さい線の特徴点と、法線方向の合う輪郭点を三角形に付け、
物理ガイドと作画のずれを ARAP の拘束にする。フレームの描画には元の色面を使う。

limbs[].select_by_angle を有効にすると、部品の構成が同じ隣接原画で、対象の全関節が
次の原画から1メッシュ間隔以内に入り、かつ屈曲方向が次に近い場合に次の登録を使う。
このとき同じ人物の全レイヤーを一緒に切り替える。時刻、関節の軌道、原画時刻は維持する。
中間コマだけで、同じ腕の内部で閉じた小さな透明領域を局所の色で補う。
inferred_skin_px は補った元テクスチャの画素数。承認のない補完としてレビューに残す。
切り替え時の履歴を無効にするため、時間残差は有効な組数と併記する。

並列描画と圧縮保存のキューは画像サイズで制限する。solve_worker_sum と draw_worker_sum は
ワーカーの時間の合計。take_before_report は入力検査から PNG と任意の履歴出力、
再検査までの経過秒数。world の再計算、撮影、動画のエンコードには別の計測が必要。

## 断面未登録の既存手順と共通の描画ループ

リポジトリのルートで実行する。C++20、NumPy、Pillow と既存の world、parts が必要。
Metal は macOS の GPU が使える環境で指定する。CPU で履歴を検査する場合は
`--temporal cpu` に変更する。履歴不要時はオプションを省略できる。

```sh
review="${ENDROLL_REVIEW:?set ENDROLL_REVIEW}"
out=build/sakuga-new
python tools/japanimation/endroll_sakuga.py "$review" "$out/rig"
for shot in action line run
do
  for rate in 60 120
  do
    astrally direct sakuga "$out/rig/$shot.json" "$out/final$rate-$shot" \
      --world "$review/bound120-$shot" --native "$rate" --temporal metal
    astrally direct temporal-quality "$out/final$rate-$shot"
  done
done
```

出力は人物のみ。撮影、音声、字幕は既存の編集工程で合わせる。Endroll では元の
`studio/trial.mm`、`studio/light.metal`、`studio/shots` を同じ時刻で使う。
一般の hybrid は world と出力の全区間と fps が一致する場合のみ登録できる。
今回の部分試写は専用の撮影処理を使う。合成後の各 1.5 秒を `sakuga60.mp4` と
`sakuga120.mp4` に保存する。既存の比較版と同じ 1280×720、10 秒、20 秒、24 秒から
各 0.5 秒の順とし、音声トラックを引き継ぐ。OpenCV と ffmpeg で照合する。

```sh
python tools/japanimation/review_sakuga.py "$review" "$out" > "$out/audit.json"
```

## 原画と立体の対応

マスター JSON の `world_sha256` は world の report.json に対応する。
`start` と `endExclusive` は元の編集 fps で指定する。区間外の前後の原画も world に含める。
`joints` の順番が頂点番号になる。`faces` は画像座標で正の符号付き面積を持つ三角形。
DQS 用の頂点以外は world の drawing_px とカメラ深度を使用する。
`drawings` は編集フレーム `frame`、parts フォルダ `parts`、その report.json の
`sha256` を持つ。相対パスはマスターの親基準。parts の recipe.guide と backing も
この基準で解決する。原画用ガイド内のパスはガイド基準。

- 原画を切り替える時点で描き直しとして履歴を切る。60 fps の格子外のキーは次の
  表示時刻に露出する。動きは実際の出力時刻を使う。前後のキーで消える部品は
  `absent` に明記する。非表示を意図していない部品の画面外移動は unseen_parts で点検する。
- `skin` は頂点名から初回原画のワールド座標 `position_m` と骨名別の正の
  `weights` への対応。各骨の 3D 剛体変換を初回から相対化し、双対クォータニオンで
  混合して投影する。例は `"wrist_edge":{"position_m":[0.2,0.3,0.1],"weights":{"forearm":0.7,"hand":0.3}}`。
- `shapes` は補正名ごとの記録。kind が pose なら joints は 3 関節で、符号付きの
  投影曲げ角を使う。view は頭などの 1 関節で、骨の局所空間の視点方位を使う。
  center_deg と radius_deg が補正の中心と影響範囲。art は角度に依存しない。
  `strength` は定数または既存の Key 配列。`exposure_ticks` は強さの更新間隔。
  `delta_px` は頂点名ごとの画像座標の補正。補正込みの各原画姿勢を UV の基準にする。
- `strokes` の ID ごとに part、weight を与える。各 drawing.contours に同じ ID で
  既定では同順、同数の対応点を記入する。点数や向きが違う場合は
  [弧長による対応付け](SakugaTools.md)の samples を指定する。眼や口の内外線は別々に登録できる。
  `width` と `rgb` は指定部品に限定した中間コマの加筆。既定では加筆しない。
  自動抽出点には顔の上下の輪郭、関節軸上の対応点、毛髪などの8方向の支持点を含む。個別審査は必要。
- 通常の三角形では透視補正した点の対応から、輪郭誤差、隣接頂点の変位差、元の
  姿勢との差を最小化する。`fixed` はこの補正から除外する頂点。
  `charts` は描画面ごとの部品名配列。`face_charts` で各三角形の描画面を指定し、
  重なりは奥行きで解く。背面は別の面に登録した承認済み backing を要する。
  未観測の面は推測しない。境界を接続する面では同じ頂点番号を使う。
- 1 面の原画では `material_pitch` をピクセルで指定できる。アルファのあるセルに
  三角形を作り、関節と輪郭の目標を使って C++ の ARAP で局所回転と頂点位置を交互に解く。
  このモードの fixed は外枠など拘束点から除外する頂点。奥行きは有効な関節から推定する。
  `limbs` の chain は順序付きの関節名、parts は連動する部品名、blend_px は軸の混合幅。
  袖口、肘、手首、拳を同じメッシュで扱う。手の各指の動きには個別の原画と骨が要る。
- `follow` は頂点名ごとに root、particle、weight を指定する。既存の髪や布の投影済み
  attachment の根元相対変位から、両端の原画の間の線形変位を差し引いて加える。
  物理計算前の目標は world 側で編集し、変更後の world を再度ピン留めする。

## 検査範囲

原画の可視 RGBA と全アルファ、対応点、三角形の向き、部品 ID、奥行きと逆向き移動量を検査する。
`--temporal` の出力は既存の temporal-quality 形式。動きの残差は再投影できた画素に限る。
編集者は原画切替の直前直後も見る。接触部の隣接画素数は袖のずれや解剖学的な正しさを保証しない。
SSIM は旧版と同じ表示時刻の原版の輝度を使用し、0.95 未満を失敗として残す。
`approved_timestamp` は原画時刻かどうかを示す。時刻の異なる画素を合否の根拠に使わない。
未承認素材、視点間の不整合、指、髪と衣装の衝突、表情の演技、独立した目視評価は別途確認する。
