# 顔と髪の造形資料

2026年12月15日に指定画像11点と補足画像16点を目視した。以下の10区分は今回の設計上の比較軸。番号は資料の対応順で、キャラクターの再現や人気順を意味しない。

- 全画像を外部の比較資料として扱う。利用許諾や再配布権は取得していない。画像をリポジトリ、テクスチャ、学習用データ、納品ファイルに含めない。
- 各見出し直下の作品公式ページと「公式」欄の画像を確認した。転載、記事、Xの掲載元リンクは依頼文から転記。画像本体は確認したが、それらの初出、投稿内容、PVの映像は検証していない。
- 表のハッシュは取得時の画像バイト列の SHA-256 先頭12桁。画像の差し替えや配信形式の変更があれば、改めて実物を確認する。見えない角度は推測で埋めず、自作モデルを回して確かめる。
- 以下の造形メモは観察をもとにした作業提案。既存作品固有の顔、髪飾り、配色を組み合わせて再現しない。各モデルでの実装状況や審査結果は別途確認する。

## 正面の比率

各IDの先頭の画像から正面に近い顔を選んだ。矩形は元画像の左上を原点にした x, y, 一辺の長さ（px）。正方形を300 pxに揃え、目の中央からあご下端までの縦距離を D とした。下表の D 以外の測定値は D に対する比。目幅・高さは片眼の開き、虹彩は見える横幅、鼻と口は目の高さからの下がり、口幅は両端間。頬は口の高さで見える顔の幅を示す。髪や陰で隠れた部分を含むため下限の目安として使う。

| ID | 矩形 | D (px) | 両眼中心間 | 目幅 | 高さ | 虹彩 | 鼻 | 口 | 口幅 | 頬 |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 01 | 595,415,236 | 77 | 0.88 | 0.42 | 0.30 | 0.27 | 0.27 | 0.61 | 0.40 | 1.25 |
| 02 | 592,318,236 | 77 | 0.94 | 0.43 | 0.27 | 0.27 | 0.31 | 0.68 | 0.21 | 1.19 |
| 03 | 663,58,182 | 98 | 0.90 | 0.45 | 0.28 | 0.28 | 0.35 | 0.63 | 0.40 | 1.12 |
| 04 | 116,5,92 | 92 | 0.92 | 0.43 | 0.24 | 0.28 | 0.37 | 0.64 | 0.29 | 1.04 |
| 05 | 137,48,172 | 90 | 0.92 | 0.44 | 0.37 | 0.33 | 0.31 | 0.62 | 0.43 | 1.13 |
| 06 | 398,20,157 | 67 | 0.96 | 0.46 | 0.43 | 0.27 | 0.39 | 0.61 | 0.33 | 1.07 |
| 07 | 175,48,168 | 85 | 0.78 | 0.42 | 0.21 | 0.24 | 0.38 | 0.67 | 0.22 | 0.99 |
| 08 | 15,0,220 | 101 | 0.77 | 0.36 | 0.20 | 0.18 | 0.31 | 0.57 | 0.34 | 1.05 |
| 09 | 210,182,123 | 84 | 0.86 | 0.51 | 0.36 | 0.32 | 0.38 | 0.68 | 0.19 | 1.31 |
| 10 | 294,965,224 | 85 | 0.93 | 0.55 | 0.34 | 0.33 | 0.27 | 0.66 | 0.14 | 1.32 |

手で読み取った概数。小さな絵、特に04では元画像の1画素が D の約4%に相当する。05は開口、08は軽い斜め、10は片目に前髪が重なる。目尻・眉の向きには前髪や演技の影響が大きいため、下のメモも合わせて読む。実寸の復元や合否の閾値には使わない。

あごへ向かう輪郭は、目から下へ 0.8 D、0.9 D の高さで左右の幅を測った。眉は瞳の上で読める線までの高さを取った。前髪と重なる線は特に誤差が大きい。表中の「―」は判読を見送った箇所。

