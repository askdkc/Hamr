# JAPANIMATION V3

[インストール後の準備と作品に依存しない試作](SakugaTools.md)を先に確認する。Endroll の原画、モデル、検証済みテイクは別途必要。

## 実装前の設計判定

第2版の sakuga._pose は1枚の key を返し、_render はその key のメッシュと色面を一緒に替える。
Domain は切り出しごとに頂点を振り直し、履歴は key の変更で途切れる。
立体の入力は断面であり、評価済みの Blender 頂点と線の永続的な対応がない。
そのため、既存ループの変更では原画を越えて同じ面を追跡できないと判断した。

V3 は独立した経路として実装する。第2版のコマンドと測定記録は維持する。
共有するのは元画像と物理の読込検証、数値計算、三角形描画等の下位機能に限る。
Blender の評価済み三角形、原画上の意味付き曲線、時間と可視性を別々に保存し、
前後から移動した線の対応点を共通の時刻で評価する。

設計資料は添付の Whited ほか「Computer-Assisted Animation of Line and Paint in Disney’s Paperman」
の第2節と第3節、および依頼文にある Rademacher の視点別補正の考え方。

## 既存の Endroll で再現する

Blender 5.3、C++20、OpenCV、NumPy、Pillow、FFmpeg を使う。Mac では Metal、
CPU 環境では `--device cpu` を選ぶ。次はリポジトリ直下での例。
入力の3体と各 shot の rig、部位別PNG、承認ガイド、120 Hz world が必要。
V2 の作り方は [Sakuga.md](Sakuga.md) を参照する。すべて新規ディレクトリに保存する。

```sh
v2=build/sakuga-multiview-review
root=build/v3-study
review="${ENDROLL_REVIEW:?set ENDROLL_REVIEW}"
original="${ENDROLL_ART:?set ENDROLL_ART}"
py=python
for shot in action line run
do
  actor=nagi
  if [ "$shot" = run ]; then actor=akari; fi
  geom="$root/geometry/$shot"
  world="$review/bound120-$shot"
  blender -b --factory-startup --disable-autoexec --python-exit-code 1 \
    -P tools/japanimation/v3_blender.py -- "$v2" "$world" "$actor" "$shot" "$geom"
  blender -b --factory-startup --disable-autoexec --python-exit-code 1 \
    -P tools/japanimation/v3_look.py -- "$geom" "$original" batch
  for rate in 60 120
  do
    astrally direct continuous "$v2/rigs/$shot.json" "$root/v3$rate-$shot" \
      --geometry "$geom" --world "$world" --native "$rate" --device metal
  done
done
for actor in akari nagi ritsu
do
  blender -b --factory-startup --disable-autoexec --python-exit-code 1 \
    -P tools/japanimation/v3_blender.py -- "$v2" "$review" "$actor" orbit "$root/geometry/$actor"
done
"$py" tools/japanimation/v3_stress.py "$root/geometry" "$root/stress"
"$py" tools/japanimation/review_v3.py "$original" "$root/geometry" "$root" \
  build/sakuga-v3-review/holdout "$root/qa.json"
"$py" tools/japanimation/benchmark_v3.py "$v2/rigs/run.json" "$root/geometry/run" \
  "$review/bound120-run" "$root/cpu.json"
"$py" tools/japanimation/benchmark_v3_physics.py "$review" "$root/contact.json"
```

`v3_blender.py` は3体のモデルと断面の命名、リングの対応、832角のカメラに依存する。
立体の rest pose と設定画用の形状キーを保持し、視点を周期的に補間する。
指は親骨を3節に分け、掌、指腹、前腕の捻り、肩の補正を別に設定した。
髪は既存の親子関係と保存済みのガイドを参照する。眼瞼とまつげの制御は左右別の
局所補正で、眼球やまつげを独立した立体として作り直す工程は未完了。

出力の editable.blend は接触キャッシュの前、animation.blend は後、
shot.blend は同じ頂点にショットの原画を登録した直接描画用。隣の MDD を両方とも残す。
キャッシュは編集時刻の評価結果を固定する。腕を編集したら editable.blend から
袖の拘束と頂点キャッシュを再生成する。直接描画は各ショット120 Hz。
軌道の変更や新しい角度には材質の再登録が必要になる。

## 作画・検査

各原画に同じ意味IDの閉曲線と一部の中心線を持つ。線の向きと始点を合わせ、
投影された部位上の三角形、重心座標、輪郭からの画面上の距離を記録する。
前後の頂点を直接評価するので、毎回画像を再サンプルして移流する誤差を避けられる。
前後から運んだ制御点を共通の時刻で線形結合し、両側の材料メッシュを拘束して描く。
眉、まつげ、ピンの中心線はサブピクセルで描き直す。全ての線が独立したベクターに
変換されたわけではない。既存の分離画を彩色・細部に使う。人物全体の一括切替を廃止し、
別々の色面を選ぶ。前髪と眉のように裏塗りを共有する部位は彩色の露出をそろえる。
色面ごとの切替と未観測面の推定が残る。オクルージョンの計測は投影した実メッシュ上、
2Dのレイヤー順はアニメの作画に従う。二つの輪郭は必ずしも一致しない。

`--events` の JSON は例えば `{"1200":{"mouth":1216}}` で口の色面の露出を指定する。
`--corrections` は `{"nagi/mouth/guide_mouth":{"1216":[...]}}` のように指定し、
配列に strokes.json の対応点数と同じ個数の [dx,dy] をピクセルで与える。
原画時刻と非表示の区間は編集できない。原画では補正がゼロに戻る。
strokes.json は実際に適用した時刻、入力した補正、部位ID、線と立体の対応を記録する。

- frames は人物RGBA。passes は部位ID、三角形ID、重心座標、深度、法線、順逆の移動量、
  可視・遮蔽・遮蔽解除マスク、輪郭と外側の帯。surface_id の0は背景。1以降は
  topology.npz の行番号+1。art_id は別の2D部位ID。bary_uv の2値を u,v とし、残りは 1-u-v。
  画面は左上原点で単位はピクセル、奥行きはメートル。先頭と末尾の存在しない履歴は無効。
- appearance は色面、陰影、ハイライト、線の差分とアルファ。RGBの再構成を検査する。
  絵から推定した編集用分解で、再照明用の測定済みアルベドではない。
- qa.json は総合点を作らない。原画時刻の可視画素、同時刻のマスク比較、
  前コマを移動補償した部位IoU、作画点、切替時の差、法線、接触を分けて収録する。
  法線の90度超の変化は要確認の候補であり、その数だけ反転した証拠ではない。
- 合成は既存の Endroll の trial.mm と light.metal を使う。旧版と同じ
  shot-RATE-SEC と direct-SEC の1280×720の撮影済みPNGを用意し、
  `tools/japanimation/v3_compare.py "$review/review-clips" "$v2" "$root"` で映像とSSIMを確認する。
  独立した中割りは評価限定。学習、登録、合格判定には用いない。
