# 原画と3Dの複数視点照合

`astrally direct cut-report --checks checks.json --out NEW_REVIEW --require-alignment-pass`

既存の `artwork`、`phases` の診断に任意で追加する。画面上で位置を当て直したり、原画に合うフレームを探索したりしない。別角度の成功で不合格部位を埋めない。数値の合格は指定された原画・部位・カメラでの幾何の合格のみであり、監督承認は常に別 (`pending`)。フラグ付きでは不合格・未確認の場合に終了1となるが、測定できた証拠は書き出す。入力破損や非対応シーンはエラーで止まり、完成したように見える出力を置かない。MCP ではこの入力を実行しない。

## 用意するもの

- 1つのローカル保存済み Blender シーン、正方ピクセル・100%・フルフレーム、フレーム番号・レート・制作カメラと別方向のホールドアウトカメラ。全カメラで同じ評価済みポーズを使う。追加の必須／診断カメラは `required`／`diagnostic`。ホールドアウト原画はカメラ・モデルを合わせるのに使っていないものを用意する。透視を含む組では視線角度に加えて撮影中心の距離も必要。
- 各ビューの承認済み RGB/RGBA PNG、部位別の可視支持領域を白255・背景0で手書き／凍結した1-bitまたは8-bitグレーPNG。全部フルサイズ。素材ごとの SHA-256 は `shasum -a 256 FILE` などで求める。出力座標は左上原点、画素中心は `(n + 0.5)`。合否やカメラを候補キャプチャ後に当て直さない。
- Blender のオブジェクト名、またはオブジェクト名＋評価後マテリアル名で意味付き領域を宣言する。手首などの位置は固定名の Empty、ボーン頭、または評価済みポリゴンのトポロジーピン付き頂点。`pose_sha256` は評価済み頂点・面・部位ID・特徴点の証拠であり、原画の代用ではない。

作業用の `checks.json` の `alignment` 例。値・座標・閾値は例示。必須の制作／ホールドアウト双方を実素材で記述し、各視点で全てのバインド済み部位の可視性を宣言する。

```text
cut, fps, start, endExclusive              既存 cut-report と同じ
alignment
  source: {path: "shot.blend", sha256: ...}
  scene: "Scene", view_layer: "ViewLayer", character: "Kanon"
  frame: 7, time: "fixed", blender_frame_offset: 0, subframe: 0
  canvas: [1920, 1080], scale_px: 300
  min_angle_degrees: 15, min_perspective_baseline_bu: 0.05
  opaque_geometry: true
  bindings: {cuff: [{object: "Sleeve", material: "Cuff"}]}
  landmarks: {seam: {object: "CuffSeamSurfaceMarker"}}
  views:
    front:
      role: "production", camera: "Production"
      artwork: {path: "front.png", sha256: ...}
      parts:
        cuff:
          visibility: "visible"
          mask: {path: "front-cuff.png", sha256: ...}
          roi: [790, 420, 180, 190]             # 任意、[x,y,width,height]
          limits: {min_iou: 0.98, max_boundary_p95_px: 1,
                   max_boundary_px: 3, max_excess_fraction: 0.02, max_missing_fraction: 0.02}
          landmarks:
            seam: {xy: [817.25, 505.75], max_error_px: 1, max_surface_depth_error_bu: 0.001}
    oblique: {role: "holdout", camera: "Oblique", artwork: ..., parts: ...}
```

`time: "phase"` では従来の `phases` と両方のテイク（`[TAKE] --reference PREVIOUS`）を指定。選ばれた新版フレームに明示したオフセットを足した時刻で Blender を評価する。原画フレーム・位相・新版フレーム・実 Blender 時刻を別々に記録する。受入視点の候補キャプチャを手製の PNG や以前の実行で置き換える経路はない。

`visible` と `partial` は原画マスクと閾値が必須。輪郭・IoU・欠落／過剰・ROI外・画面4辺を独立に評価する。`hidden` は当該部位単体では画面に投影でき、他の面の手前には1画素も出ないことが必要。単体でも投影できなければ未確認。`not_applicable` は一致の証拠に数えない。視点の `order` に `{front, back, region: {path, sha256}, min_front_fraction, max_back_fraction}` を追加すると、指定した領域を両部位の単独投影がすべて覆うことと、表側IDを確認する。未識別の遮蔽物も可視IDを遮る。

特徴点は投影誤差に加え、同じBVHからその位置で最初に見える面と部位IDを検証する。Empty／頂点は深さも照合し、ボーン頭は外皮の表面点には置き換えない。正面と斜めで意図的に表情が異なる場合は、それぞれの承認済み原画をそのまま目標とする。例外が必要な場合のみ、該当特徴点の `exaggeration: {artwork_sha256, approved_by, reason, delta_px, tolerance_px}` を凍結し、符号付きの差と通常判定も残す。例外欄で遮蔽・部位・深さ・輪郭・画面外の失敗は消せない。生成先の `alignment/<view>/<part>/overlay.png` と表示専用クロップは、灰＝一致、桃＝原画のみ、水色＝候補のみ。評価自体はフルフレーム。

## 適用外

初版は同一の Blender 評価済みメッシュを使う、CPU上の不透明面・可視ID用の幾何パス。実レンダーと同じ美術画像を出すものではない。`opaque_geometry: true` は作業者の宣言で、自動の素材透過検査ではない。透明髪、輪郭線／合成が作る部位、レンダー設定でだけ変形する形状、外部リンク・FLUID/CLOTH等のキャッシュ、評価時インスタンスなどはこの経路で認定しない。検証対象の不透明なローカル保存版を分けて用意する。制作中のファイルは保存しない。Metal／Cycles本番、色・質感、芝居、全フレームの品質は別に確認する。
