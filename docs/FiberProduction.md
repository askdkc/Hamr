# 衣装と毛髪の繊維を作って検査する

既存の [サーフェス制作](SurfaceProduction.md) に、型紙の三つのメッシュ、頭皮上の補間、同条件の照明試験を追加した。寸法、表面の材質、物理計算の係数は別々に編集できる。次の例は技術試験用。キャラクターの完成判定には本人の設定画、別角度、実際の動きと衣装の接触確認が必要になる。

## 最初に試す

リポジトリの仮想環境で実行する。出力先には新しいディレクトリ名を指定する。Blender 5.3.1 で動作確認した。

```sh
source .venv/bin/activate
python examples/fiber/study.py output/fiber-study --render
```

`--render` を省くと描画せずにシーンと計算結果を作れる。指定時は Cycles Metal 対応 GPU が必要。CPU 描画への自動切替はない。インストールした配布物では `astrally docs skills garment-tailoring --path` が示すフォルダーから、スキル本文の相対リンクで同梱スクリプトを参照できる。

| 出力 | 調べる内容 |
| --- | --- |
| `pattern/panel.json` と `pattern/master.json` | 型紙、縫い線、物性、値の根拠、計算条件 |
| `cloth/panel.blend` | Input、Simulation、Render、Geometry Nodes の二つの変形伝達グループ、撚り糸と刺繍の Curves |
| `cloth/observed.json` | 保存後に開き直した 4 フレームの変位と位置誤差 |
| `satin.mtlx` | OpenPBR の対応する光学定数。糸形状や力学は含まない |
| `groom/groom.astrgroom` と `groom/roots.f32` | 共通カーブと各毛根の属性。対応関係は `groom.json` に保存 |
| `hair/groom.blend` | 造形ガイド、物理ガイド、毛先まで属性を持つ描画用カーブと Huang シェーダー |
| `motion/motion.json` と `motion/guide-offsets.f32` | 12 フレーム分のガイド長の相対誤差、毛根変位、ガイド各点の変位 |
| `motion-blend/groom.blend` と `motion-blend/motion-check.json` | ガイドの変位を内蔵したシーンと、再読込後の全フレーム・全描画点の照合記録 |
| `cloth-lights` と `hair-lights` | 描画時に作成。比較画像、実デバイス、描画秒数、プロセスの累積ピーク常駐メモリ、画像指標、18 項目の確認用 Markdown |
| `study.json` | 各工程の結果とハッシュ |

[試験用の頭皮とガイド](../examples/fiber/parting.json)は左右に分けた二束。衣装と毛髪の [共通スクリプト](../examples/fiber/study.py) が検査用の図とシーンを再生成する。別の素材の図は `astrally surface report output/atlas` で参照できる。試験画像やアトラスの値を実測資料として扱わない。

## 型紙と布

```sh
astrally surface fiber init pattern --material silk_satin
astrally surface master check pattern/master.json
astrally surface fiber build pattern cloth --lod macro
astrally surface fiber verify cloth --source pattern
astrally surface master mtlx pattern/master.json satin.mtlx
```

初期化は単位付きの**試験値**を明示的に作る。値の根拠は `artist_seed`、`artistic`、`unknown`、`reference`、`measured`、`calibrated` で管理する。未知値は null。資料を根拠にする場合はマスターの `sources` に同じディレクトリ以下のファイル、SHA-256、測定条件を登録し、各値の `source` にその ID を指定する。測定値の桁や測定方法まで自動認証する仕組みはない。`build --sourced` はマスターの既知値に試験値が残っている場合に中止する。型紙とソルバーの演出設定は別に点検する。

### 既存の衣装を取り込む

```sh
astrally surface garment-mesh fantasy_knight --ir-only -o outfit
astrally surface fiber init cape --garment outfit/garment.json --piece cape --island 0 --material denim
astrally surface fiber build cape cape-study --projected-widths 750 810 1250
```