| ID | 0.8 D の幅 / D | 0.9 D の幅 / D | 目から眉 / D | 線の特徴 |
|---|---:|---:|---:|---|
| 01 | 0.91 | 0.48 | 0.47 | 丸く山が高い |
| 02 | 0.82 | 0.42 | 0.40 | 外側がほぼ水平 |
| 03 | 0.69 | 0.40 | 0.42 | 目尻が少し上向き |
| 04 | 0.73 | 0.39 | 0.43 | 眉頭がやや低い |
| 05 | 0.81 | 0.44 | 0.57 | 上まぶたと眉に丸み |
| 06 | 0.78 | 0.42 | 0.49 | 弧を描く眉と短い目尻 |
| 07 | 0.74 | 0.39 | 0.24 | 眉が低く、上まぶたに近い |
| 08 | 0.82 | 0.46 | 0.26 | 眉山が外寄り、目尻が長い |
| 09 | 0.75 | 0.39 | ― | 前髪で眉が欠ける |
| 10 | 0.82 | 0.46 | ― | 前髪で眉が欠け、上まぶたが平ら |

横顔では、07のアニメ画像で鼻先 x≈359、上唇 x≈368、目の高さ y≈149、あご y≈196。08の横顔では順に x≈219、208、y≈122、193。画面上の鼻先と上唇の水平差はそれぞれ約0.19 D、0.15 D。正面で描かれた鼻の点の大きさだけで奥行きを決めると、この差を見落とす。頬の奥行きは正面から測れない。斜めでの頬の張りと、横顔の唇からあごへの段差を独立して検証する。

## 画像の出典と着眼点

### 01　明朗　錦木千束

