# 実写から背景を再構築する

スマホ映像に写った場所を、撮影カメラ付きの編集可能な Blender シーンに戻す。
既存の架空セットを作る場合は [都市・景観制作](CinematicLandscapes.md)。
人物、布、髪の動きを復元する手順ではない。衝突や重力は既存の物理工程に任せる。

```sh
SKILL="$(astrally docs skills astrally-blender-anything --path)"
TOOLS="$(dirname "$SKILL")/scripts"
# 承認済みの専用 Python 環境。Blender 5 と ffmpeg/ffprobe は既存環境を使用。
"$PYTHON" "$TOOLS/frames.py" extract footage.mp4 review-new/plates --fps 4
"$PYTHON" "$TOOLS/frames.py" grid review-new/plates review-new/grid.jpg 1 7 14
# review-new/scene.json を、同梱 references/scene-config.md に沿って作成。
"$PYTHON" "$TOOLS/solve_scene.py" review-new/scene.json review-new/solution.json
```

抽出先は必ず新規とする。抽出フレーム番号と原映像の時刻を記録し、4 fps の
作業用フレーム番号を納品タイムラインへ直接流用しない。圧縮画像で着手しても、
最終検査は原映像を使う。主点や画角の変化が大きければ区間を分け、同一点の
観測には反射、動く人、輪郭そのものを使わない。十分な視差がない場合は
追加撮影か測量を優先する。寸法既知のタイルなどと独立した寸法を一つずつ
用意できれば、前者で尺度を決め、後者で大きさを確かめられる。

ソルバー出力をもとに、`scripts/blender/kit.py` を使う読み取り可能な
シーンスクリプトを書き、空の Blender から別名の .blend を作る。
元の場所と差が残る箇所は、カメラ、形状、照明、露出のどの層が原因か分けて直す。
映像・マーク・解・編集可能なシーン・比較から、次を追跡できるようにする。

- フレームごとの観測数と再投影残差、未解決区間、実寸根拠と誤差。
- 面ごとの `measured` / `estimated` / `guessed` と観測元。
- 調整に使わなかった視点、パン・移動で新しく見える面、レンズと露出の違い。

既存のワールドには別コレクションとして取り込み、同じ原点・単位で
床、壁、段差を照合する。衝突プロキシは視覚用のメッシュから分け、
根拠の確認できた面だけ手元の [物理ワールド工程](WorldHarness.md) に登録する。
床の法線・高さ、壁の厚み、接地と遮蔽を実際のショットで確認する。
不明な奥行きはレビューを止める理由であり、衝突面を推定で確定する理由ではない。
私有空間の映像、位置、写り込んだ個人情報は既定で外部に送らない。
上流のレシピにある Windows 用 RealityScan は自動で起動しない。
