# JAPANIMATION 顔と髪のライブラリ

Blender 5.3.1 で作成した頭部10体。StudioHead/1、revision 1.1.2。全点が美術確認用の候補で、作品への採用は未承認。

![同条件で撮影した10体](index.jpg)

[髪型Bの一覧](alternate.jpg) ・ [髪を外し、肌と瞳を同色にした比較](common.jpg) ・ [動作の抜き出し](playback.jpg) ・ [編集手順](../../.agents/skills/japanimation-workflow/references/face-library.md) ・ [参考資料と採寸表](../../.agents/skills/japanimation-workflow/references/face-references.md)

| Blender | 素顔 | 主髪型 | 別髪型 | 表情15種 | 元モデル・ワイヤー・広角 | 寄り | 60 fps | 120 fps |
|---|---|---|---|---|---|---|---|---|
| [J01 Kohane](../../src/astrally/face/templates/data/J01.blend) | [髪なし](J01/bare.jpg) | [A](J01/A.jpg) | [B](J01/B.jpg) | [表情](J01/expressions.jpg) | [比較](J01/compare.jpg) | [顔](J01/detail.jpg) | [60](J01/60.mp4) | [120](J01/120.mp4) |
| [J02 Shino](../../src/astrally/face/templates/data/J02.blend) | [髪なし](J02/bare.jpg) | [A](J02/A.jpg) | [B](J02/B.jpg) | [表情](J02/expressions.jpg) | [比較](J02/compare.jpg) | [顔](J02/detail.jpg) | [60](J02/60.mp4) | [120](J02/120.mp4) |
| [J03 Ririka](../../src/astrally/face/templates/data/J03.blend) | [髪なし](J03/bare.jpg) | [A](J03/A.jpg) | [B](J03/B.jpg) | [表情](J03/expressions.jpg) | [比較](J03/compare.jpg) | [顔](J03/detail.jpg) | [60](J03/60.mp4) | [120](J03/120.mp4) |
| [J04 Kiyora](../../src/astrally/face/templates/data/J04.blend) | [髪なし](J04/bare.jpg) | [A](J04/A.jpg) | [B](J04/B.jpg) | [表情](J04/expressions.jpg) | [比較](J04/compare.jpg) | [顔](J04/detail.jpg) | [60](J04/60.mp4) | [120](J04/120.mp4) |
| [J05 Mugi](../../src/astrally/face/templates/data/J05.blend) | [髪なし](J05/bare.jpg) | [A](J05/A.jpg) | [B](J05/B.jpg) | [表情](J05/expressions.jpg) | [比較](J05/compare.jpg) | [顔](J05/detail.jpg) | [60](J05/60.mp4) | [120](J05/120.mp4) |
| [J06 Kanade](../../src/astrally/face/templates/data/J06.blend) | [髪なし](J06/bare.jpg) | [A](J06/A.jpg) | [B](J06/B.jpg) | [表情](J06/expressions.jpg) | [比較](J06/compare.jpg) | [顔](J06/detail.jpg) | [60](J06/60.mp4) | [120](J06/120.mp4) |
| [J07 Saya](../../src/astrally/face/templates/data/J07.blend) | [髪なし](J07/bare.jpg) | [A](J07/A.jpg) | [B](J07/B.jpg) | [表情](J07/expressions.jpg) | [比較](J07/compare.jpg) | [顔](J07/detail.jpg) | [60](J07/60.mp4) | [120](J07/120.mp4) |
| [J08 Hisui](../../src/astrally/face/templates/data/J08.blend) | [髪なし](J08/bare.jpg) | [A](J08/A.jpg) | [B](J08/B.jpg) | [表情](J08/expressions.jpg) | [比較](J08/compare.jpg) | [顔](J08/detail.jpg) | [60](J08/60.mp4) | [120](J08/120.mp4) |
| [J09 Ritsu](../../src/astrally/face/templates/data/J09.blend) | [髪なし](J09/bare.jpg) | [A](J09/A.jpg) | [B](J09/B.jpg) | [表情](J09/expressions.jpg) | [比較](J09/compare.jpg) | [顔](J09/detail.jpg) | [60](J09/60.mp4) | [120](J09/120.mp4) |
| [J10 Nao](../../src/astrally/face/templates/data/J10.blend) | [髪なし](J10/bare.jpg) | [A](J10/A.jpg) | [B](J10/B.jpg) | [表情](J10/expressions.jpg) | [比較](J10/compare.jpg) | [顔](J10/detail.jpg) | [60](J10/60.mp4) | [120](J10/120.mp4) |