[『リコリス・リコイル』公式](https://lycoris-recoil.com/character/) [公式PV](https://www.youtube.com/watch?v=RBmX7F2gVNY)

丸みのある上まぶたに対し、笑うと下まぶたがせり上がる。あごの先を少し丸め、頬下の曲線を短く。

| 資料 | 掲載元 | 寸法 (px) | SHA-256 先頭 |
|---|---|---|---|
| [正面・横・斜め・笑顔](https://static.zerochan.net/Nishikigi.Chisato.full.3880900.jpg) | [Zerochan 転載](https://www.zerochan.net/3880900) | 1851×2339 | `969fb0c5b256` |
| [笑顔と斜め顔](https://lycoris-recoil.com/assets/img/character/face_chisato.png) | 公式 | 512×240 | `93ea8621d5d5` |

### 02　冷静　井ノ上たきな

[『リコリス・リコイル』公式](https://lycoris-recoil.com/character/?chara=takina) [公式映像一覧](https://lycoris-recoil.com/movie/)

01より低い上まぶた、長いこめかみの線。斜め下を向いても視線が読めるよう、上まぶたと瞳の重なりを調整する。

| 資料 | 掲載元 | 寸法 (px) | SHA-256 先頭 |
|---|---|---|---|
| [正面・横・上下・閉眼](https://static.zerochan.net/Inoue.Takina.full.3880902.jpg) | [Zerochan 転載](https://www.zerochan.net/3880902) | 1851×2339 | `0f3311e91ed1` |
| [あおりと伏し目](https://lycoris-recoil.com/assets/img/character/face_takina.png) | 公式 | 512×240 | `571158245f88` |

### 03　華やか　喜多川海夢

[『その着せ替え人形は恋をする』公式](https://bisquedoll-anime.com/1st/character/)

上まつげの太い外端と、短く離れた下の線。斜めの笑顔では頬を上げ、左右の目と口角を同じ量だけ動かさない。

| 資料 | 掲載元 | 寸法 (px) | SHA-256 先頭 |
|---|---|---|---|
| [正面・笑顔](https://a.storyblok.com/f/178900/873x595/0904f75aa2/9f68a3bbc5520c83eb707d753f127d301641584074_main.jpg/m/filters%3Aquality%2895%29format%28webp%29) | [Crunchyroll 記事](https://www.crunchyroll.com/news/seasonal-lineup/2022/1/8/my-dress-up-darling-crunchyroll-winter-2022-spotlight) | 873×595 | `431fe9b1f981` |
| [正面](https://bisquedoll-anime.com/1st/assets/img/character/face_1_1.png) | 公式 | 440×440 | `2264a0a6aefd` |
| [斜めの笑顔](https://bisquedoll-anime.com/1st/assets/img/character/face_1_2.png) | 公式 | 440×440 | `d5d9cf486cf5` |

### 04　気品　四宮かぐや

[『かぐや様は告らせたい』公式](https://kaguya.love/2nd/character/) [公式の表情設定告知](https://kaguya.love/1st/news/?article_id=49393)

細い眉とやや直線的な上まぶた。目を閉じると目尻の線が残り、口をわずかに開けてもあごの先は細い。

| 資料 | 掲載元 | 寸法 (px) | SHA-256 先頭 |
|---|---|---|---|
| [正面と表情](https://preresearch.image.itmedia.co.jp/nl/articles/1904/07/kontake1607966_180407kaguya02.jpg) | [ITmedia 記事](https://nlab.itmedia.co.jp/cont/articles/3289573/) | 590×542 | `dad3ffb2404f` |
| [斜め・開眼](https://kaguya.love/2nd/assets/img/chara/img_face01-1.png) | 公式 | 250×250 | `331a111c2154` |
| [伏し目・閉眼](https://kaguya.love/2nd/assets/img/chara/img_face01-2.png) | 公式 | 250×250 | `1ff10da059f7` |

### 05　丸顔　藤原千花

[『かぐや様は告らせたい』公式](https://kaguya.love/2nd/character/)

04より縦に大きく開いた目とふっくらした頬。喜びの閉眼は中央が高い。髪を消し、笑顔の口とあごの余白を確かめる。

| 資料 | 掲載元 | 寸法 (px) | SHA-256 先頭 |
|---|---|---|---|
| [正面と表情](https://pbs.twimg.com/media/Dwg6DUWUYAAAf9L.jpg) | [公式X掲載との指定](https://x.com/anime_kaguya/status/1083196732517666816) | 996×996 | `976e23673bef` |
| [喜びの閉眼](https://kaguya.love/2nd/assets/img/chara/img_face03-1.png) | 公式 | 250×250 | `c3fda30c4643` |
| [斜め・開口](https://kaguya.love/2nd/assets/img/chara/img_face03-2.png) | 公式 | 250×250 | `70563e7d15c1` |

### 06　自然な演技　黄前久美子

[『響け！ユーフォニアム』公式](https://tv.anime-eupho.com/sp/character/kumiko/) [第2期](https://tv2nd.anime-eupho.com/character/kumiko/)の[携帯版](https://tv2nd.anime-eupho.com/sp/character/kumiko/)で補足資料を確認。

内側から立ち上がる眉に対し、目尻に短い筆の抜きがある。頬の隣のカールをあごと一緒に持ち上げない。

| 資料 | 掲載元 | 寸法 (px) | SHA-256 先頭 |
|---|---|---|---|
| [正背・表情線画](https://tv.anime-eupho.com/sp/img/character/kumiko.png) | 公式 | 640×722 | `f4bdd005740d` |
| [第2期の正背](https://tv2nd.anime-eupho.com/img/character/figure/kumiko01.png) | 公式 | 510×724 | `179a841b9be7` |
| [第2期の正面と斜めの線画](https://tv2nd.anime-eupho.com/img/character/figure/kumiko02.png) | 公式 | 552×388 | `e0fd62d179f4` |

### 07　繊細　ヴァイオレット

[『ヴァイオレット・エヴァーガーデン』公式](https://tv.violet-evergarden.jp/character/)

細い上まつげが外に向かって分岐。横顔では額から鼻へ小さなくぼみがあり、唇とあごも独立した起伏を持つ。編み込みは後頭部の面に沿わせる。

| 資料 | 掲載元 | 寸法 (px) | SHA-256 先頭 |
|---|---|---|---|
| [アニメ正面と横顔](https://tv.violet-evergarden.jp/img/character/violetImg.png) | 公式 | 530×520 | `6093963b72d3` |
| [書籍版の比較用。アニメの採寸から除外](https://www.kyotoanimation.co.jp/books/violet/img/character/chara01.png) | [京アニ公式書籍ページ](https://www.kyotoanimation.co.jp/books/violet/character/) | 1030×865 | `f4487d9227c3` |

### 08　神秘的　フリーレン

[『葬送のフリーレン』公式](https://frieren-anime.jp/character/chara_group1/1-1/)

下まぶたと口を短く軽く。斜めから俯瞰になるにつれ、遠い目の幅と眉の見え方が変わる。耳を隠して確認する。

| 資料 | 掲載元 | 寸法 (px) | SHA-256 先頭 |
|---|---|---|---|
| [正面寄り](https://frieren-anime.jp/wp-content/uploads/2023/08/chara1_face1.jpg) | 公式 | 248×248 | `3535edcbb861` |
| [斜め・あおり](https://frieren-anime.jp/wp-content/uploads/2023/08/chara1_face2.jpg) | 公式 | 248×248 | `da2e4463e101` |
| [横顔](https://frieren-anime.jp/wp-content/uploads/2023/08/chara1_face3.jpg) | 公式 | 248×248 | `a42522f5c53c` |
| [俯瞰・斜め](https://frieren-anime.jp/wp-content/uploads/2023/08/chara1_face4.jpg) | 公式 | 248×248 | `07f9a8d4d0d9` |
| [全身正面と横](https://frieren-anime.jp/wp-content/uploads/2023/08/chara1_full2.png) | 公式 | 750×683 | `eb9295b0246d` |

### 09　猫目　猫猫

[『薬屋のひとりごと』公式](https://kusuriyanohitorigoto.jp/season1/)

水平に近い眉から片側だけ下げる演技が目を引く。冷めた目と見開いた目を分け、口のゆがみを素顔に残さない。

| 資料 | 掲載元 | 寸法 (px) | SHA-256 先頭 |
|---|---|---|---|
| [斜めと表情3種](https://kusuriyanohitorigoto.jp/season1/assets/img/top/chara/chara1_img.png) | 公式 | 550×502 | `2bfdca2ad07b` |
| [同じ図の携帯版](https://kusuriyanohitorigoto.jp/season1/assets/img/top/chara/chara1_img_sp.png) | 公式 | 564×864 | `fa9e74c367c9` |

### 10　中性的　山田リョウ

[『ぼっち・ざ・ろっく！』公式](https://bocchi.rocks/omnibus/character/ryo.html)

上まぶたは水平に近く、下まぶたまでの距離を詰める。短い下顔面の輪郭と左右で異なる髪の分量を別々に調整する。

| 資料 | 掲載元 | 寸法 (px) | SHA-256 先頭 |
|---|---|---|---|
| [正面・斜め・横・目元](https://i0.hdslb.com/bfs/new_dyn/12593c03196df1196d0774a94a3d146f16193877.jpg%401192w) | [bilibili 転載](https://www.bilibili.com/opus/940082450605801474) | 1192×1725 | `7f8ad2e42470` |
| [劇場版の正面](https://bocchi.rocks/omnibus/assets/img/page/character/ryo/image_movienew.png) | 公式 | 1160×2240 | `beb9ba774faa` |

## 造形・リグの検討に使う資料

1. [ASWアカデミー](https://www.arcsystemworks.jp/academy/)のキャラモデリング TIPS 第2・3回は斜め顔の目と輪郭、第4・5回は法線制御を扱う。制作時は正面で決めた頭部を左右45度に振り、遠い目が輪郭を割る位置と、まつげがこめかみに重なる位置を記録する。まず形状を直し、明暗による錯視と切り分ける。
2. [GDC 2015 講演資料、pp.16–24](https://media.gdcvault.com/gdc2015/presentations/Motomura_Junya_GuiltyGearXrd.pdf#page=16)と[4Gamerの講演記事](https://www.4gamer.net/games/216/G021678/20150317055/)では、細かな形状を維持しつつ法線を整理して影の分断を抑える方法、背面を使う輪郭線を紹介している。頬に細切れの影が出た場合は、輪郭を保持して頬の法線だけを整え、同じ光で比較する。セルの明暗境界はしきい値を可変にし、左右と背面から光を当てて境界が飛ぶ箇所を探す。
3. [Blender 5.3 マニュアル](https://docs.blender.org/manual/en/latest/animation/shape_keys/introduction.html)によると、相対シェイプキーは参照形状からの差分を重みづけして加える。対応頂点が一致するメッシュ内で、本人の骨格、表情、必要な補正を独立したキーにする。片目の閉眼と笑顔を同時に最大にし、まつげが眼球に埋まる場合はその組み合わせにだけ補正を加える。
4. [あにつく2019の講演記事](https://cgworld.jp/feature/202002-atsuc2019-03.html)ではカメラの向きと焦点距離に応じた補正が紹介された。[2023年のオレンジ取材](https://cgworld.jp/article/202304-triguns1.html#chapter2)では角度のみで駆動する版と、口パクと補正順の課題が説明されている。角度補正を試す場合は、同じ顔を同じ角度でレンズだけ変えて比較する。顔のローカル座標で視線方向を求め、補正を左右別々に滑らかに混ぜる。無補正の形状を保存し、横を向きながら母音を切り替える試写で唇の閉鎖と復帰を確認する。