取り込むのは選んだ布の島一枚。頂点の並びを保ち、行と列の番号から UV を作り直す。実寸の目安は縦横の辺長の合計を各列・行で平均した値。元の衣装の剛体部品、リグやコライダーは複製しない。閉じた筒、穴、枝分かれを含む島は切り分けが必要。3D 上の造形と平面の型紙の歪みを自動で解消する処理は含まない。

### 変形の仕組み

[Pixar の衣装制作の発表](https://research.pixar.com/docs/2022.SiggraphTalks.WG.pdf)を参考に役割を分けた。入力は V 行、U 列の `control_grid_m`。各点は Blender 座標の XYZ、単位は m。表示を隠している Input の位置を編集すると、[UV サーフェスのサンプリング](https://docs.blender.org/manual/en/5.0/modeling/geometry_nodes/mesh/sample/sample_uv_surface.html)を介して Simulation の三角形と Render の四角形に伝わる。頂点順と UV を維持し、形状を変えたら Cloth のキャッシュを更新する。トポロジーを変えるときは JSON から再構築する。

- `simulation_refine` は入力一辺当たりの計算分割数。`render_refine` は計算面に対する描画面の分割数。Solidify は内側に厚みを付ける。物理計算は Simulation だけで行う。
- `pinned_edge` は u0、u1、v0、v1 のいずれか。総質量は静止状態の面積と面密度 kg/m² の積で、頂点へ均等に配分する。厚みを衝突間隔にも渡す。Blender の下限値や縮尺による影響を接触時に調べる。
- `solver` の伸張、圧縮、せん断、曲げ、空気抵抗、自己衝突と摩擦は Blender の操作値。マスターの経緯別剛性や復元率を直接代入しない。異方性の力学同定、縫合による全身衣装の自動フィット、連続衝突の保証は含まない。
- 保存後に独立した三角形補間で再計算し、描画面とカーブ全制御点の位置を比較する。検査範囲はフレーム 1〜4。着用時の貫通は [衣装監査](AstrallyCostume.md) と `surface hair-cloth` で別に調べる。

### 織物、編み目、縫い目

`cotton` は平織り、`denim` は 2/2 綾織り、`silk_satin` は五枚朱子、`knit` はループ列の近似。経糸は U に沿い、間隔は V で測る。経緯の径と間隔は mm、撚りは一メートル当たりの回転数。`handedness` で経緯の符号、`plies` で 1〜8 本の撚りを選ぶ。毛羽は本数/cm²、長さ mm、径 µm を使う。毛羽は糸の制御点から伸びる。すべての単繊維間の摩擦や編み目の機械的な絡み合いまでは解かない。

`stitches` の `style` は running、backstitch、zigzag。UV 上の折れ線 `path_uv`、ピッチ、径、振り幅、線形 RGB、金属度を与える。布の縫合拘束とは独立した外観の層。パネル全体で 150 万カーブ点まで。糸が画面を占める領域を `region_uv` の [左下 U, 左下 V, 右上 U, 右上 V] に限定できる。窓境界に糸の端が出るので、撮影範囲より広めに取る。

### 距離とマップ

`--projected-widths` にはフレームごとに画面へ投影したパネル全幅を px で渡す。糸間隔の推定値 0.35、1、3 px を境に遠景、通常、接写、超接写を選ぶ。試算のヒステリシス幅は 12%。実際の構築はショット内の最大詳細度に固定する。斜めからの撮影は `--lod far|mid|near|macro` で補正できる。遠景は計算面と同じ頂点密度、通常は描画面を細分化、接写は縫製、超接写は糸と毛羽まで追加する。サンプル数の初期値は順に 256、512、1024、2048。4K の試験プロファイルは AgX、総反射 16、拡散と光沢各 8、透過 12、透明 16、適応閾値 0.005。収束を保証する設定ではない。

`surface texture` の [入力形式](SurfaceProduction.md) に direction、opacity、transmission、fuzz_density、wear、strain を追加した。いずれも Non-Color。direction は UV 接線からの回転を一周 1 で、opacity と transmission は下地の Alpha と Transmission Weight、fuzz_density は Sheen の倍率で指定する。wear は粗さに最大 0.25、strain は異方性に最大 0.2 を加える演出用の近似。物理変形からの自動推定は行わない。

## 毛髪、産毛、獣毛

```sh
astrally surface groom generate groom --guides examples/fiber/parting.json --template wavy --sim-guides 120 --strands 4800
astrally surface groom verify groom
astrally surface groom blender groom hair --model HUANG --projected-widths 120 530
astrally surface motion simulate groom motion --frames 12 --substeps 10 --iterations 16 --rest-strength 0.85 --damping 0.15 --guides-only
astrally surface groom blender groom motion-blend --model HUANG --motion motion
```

既存の `positions_m` だけの入力も使える。新しい `scalp` は `astrally.scalp/1`。造形ガイドの根元を三角形の頂点とし、各頂点に UV、分け目の領域番号、相対密度、長さ倍率、半径倍率、メラニン、粗さ、濡れ、後れ毛の割合、流れの補正ベクトルを与える。全ガイドの点数は同一で 4〜128、座標は右・上・手前の順、単位は m。分け目を横切る三角形を拒否する。面積と密度で根を分布させ、同じ三角形のガイドに子を割り当てる。安定 ID と乱数種を使い、本数を増やしても既存の毛を再配置しない。

- `root_to_tip` は各カーブの正規化された弧長。色素と粗さは毛先の値へ補間し、濡れで粗さを落とす。後れ毛、先細り、長さのばらつき `tip_variation` も制御できる。描画には [Principled Hair BSDF](https://docs.blender.org/manual/en/latest/render/shader_nodes/shader/hair_principled.html) の CHIANG または HUANG を選ぶ。
- 頭皮の三角形番号と重心座標を記録する。アニメーション中の頭部やまぶたへの自動追従は別のリグ作業。まつ毛は [眼瞼の造形](AnimeEyes.md)、産毛は [皮膚の補正](PortraitTextiles.md) を使う。尻尾の下毛と上毛、耳の内外はそれぞれ別のガイド集合を作る。
- `--rest-strength` は毎秒どれだけ初期形状へ戻すかの操作値、`--damping` はサブステップごとの減衰。ガイドだけで解き、子に親の変位を転送する。ガイドの総弧長のずれと毛根の移動を毎フレーム記録する。独立したねじり、子の毛同士の接触、全身との連成を解くものではない。

### ガイドの動きを Blender に取り込む

`--guides-only` は各点の静止時からの変位 XYZ を m 単位のリトルエンディアン float32 として、フレーム、ガイド、点の順に保存する。合計 400 万ガイド点が上限。省略すると従来の全毛髪を含む各姿勢のパケットを出力する。こちらは合計 2,000 万描画点まで。

`--motion` はガイド専用の出力を読み、元のパケットと変位のハッシュ、初期姿勢と根元の固定を確認する。Blender の「Guide displacement in metres」にシェイプキーとして格納し、フレーム間は線形補間する。「Follow guide displacement」の Geometry Nodes が、ガイドと描画用の各点を `guide_point` で対応付ける。保存後は外部の変位ファイルなしで再生できる。点を増減した場合は再構築する。保存後の座標検査は全フレームで行う。画像のちらつきや物理モデルの妥当性は別の検査になる。

## 光輸送と検査

```sh
astrally surface fiber inspect cloth/panel.blend cloth-lights --pixels 512 --samples 192
astrally surface fiber inspect hair/groom.blend hair-lights --pixels 512 --samples 192
astrally surface fiber verify hair-lights --source hair/groom.blend
astrally surface fiber compare hair-lights/side-raw.png hair-lights/side-denoised.png
astrally surface metal-curves groom/groom.astrgroom native --match-blender hair/worker.json --lod near --width 512 --height 512 --samples 4 --hair-model chiang --hair-transport path --hair-transport-rays 32
astrally surface hair-reference native hair comparison --samples 64
```

`inspect` は保存済みシーンを変更せず、同じフレームを正面光、側面光、逆光で比較する。上段は生画像、下段はデノイズ後。確認項目を人が追記する `review.md` は検査ファイルのハッシュ対象から外す。検証時は出力時に別途保存した `receipt_sha256` を `verify --pin` に渡せる。画像は同じ大きさで位置合わせした RGBA を使う。アルファ 200/255 超の輪郭 IoU、共通部分の RGB 平均絶対誤差、全画素が共通部分に入る 8×8 ブロックの輝度 SSIM、ラプラシアン絶対値平均を出す。SSIM は該当ブロックがなければ null。高周波の低下にはノイズも寄与する。ちらつきの最終判断には動画を同じ再生速度で確認する。

[Metal の毛髪散乱](SurfaceHairBSDF.md) に `path` を追加した。反射方向、直進方向、一様球面の混合分布からサンプルし、密度で重みを補正する。方向光の可視性を各衝突点で評価し、毛髪間で最大 4 回まで追う。光源への可視性は不透明近似で、密集部は暗くなりやすい。ネイティブ描画では一様な光学設定を使い、毛根別の色素・粗さは Cycles 側で扱う。比較用のシーンでは光学定数を統一する。ネイティブ側には端点追加後 100 万制御点の制限がある。共通パケットの上限はガイドを含む 1,400 万点。

### 角度別反射のオフライン近似

```sh
astrally surface fiber fit-reflection pattern/master.json scan reflection.json
astrally surface fiber reflection reflection.json --wi 0 0 1 --wo 0.6 0 0.8
```

`scan` はマスターの `sources` に登録したデータの ID。JSON は version が `astrally.angular-reflection/1`、basis が measured、offline_render、synthetic_test のいずれか、unit は `sr^-1`。training は 80 行以上、holdout は 8 行以上。各行は入射方向 XYZ、出射方向 XYZ、線形 RGB の反射関数値の計 9 数値。座標は経糸・緯糸・法線の順。方向は面から離れる単位ベクトルで Z は正。照明の余弦項を除いた値を用いる。方向を交換した組も学習と評価で重複させない。

相反性を持つ入力特徴と 64 個の tanh ユニットを使う。初期値は乱数種を固定して作り、出力層をリッジ回帰で求める。`--steps 500` で全層の重みを L-BFGS で更新できる。評価用の角度は学習に使わない。有限方向で反射エネルギーを検査する。全方向でのエネルギー保存、透過、別種の布への汎化、論文の圧縮率は保証しない。

## 絹と毛先を 2K 動画で調べる

毛先と刺繍の接触を 60 mm 幅で観察する。画角は 2048×1080、24 fps、48 フレーム。登場人物のいない無音の技術試験で、元映像との一致率や作品承認は扱わない。人物や元映像のある制作は [制作工程](WorldHarness.md) と [設定画の規約](ImageBoard.md) に従う。

### 計測資料と学習

Python 3.12、Blender 5.3.1、Apple GPU を使用。FFmpeg と ffprobe に加えて、FFmpeg の libx264、libx264rgb が必要になる。下の例は追加依存を出力フォルダーに限定する。既存の仮想環境を有効にしてから実行する。

```sh
work=output/silk-test
mkdir -p "$work"
uv pip install --target "$work/deps" mitsuba==3.9.1 scipy==1.18.1 opencv-python-headless==5.1.0.95 numpy==2.5.5
export PYTHONPATH="$work/deps"
curl -fL https://d38rqfq1h7iukm.cloudfront.net/media/materials/aniso_sari_silk_2color/aniso_sari_silk_2color_rgb.bsdf -o "$work/silk.bsdf"
astrally surface fiber calibrate-silk "$work/silk.bsdf" "$work/fit"
astrally surface fiber metal-reflection "$work/fit" "$work/metal"
blender=/Applications/Blender.app/Contents/MacOS/Blender
"$blender" -b --factory-startup --disable-autoexec --python-exit-code 1 -E CYCLES -P src/astrally/surface/fiber_network_blender.py -- --cycles-device METAL "$work/fit" "$work/probe"
```

- [EPFL RGL](https://rgl.epfl.ch/pages/lab/material-database) の二色サリーの処理済み RGB 試料を SHA-256 で固定する。Mitsuba の measured で余弦が 0.32 以上の方向対を一様立体角で 16,384 組引く。出射余弦を除き、負の成分を 0 に切り詰めて件数を記録する。末尾 2,048 組で比較する。独立に実測した別試料での誤差は含まない。
- [絹布の物性表の S9](https://www.ijert.org/drape-behaviour-of-silk-apparel-fabrics-with-radial-seams) にある 126 EPI、96 PPI、150 g/m²、0.40 mm を糸間隔、面密度、厚みに変換する。[毛幹径の表 1](https://pmc.ncbi.nlm.nih.gov/articles/PMC9672870/) の前頭部平均 63 µm を毛の太さの基準にする。各試料の記録を分ける。毛色、ばらつき、染色、反力、摩擦や風の強さは制作上の設定。
- Cycles の編集可能なノード群に両層を展開する。64 方向対の出力を 32 bit EXR に描画し NumPy と比較する。シーンでは主光の中心方向と視線を織りの座標系に写し、反射関数に π を掛けて拡散ノードの色へ渡す。別に染色補正と凹凸を加える。主光を移動するときは入射軸も変更する。補助光と間接光にもこの主光近似がかかる。各反射点で全光源の方向を積分する専用の Cycles クロージャは含まない。

### 任意の光線に対する Metal の反射評価

`fiber_gpu.scatter(model, wi, wo, pdf)` は接線座標系での入射・出射の単位ベクトルを N×3、立体角に対する密度を長さ N の配列で受け取る。両方向とも面から外向きで法線成分は正。密度を 0 にした行は反射関数 f の値を返す。正の密度の行は入射輝度に掛ける f cos θ / pdf を返す。光源選択、可視判定、反射方向の生成は呼び出し側で行う。Objective-C++ ホストでコンパイルして起動するため、大きなバッチを渡す。実装は `fiber_reflection.metal` の `silk_brdf` から単独でも利用できる。

`metal-reflection` は評価用の各方向対を順逆に計算し、さらに各視線で 30×36 方向の余弦重み付き積分を行う。入射輝度は一様な 1、法線との余弦は学習範囲の 0.32 以上に限定する。全半球での反射率とは区別する。16 視線で CPU と積分結果を照合する。GPU 時間にはコンパイル、バッファ準備、動画の描画は含めない。これは Cycles の主光近似と独立した検査。

### 変形と人体への照合

```sh
astrally surface fiber stage "$work/fit" "$work/sim"
astrally surface fiber body-study output/master-study/library/studio-human/3.0.0/asset.json "$work/fit" "$work/arm" --body Anatomy --bone Arm.L
```

`stage` は 768 本、各 36 制御点で始める。シミュレーションは 1 コマ 8 分割、各 4 回の拘束反復を行う。布と支持面を三角形の高さ場で表し、逆質量で接触補正を分ける。毛の全区間で U、V、U−V の整数境界を調べる。毛径は線形補間し、刺繍は余裕を持たせた包絡面で扱う。報告する長さ誤差は毛ごとの総弧長。接触回数は補正の延べ回数を表す。座標は m 単位。

`body-study` は登録済み人体リグを読み取り専用で使う別の数値試験。指定骨の局所座標で 84×48 mm の皮膚を再取得する。弾性層を皮膚から 0.35 mm 離し、固定点を皮膚に追従させる。計算後に元の人体を開き直し、評価済みメッシュに対して布の内面三角形との交差を確認する。毛は両端の太い方を半径としたカプセルで、最近接距離に基づく再帰分割で確認する。解決できない区間は失敗にする。高さ場の外、全身の重ね着、毛同士の摩擦、サブフレームの連続衝突、皮下組織の変形は対象外。

### 参照画から描画へ

最初に設定画を用意し、目視で検査する。同梱の試験資料を使う場合は `key.png` と `board.json` を `$work` 直下に置く。別の参照を使う場合は、単一の shot と空の cast を宣言して画像の SHA-256 を更新する。ロック済みの出力を再利用するときは再ロックを省く。コマンドの出力先は未作成の名前を選ぶ。

```sh
astrally board lock "$work/board.json"
worker=src/astrally/surface/fiber_stage_blender.py
"$blender" -b --factory-startup --disable-autoexec --python-exit-code 1 -E CYCLES -P "$worker" -- --cycles-device METAL build "$work" "$work/sim" "$work/r01"
"$blender" -b --factory-startup --disable-autoexec --python-exit-code 1 -E CYCLES -P "$worker" -- --cycles-device METAL preview "$work" "$work/r01" "$work/r01/preview"
```

保存後に開き直して全 48 コマの制御点を照合する。1、21、48 コマ目の試写と設定画を独立したレビュアーが確認する。指摘は新しい版で直す。`review.json` には reviewer、verdict、observations、scene_sha256、reference_sha256 と、stills に試写のファイル名から SHA-256 への対応を記録する。独立確認で pass の付いた版だけを本描画する。

```sh
take="$work/r01"
"$blender" -b --factory-startup --disable-autoexec --python-exit-code 1 -E CYCLES -P "$worker" -- --cycles-device METAL final "$work" "$take" "$take/frames"
astrally surface fiber finish "$take/frames" "$work/delivery"
astrally surface fiber contrast "$work/sim" "$take/frames" "$work/delivery"
astrally surface fiber verify-video "$work/delivery" --frames "$take/frames"
```

### 結果の読み方

- Cycles Metal、AgX、最大 32 サンプル、適応閾値 0.012、最大反射 7 回。1 回の描画から 16 bit の生画像と 8 bit の Open Image Denoise 処理後の画像を得る。往復オプティカルフローと輝度差で隣接フレームを重み付けし、隣でも符合する細部を輝度に戻す。色差は時間平均しない。
- `verification.json` は表示時刻、フレーム数、連続重複、RGB 可逆マスターの全画素一致、MP4 の 8×8 ブロック輝度 SSIM、動き補正後の残差を収録する。MP4 の BT.709 原色・変換行列、sRGB 伝達特性、リミテッドレンジの記録も検査する。SSIM の比較先は圧縮直前の補正済み画像。動きの残差は実際の反射や遮蔽変化も含む。メモリは macOS の描画プロセスのピーク RSS。GPU 専用メモリの測定は行わない。
- `contrast.json` では毛先側 1/3 の制御線をカメラに投影する。中央 11×11 px にほかの毛の中心線がない長さ 12 px 以上の区間で、中央と両側 3 px の輝度差を長さ方向 9 点で平均する。生画像で差の絶対値が 8/255 以上の箇所に限り、符号付きの比率と半分未満になった箇所数を出す。密集部や弱い毛の残存率は分からない。位置と全測定値は `probe-contrast.csv` に残す。
- 配布用の動画 2 本と `restoration.json`、`verification.json` だけでも `verify-video` で復号検査を再実行できる。外部に記録した `verification_sha256` は `--pin` で渡す。元画像一式があるときは `--frames` を指定する。作品の確認は全編を等速で再生し、拡大画像と合わせて行う。