## 由来と変更

[Blender 公式配布の Human Base Meshes 1.0](https://download.blender.org/demo/asset-bundles/human-base-meshes/human-base-meshes-bundle-v1.0.0.zip)に収録された Julien Kaspar 作 Head - Stylized（CC0）が共通の出発点。元ファイルの SHA-256 は `660e245812ef56768bc71293bd4c8bc1fd19a63710e16aafc8258a7351cbc35e`。同梱した Studio.blend は頭部と左右の眼球だけを取り出して頭部座標に登録したデータ。元のシーンに付属する未解決のマスク用ドライバーを読み込まず、メッシュの面順と UV、スカルプトの面セットを保った。元の顔には材質がないため、比較画像では原形を均一な粘土色で表示した。実写スキャンと外部作品の画像は含まない。

頭部は4,118頂点、4,134面。眼球は各1,604頂点。面セット27と28の間の辺から片側9列のまぶたを追い、上下の閉じ、笑顔の弧、眼窩の奥行きを設計した。口は元の唇と口腔のループで開閉する。元の頭部と同じ面順で扱える形状キー、カーブによる線、頭部座標を使った虹彩、カスタム法線、編集可能な段階陰影を使用。全身のウェイトや骨格は含まない。

髪は [Mint の CC0 4点](../../src/astrally/hair/data/Hair-Fur/CREDIT.txt)を使用。[元のシルエット](mint.jpg)から頭の形に合わせて変形し、追加の前髪と側面の束、線、つや、揺れを作成した。元の髪の材質は専用のセル調に置き換えた。元の .blend と [ライセンス](../../src/astrally/hair/data/Hair-Fur/licenses/CC0-1.0.txt) は髪ライブラリにある。[候補素材の調査記録](inventory/)も参照。

## 検査と残る課題

- [形状と操作](validation.json)で元の3メッシュの UV と面の頂点列を全10体で再照合。個体の固定、別フレームから戻した時の形状、表情と複数母音、閉じた笑顔の補正を確認した。2秒の無音試写は120 Hzで評価し、60 fps版は時刻が一致する奇数番号のフレームを使用。補間なし。動画ではサブディビジョン上限を1にした。各 timing.json に保存版と動画のハッシュ、デコードしたフレーム数を記録した。[両レートの時刻対応と差](playback.json)は診断用。抜き出しは左からフレーム1、19、34、56、80、104、128、142、152、205。
- [髪の交差検査](contacts.json)は各240フレームと揺れの限界4姿勢。A・Bとも検査対象の頭部、首、耳、眼球、眉、まつげとの交差を検出しなかった。頭部の輪郭線用の厚みは除いた。毛束同士や全ての表情・個体調整の組み合わせまでは保証しない。
- 公式の Body Female - Stylized から肩周辺1,184面を取り出した[追加試験](shoulders.json)では、原寸のJ02〜09の髪型の一部が肩と交差した。派生時の `--above-shoulders` は元の長さを保持して短い髪に変形する。[同じ15姿勢の再検査](short.json)では全20髪型で交差なし。衣装の形は未指定。長い髪のまま肩や襟の上を滑らせる物理応答は未実装。
- 独立レビューでJ05の笑顔と閉眼が重なる時に頬から虹彩が見えた。左右個別に角膜下部を引く補正を加え、全10体の pose12 と通常の閉眼を再確認した。横顔はカメラ連動の Profile で鼻先と唇を補正。再レビューではJ02の髪なし左横、J04の右横に眉・唇の線端の突き出しがわずかに残る。J04・07・09は結い髪の輪郭が似ており、J04の99・120フレームで耳の見える面積が小さい。J05の後ろ髪の裾に束の切れ目が少ない。J01・05の pose13 は目頭への視線が強い。これらを次の美術確認で扱う。
- [Metal 比較](metal.json)は Cycles CPU と Apple GPU の同じ6フレームを10体で照合。[差の大きい3組](metal.png)は左から CPU、Metal、絶対差12倍。RGB 8 bit の平均絶対差は最大0.000665。単一チャンネルの最大差はJ03の19フレームで65。数値は美術承認を意味しない。
- Astrally Direct の独立した Metal レンダラーへの転送は未対応。Cyclesを基準とし、次に評価済みのカーブとメッシュを固定インデックスで出力し、面ごとの材質、UV、分割法線、モーフ差分、頭部の親変換と髪の変形を維持する。虹彩の座標、陰影の段階と輪郭を別パスで再現し、同一6フレームで位置と色を照合する。全身と統合した際はボーンとウェイトを同じ版に固定する。

## 再現手順

リポジトリのルートで実行する。新規の作業ディレクトリを指定し、出力先の上書きを避ける。Blender のファイル内部の識別子などは保存のたびに変わり得る。配布版の確認には `faces verify` を使う。

```sh
d=src/astrally/face/templates
h=src/astrally/hair/data/Hair-Fur/CC0/Mint-Hair.blend
w=$(mktemp -d)
.venv/bin/astrally faces verify
.venv/bin/astrally faces derive J02 --candidate --hair A --above-shoulders --out "$w/study.blend"
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P "$d/validate.py" -- "$d/data" "$w/validation.json"
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P "$d/contacts.py" -- "$d/data" "$w/contacts.json" --all
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P "$d/baseline.py" -- "$h" "$w/mint"
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P "$d/preview.py" -- stills "$w/stills" "$d"/data/*.blend
.venv/bin/python "$d/proofs.py" plates "$w/stills" "$w/review"
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P "$d/preview.py" -- clip "$w/motion" "$d"/data/J??.blend
.venv/bin/python "$d/proofs.py" clips "$w/motion" "$w/review"
blender -b --factory-startup --disable-autoexec --debug-cycles -t 4 --python-exit-code 1 -P "$d/parity.py" -- "$w/metal" "$d"/data/J??.blend > "$w/device.log" 2>&1
.venv/bin/python "$d/compare.py" "$w/metal" "$w/device.log" "$w/review"
RUN_BLENDER=1 .venv/bin/python -m pytest -q tests/test_face_templates.py tests/test_japanimation.py
```

元の公式バンドルから再抽出する場合は展開した .blend のパスを `bundle` に指定する。通常の派生には不要。

```sh
bundle=human_base_meshes_bundle.blend
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P "$d/source.py" -- "$bundle" "$w/Studio.blend"
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P "$d/shoulders.py" -- "$bundle" "$d/data" "$w/shoulders.json"
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P "$d/shoulders.py" -- "$bundle" "$d/data" "$w/short.json" --above-shoulders
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P "$d/build.py" -- "$w/rebuilt" "$h"
```

## 横顔での会話

[補正前後の比較](dialogue/comparison.jpg) ・ [全10体の両横顔](dialogue/profiles.jpg) ・ [J08 編集用シーン](dialogue/Hisui.blend) ・ [60 fps](dialogue/60.mp4) ・ [120 fps](dialogue/120.mp4)

4秒の無音試写。正面、左向き、正面、右向き、正面を通り、口を開いたままでも鼻と顎の間の輪郭がつながるようにする。元の顔全体を横へずらす試作では陰影が波打ったため、上唇と下唇の頂点列から個別に変形できる発話用メッシュを作成した。[左右5母音の投影検査](dialogue/width-height.json)は角度、母音、奥行き幅、高さの順。各側面で投影先を外れた頂点と非有限値を検出する。通常の顔はそのまま残してある。1〜10の頭部ガイドに対する追加モードであり、元の口腔内部や舌を見せる動画用ではない。添付画像そのものは収録していない。

```sh
.venv/bin/astrally faces derive J08 --candidate --dialogue --out "$w/dialogue.blend"
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P "$d/dialogue_check.py" -- "$d/data" "$w/check"
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P "$d/turn.py" -- "$d/data/J08.blend" "$w/Hisui.blend"
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P "$d/preview.py" -- clip "$w/turn" "$w/Hisui.blend"
for fps in 60 120; do
  ffmpeg -v error -n -framerate 120 -start_number 1 -i "$w/turn/Hisui/frame-%06d.png" -vf "select=not(mod(n\\,$((120/fps)))),setpts=N/($fps*TB)" -r "$fps" -fps_mode cfr -an -c:v libx264 -pix_fmt yuv420p -crf 14 -movflags +faststart "$w/$fps.mp4"
done
```
