# アニメ表現の技術カード

元作品の素材を取り込むためではなく、自分の作品で観察できる現象と制作手段を結び付ける。
表の「Astrally」は採用案、論文の主張や実装済みの機能を示さない。技術の成否は原画と実カットで別に判定する。

| 表現 | 制作側の一次資料にある手法 | Astrallyでの制作・負例 |
| --- | --- | --- |
| 演技を邪魔しない二次動作 | [Lasseter, Principles of Traditional Animation Applied to 3D Computer Animation, SIGGRAPH 1987](https://users.cs.northwestern.edu/~animation/Lasseter_1987.pdf)：演出、タイミング、主動作と二次動作を分ける。 | 台詞中の最初の視線・発話・表情を固定。髪の強調を止める対照と比べ、気が散るなら振り幅を戻す。 |
| 声に芝居を合わせ、髪は芝居を支える | [『BEASTARS』松見真一監督・オレンジ井野元英二CGディレクターの制作インタビュー](https://scrmbl.com/post/studio-orange-beastars-interview)：台詞を先に録り、収録時に芝居と声・カット順を確認。収録した動きはそのまま使わず、手付けでレイアウトやアニメの間を整える。 | 声とカットを固定して芝居を先に比較し、髪や衣装をあとで調整。実音声を照合していない場合は画の時刻と確認済みの台詞境界を混同しない。音声は合っていても視線や口の力点が1拍ずれる版を負例にする。 |
| 毛束の形を監督できる揺れ | [Disney, Directing Hair Motion on Tangled](https://media.disneyanimation.com/uploads/production/publication_asset/8/asset/artDirectHair11.pdf)：2Dの描き足しで輪郭を指定し、代表曲線のキーと沈静・接触のシミュレーションを段階的に併用。毛髪全体を一律に揺らさない。 | 前髪・頬横・後ろを独立。根元を固定し、指定カットの極点は作画キー、中割りでの接触と余韻は物理。全束同相・頬の貫通・台詞中の不要な揺れを拒否。 |
| 毛の見た目と撮影 | [Disney, An Artist Friendly Hair Shading System](https://disneyanimation.com/publications/an-artist-friendly-hair-shading-system/)：物理ベースの反射を画づくり用に調整できる制御にする。 | 拡散・帯状ハイライト・逆光の寄与を分ける。髪色が変わらないまま光が動く視点で比較。輪郭のちらつきや金属のような反射を棄却。 |
| 修正可能なセル線の運び | [Disney, Computer-Assisted Animation of Line and Paint in Paperman](https://disneyanimation.com/publications/computer-assisted-animation-of-line-and-paint-in-disneys-paperman/)：3Dから得た速度場で作画の線を運び、作画の制御を残す。 | 立体は遮蔽と動きのガイド。輪郭の現れ・消えは別所有で、誤ったベクトルに線を渡さない。隠れた目や袖に線が残る負例を作る。 |
| コマ割りとCG／作画の使い分け | [OLM・Polygon Picturesの制作担当者によるSIGGRAPHインタビュー](https://blog.siggraph.org/2022/10/cg-takeover-in-japanese-animation.html/)、[Sony Pictures ImageworksのSpider-Verse制作解説](https://www.imageworks.com/our-craft/feature-animation/movies/spider-man-spider-verse)：作画の露出間隔と滑らかなCGを使い分ける。 | カメラ・芝居・口・髪・効果を別の露出表に。全チャンネル一斉に補間する版は対照にし、力点や溜めを失わないか見る。 |
| 衣装の重なりと折れ目 | [Disney, Wrapped Clothing on Raya](https://www.disneyanimation.com/publications/wrapped-clothing-on-disney-s-raya-and-the-last-dragon/)：型紙を単に押し出さず、巻き順と折り方から形を作り、動作と仕立てを往復する。 | 表地・返し・金縁・裏地の接触を別々に記録。新規交差、ひだの順番の入れ替わり、表から見える段差を止める。 |
| 絵の質感を時間に固定 | [Meier, Painterly Rendering for Animation](https://disneyanimation.com/publications/painterly-rendering-for-animation/)：筆触がフレーム間でランダムに移動せず面に付着する。 | 色や筆触をキャラの面に固定。画面由来の光芒だけ別層に。カメラと光を分けて動かし、静止部の模様がチラつく対照と比較する。 |
| 早い段階で最終ルックを確認 | [Disney, A Pipeline for Effective and Extensible Stylization](https://www.disneyanimation.com/publications/a-pipeline-for-effective-and-extensible-stylization/) と [Character Stylization in Wish](https://disneyanimation.com/publications/character-stylization-in-disney-s-wish/)：工程上流にも最終画に近いプレビューを渡し、形状、光、線、最後の合成を往復。 | クレイと最終画を同時に確認。形を直すべきところを光で隠さず、いい原画・演技があれば元のルックも比較対象として維持する。 |

## 使い方：技法一つにつき実カットで一つの反証

1. 先に守る演出の意図、見える輪郭、台詞の間、撮影時刻を記録する。
2. 変更するものを一種類に限定し、同じ原画・視点・時刻で「元」「案」「意図的な失敗」を見比べる。
3. 見えなくなった部位は不明として飛ばす。単眼の形で3Dを一意に復元した扱いはしない。
4. 各部位を判定し、位相が変わったり守る輪郭が崩れたりした版を戻す。平均類似度・GPU速度だけで昇格させない。

`astrally docs studio --motion-trace OBSERVATIONS.json` は、作画上の二次動作を
画面座標だけでなく、頭の二つの目印を基準に調べる補助手段。入力は時刻順の
`[{ordinal, pts, anchors:[[x,y],[x,y]], marks:{name:[x,y]}}]`。
`pts` は秒の文字列、隠れた部位は `null`。平行移動・一様拡大・回転を除くが、
姿勢によるパースや奥行きは除けない。輪郭の端点は同じ毛の追跡ではない。
