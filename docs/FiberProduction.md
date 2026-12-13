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

相反性を持つ入力特徴と固定した 64 個の tanh ユニットを使い、出力層をリッジ回帰で求める。未学習角の誤差と有限方向のエネルギー積分を記録する。過大な値でも自動承認しない。これは反射だけの実験用モデルで、透過、材質をまたぐ汎化、Cycles への組み込み、論文の圧縮率の再現は検証していない。
