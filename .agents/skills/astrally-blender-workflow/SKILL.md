---
name: astrally-blender-workflow
description: Astrally の Blender 制作工程。MakeHuman の体型設計、Trimesh の形状検査、QuadriFlow のリトポロジー、BakeLab のベイク、Robust Weight Transfer のウェイト補間、Wiggle 2 の二次動作を、原画照合・演出・書き出し検証につなぐ。Use for character, garment, prop and shot handoffs.
---

# Astrally の Blender 制作工程

[原画の承認と照合](../../../AGENTS.md)を先に済ませる。
[部品ごとの担当](../astrally-3d-engine-routing/SKILL.md)を決め、寸法で定義できる部品は
[3D creation workflow](../../../docs/3D-CREATION-WORKFLOW.md) でマスターの作業用コピーに配置する。
下の工程は対象に合わせて選ぶ。
例えば静止した小道具には形状検査と必要な表面処理を使う。キャラクターでは体型、表情、関節の変形を保護する。
[EL4CTEO/blender-skills](https://github.com/EL4CTEO/blender-skills) は同梱済み。
[blender-core](../blender-core/SKILL.md) から工程に合う専門スキルを選び、複数工程の引き継ぎには
[blender-workflow-recipes](../blender-workflow-recipes/SKILL.md) を使う。

## 作業対象と接続を確認する

[初回設定](../../../docs/WorldHarness.md#blender-mcp-setup)の回答を引き継ぐ。設定も回答もない場合だけ初回起動前に確認する。

- 対話操作には [rust-blender-mcp](https://github.com/EL4CTEO/rust-blender-mcp)（`rust_blender_mcp`）を優先する。
  `session` の `action=list` で対象を特定し、複数ある場合は Blender の MCP パネルの PID と照合する。
  `instance` に対象の PID を指定し、編集前に `scene` でファイル、シーン、フレーム、モード、対象名を読み取る。
  編集後は `scene` と `look` で状態と見え方を再確認する。同一シーンに複数の接続経路から変更を加えない。
- 未保存の作業がある場合は、そのシーンに接続できるまで編集を保留する。別の Blender を開いて代用しない。
- 保存済みの版は作業用コピーで扱う。`astrally blender --list` でツールを確認し、
  `astrally blender --blend COPY.blend --tool env_report -- --limit 20` で対象を確認する。
  MCP を使わない場合も保存版の検査は実行できる。

以下の6件は設計手法の出典。外部アドオンの有無、実行環境、素材の利用条件を確認する。導入は勝手に行わない。
実際に使った実装とバージョンを記録する。代替手順を使った場合はその手順を明記する。

## 1. 体型を決め、後から変更できるようにする

[MakeHuman の設計](https://github.com/makehumancommunity/makehuman/blob/a8bc2d54ff0ac92e78ff71431b1023eda42bf482/makehuman/apps/human.py)を参考に、
中立姿勢で身長、頭身、肩幅、骨盤幅、四肢の長さと太さを先に決め、局所的な造形を別の調整項目に分ける。
原画から分かる寸法と推定値を区別する。既存の承認済みボディがあれば、その版を起点にする。
体、服、髪、目、骨格の対応を保存し、体型変更のたびに付属物と関節中心を再登録する。
MakeHuman を使った場合は元のモデル設定、ターゲット、プロキシ、リグ、出力単位も残す。
[シーンの単位と軸](../blender-scene-setup/SKILL.md)を確認し、同一の保存版で全身8方向と各詳細画を再照合する。

## 2. 修正前の形状を調べる

[Trimesh](https://github.com/mikedh/trimesh/tree/b185452cfbb1059bb17349df0f5f41c30d44d582) を使える場合は
検査用に三角形化したコピーを `process=False` で読む。元の頂点・面との対応を残す。
各インスタンスの変換と単位を反映し、部品ごとに連結成分、境界辺、3面以上で共有される辺、
重複面、面積ゼロ、巻き方向、未使用頂点を調べる。閉じた立体には水密性と体積も使う。
開いた襟や髪のカード、UV 分割による重複を区別し、意図した境界を記録する。自動溶接や穴埋めの前に原因を特定する。
[qa_check と review_shots](../blender-asset-qa/SKILL.md)でワイヤーと実際の見え方を対応付ける。修正後と再取込後に同じ検査を繰り返す。

## 3. シルエットと変形を守って面を張り直す

[QuadriFlow](https://github.com/hjwdzh/QuadriFlow/tree/810b7a0967c35b0dc85b4464e3835e26a756c967) は閉じたスカルプトや静的な形の候補にする。
単体版の `-f` は面数。[auto_retopo](../blender-retopology-uv/SKILL.md) の `--tris` は三角形換算で、
四角形の目標は概ねその半分。鋭い稜線を保護し、異なる密度の候補を同じ角度で比較する。
ボクセル化で指、唇、薄い壁が一体化していないか、内側や裏面も確認する。
まぶた、口角、肩、肘などは変形方向に沿ったループを手で調整する。形状キー付きの本体は保持する。
頂点対応が変わったら UV、形状キー、ウェイト、ベイク、シミュレーションを作り直して再検査する。

## 4. 再照明できる表面をベイクする

[BakeLab](https://github.com/specoolar/Blender-BakeLab2/blob/9917113a9c5a72e60847824cc55e2f6e83a08f15/bakelab_bake.py) の考え方で、
実寸面積と最接近時の画面占有率から解像度を配分する。UV 島の重なりと余白を確認する。
高精細版と出力用メッシュを対にし、隣の部品を拾う場合はペアを隔離してケージと投射距離を詰める。
[小さな試し焼き](../blender-texture-baking/SKILL.md)で縫い目、袖の裏、細い溝を確認してから本番へ進む。
高解像度で焼く場合は余白も同じ倍率にする。縮小後に法線を再正規化し、色と数値マップの色空間を分ける。
固有色に影や反射を固定しない。マテリアルの原本と各マップを残し、左右・背面の照明とズームで再確認する。

## 5. 服や付属物にウェイトを移す

キャラクターは[芝居からのリグ設計](../astrally-rigging/SKILL.md)で操作系と変形骨を分け、支持足や握りを保つ検査姿勢を決める。

[Robust Weight Transfer](https://github.com/sentfromspacevr/robust-weight-transfer/blob/74b7d8dd8122194fb1530440edf2ce1aa4d7370c/weighttransfer.py)
では同じバインド姿勢と座標系から始める。近い三角形のウェイトと法線を重心座標で補間し、距離と法線角の両方で信頼できる対応を選ぶ。
裏地の反転法線は対象を限定する。左右の脚や脇の誤対応を可視化し、対応のない領域は確定点を固定して面に沿って補間する。
確定点が一つもない連結成分は別途アンカーを指定する。境界を局所的にならし、出力先の影響骨数に合わせて正規化する。
[rig_check と stress_poses](../blender-character-rigging/SKILL.md)で未割当、逆側への追従、捻りと深い屈曲、衣服の貫通を検査する。
自動バインドのみを使った場合、補間を実施したとは記録しない。

## 6. 二次動作を付けて書き出しを検証する

[Wiggle 2](https://github.com/shteeve3d/blender-wiggle-2/tree/02c4f0f1175cff5a6798229e0a5383dfe00f1221) の手法を、承認済みの主動作に重ねる。
髪、尾、装飾品の根元を固定し、先端の遅れ、復元、減衰を個別に調整する。接続骨の継ぎ目を二重に駆動しない。
[毛束](../hair-dynamics/SKILL.md)や[布](../cloth-physics/SKILL.md)の既存シミュレーションと同じ自由度を二重に解かない。
衝突対象を絞り、助走を入れる。急停止、方向転換、接触、ループ境界で伸びとめり込みを調べる。
対象骨の表示漏れを確認し、元のアクションを保持して新規アクションに焼く。ライブ計算を外して再生し、
[loop_check](../blender-animation/SKILL.md) と [check_export](../blender-interchange-qa/SKILL.md) で再取込後の変形と時刻を比較する。

## 引き継ぎと再検査

各工程で元の版、出力版、対象、設定、最悪箇所のフレーム・頂点・画像、保護した箇所、未確認点を残す。
一件でも異常が出たら[同じ原因の全件検査](../../../docs/WorldHarness.md#whole-model-inspection)に戻る。
例えば袖の裏で誤転送を見つけたら、同じ転送条件の全衣装と左右両側を再検査し、修正したバインドから二次動作を再生成する。
最後に[カメラ検査](../blender-camera-framing/SKILL.md)でパンとズームの全区間を追い、前景・被写体・背景を音付きで等速再生する。
原動画との各段階の照合、キャラクターの全視点照合、独立審査を維持する。
