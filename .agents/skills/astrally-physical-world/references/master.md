# 物性と検証記録を再利用する

## 原本を作る

マスターは1材質1版のJSON。制作先の新しいフォルダに原本と利用可能な資料をまとめる。プロジェクトをまたいで使う場合は、例えば `cg-physical-library/materials/silk_satin/r01/` を作り、実際の衣装、照明、カメラ、シミュレーションは各制作原本から版とダイジェストで参照する。ファイルをアトラスに直接書き戻さない。

```sh
astrally surface list --category material
astrally surface show silk_satin
astrally surface master init silk_satin satin.json
astrally surface master check satin.json
```

`init` は26種類の材質から作画値を複写する。新しい素材なら `astrally surface master init window_glass glass.json --custom` で未測定から始める。IDは小文字の英字で始め、英小文字・数字・下線で64文字以内。既存ファイルには上書きしない。

実物の断面、織り、地の目、裏面を `construction` に書き、`representation` の `macro` に輪郭を担う形状、`meso` に中間スケールの表現、`micro` に散乱の近似を記す。「未定」は作業中の印。対応しない項目は適用外の理由を残す。アトラス由来の織りの種類はIDで決まる。説明文を変更してもグラフの構造は変わらない。

## 根拠を与える

| basis | 値の扱い |
| --- | --- |
| `unknown` | `value` は `null`。未測定をゼロや一般値で埋めない。 |
| `artist_seed` | アトラスの元値と一致。測定の証拠には使えない。 |
| `artistic` | 色面やハイライトなど意図的に変えた値。理由を `note` に書く。 |
| `measured` | 当該試料の実測。器具、試料、測定条件と単位を示す。 |
| `reference` | 文献や製品仕様に由来。資料名、版、表・ページと材質の一致範囲を記す。 |
| `calibrated` | 比較資料に合わせた推定値。固定した光、カメラ、対象モデル、誤差、保留した確認条件を記す。 |

下3種では `source` に `sources` 内のIDを指定する。その項目には `file`、`sha256`、`conditions` が必要。ファイルはマスターのフォルダ内の相対パス。URLだけの資料なら出典と該当箇所、観察内容を記したローカルの調査記録を使う。参考画像も同じ形式で登録できる。`shasum -a 256` で実ファイルのハッシュを取り、小文字で記す。撮影された明るさから屈折率や剛性を断定しない。光学モデルに依存する粗さや光沢の重みは校正か作画値として記録する。

例えば絹サテンで繊維径が不明のとき、`microstructure.fiber_diameter` は次のままにする。

```json
{"value": null, "unit": "um", "basis": "unknown"}
```

| グループ | 単位と解釈 |
| --- | --- |
| `optical` | `base_color_linear` は `lin_rec709` の線形RGB 3成分。透過・SSS・薄膜などの重みと粗さは無次元 `1`。IORは正の比。薄膜厚は `um`。吸収係数は `1/m` の単一値で、対象波長を条件に残す。 |
| `microstructure` | 織り周期とバンプ高さは `mm`、繊維直径は `um`。糸径と単繊維の直径を区別する。 |
| `mechanical` | 厚さ `mm`、体積密度 `kg/m3`、面密度 `kg/m2`、布の単位幅当たり曲げ剛性 `N*m`、単位幅当たり引張剛性 `N/m`、摩擦係数 `1`。U/Vと経緯、荷重域、摩擦の相手と乾湿を記す。 |

`--custom` の出力で利用可能なキーを確認できる。アトラス由来の項目は保持し、必要な追加項目だけを写す。長さをメートルに変換する場合は境界で一度だけ行う。校正に使う係数や多波長データは資料に残す。

## 同じ版を出力する

```sh
astrally surface material silk_satin satin-blend --master satin.json
astrally surface master mtlx satin.json satin.mtlx
```

- BlenderはアトラスIDの一致を要求する。`materials.blend` と `manifest.json` を保存する。既存衣装へ適用する場合は元のコマンドに `--scene dress.blend --object Collar --slot 0 --uv-map FabricUV --uv-span 360 220` のように実際の対象とUV一単位の幅・高さをmmで指定する。数値は書式例。既存の同名グラフと衝突したら、適用前の編集原本から別版を作る。グループにはアトラス固有の織りや薄布の近似が残る。厚みの形状や力学は別途実装する。`--custom` の素材は対応するBlenderノードを個別に組む。
- MaterialX 1.39は[OpenPBR Surface](https://academysoftwarefoundation.github.io/OpenPBR/)の定数に近似する。`mapped` と `unmapped` を確認する。異方性は強さだけが移り、UV接線と方向合わせは受け側で必要。SheenからFuzzへの写像も再校正する。未指定入力には受け側の既定値が効く。織り、毛髪専用散乱、変位、力学、体積吸収は再構築する。対応する光学値が一つもなければ書き出さない。
- Blender側の `master.unmapped` とMaterialX側の `unmapped` は既知の値のうち反映しない項目。両者で同じ絵が出る保証はない。照明、変換、寸法を揃えて[検証する](verification.md)。`surface prepare` やworldへの自動反映はない。

## 観察を追加する

1. 実物に必要な比較を `checks` に列挙する。例えば布なら `warp_turn`、`stretch`、`drape` を含める。条件を決めてから `check` の `master_sha256` を控える。これは結果を除いた正規化済みの版を識別する。
2. `results` のキーを試験IDにし、各値に `master_sha256`、証拠の `file` と `sha256`、`conditions`、`outcome`、`observation` を記入する。`conditions` にシーン版、光、視点、距離、フレーム範囲、表示変換を残し、`observation` に位置と見え方を書く。複数の比較は証拠一式を参照する比較記録にまとめる。`outcome` は `consistent`、`defect`、`inconclusive`。未実施は項目を作らず `unobserved` のままにする。
3. 再び `check` を実行する。値や試験計画を変えたら旧版に結果を保存し、新版の `results` を空にして再検証する。ハッシュだけを差し替えない。整合検査は測定内容の真偽も美術上の採否も判定しない。
