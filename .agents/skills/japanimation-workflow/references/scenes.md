# 場面別ワークフロー

[顔と会話](#顔と会話) ｜ [身体と日常動作](#身体と日常動作) ｜ [スポーツ・音楽・群衆](#スポーツ・音楽・群衆) ｜ [美術・カメラ・乗り物](#美術・カメラ・乗り物) ｜ [天候・水・火・光](#天候・水・火・光) ｜ [時間帯と心理表現](#時間帯と心理表現) ｜ [CG合成の修正](#cg合成の修正) ｜ [遮蔽と表情の修正](#遮蔽と表情の修正) ｜ [役柄ごとの動き](#役柄ごとの動き) ｜ [芝居と撮影の引き継ぎ](#芝居と撮影の引き継ぎ)

作画と中割りの対象はキャラクターのみ。背景・乗り物・環境効果・カメラに関する項目は3DCG工程への指示として使う。
「作画」は画面で読ませる芝居と形、「撮影」は合成・カメラ・光の受け渡し、「再検査」は失敗の見分け方と修正先。
技法のリンクから[手順](techniques.md)と[取材・制作記録](sources.md)へ進む。
複合場面では先頭に主役の芝居を選び、接点、空間、光の順に足す。[カット記入例](cut.md)に採否を残す。
検索語は候補を探す手掛かり。例えば `astrally docs japanimation --search "雨の夜に走って振り向く"` で探し、
`astrally docs japanimation --plan glance run rain night` で一つの作業票にまとめる。

## 顔と会話

### character-modeling

**アニメキャラクターの3Dモデリング基礎**

- 検索　アニメキャラクター生成 アニメキャラ生成 フル3Dアバター VTuber 設定指示書 キャラクター設定 全身8方向 8方向 斜め後ろ 3Dキャラクター 3Dモデリング 人物モデリング ターンアラウンド キャラモデリング modeling modelling turnaround
- 作画　人物ごとに正面・斜め前のマスターを審査し、全身8方向と素体・髪・目・鼻・口の計13枚以上を載せた設定指示書を本制作前にそろえる。顔の拡大図と正面・両横・背面の4面図を確認し、不足分は生成して審査する。映像の抜粋は観察用に分ける。
- 撮影　制作AIに人物ID、プロジェクトのルート、原画と承認状況、作業指示全文（character_prompt）を渡し、全14工程を実行させる。設定画の独立審査後に、全身の比率、頭の断面、瞳と横顔、髪、衣装と質感の順で立体を確認する。全方向の照合を経て骨と表情を作り、リグ承認後に振り向きを試す。
- 再検査　C++から再生成したGLBを開き直し、全方向で顔の同一性、毛束の裏、衣装の左右差、足裏と床を再確認する。初期照合は各画像90%以上、最終照合は全画像でRGBA差分0画素。目視と承認を別に記録する。成果物と検証記録はプロジェクトの3d_dataに人物別・版別に保存する。
- 技法　[model-sheet](techniques.md#model-sheet) [head-sections](techniques.md#head-sections) [eye-profile](techniques.md#eye-profile) [hair-sections](techniques.md#hair-sections) [costume-light](techniques.md#costume-light) [character-rig](techniques.md#character-rig) [turn-test](techniques.md#turn-test)

### face-library

**顔と髪の編集用テンプレート**

- 検索　顔テンプレート 顔モデル 顔リグ 髪型 母音 顔の造形 3Dモデリング 髪のカーブ
- 作画　承認画と髪なしの輪郭、左右45度の遠い目、横顔の鼻先と口元を比べる。眉とまぶたの間隔を決める。
- 撮影　astrally faces list --approved で選び、faces derive で個体を一度だけ保存する。髪型A・Bと髪なしを同じカメラで比較する。Blenderの編集元はPythonで顔をmm単位で調整し、髪を1本ずつカーブで生成する。肌を含む全材質をマテリアルノードで作り、テクスチャ画像は0枚とする。
- 再検査　未承認の候補はデザイン検討専用とする。造形・照合・リグの承認後に瞬き・笑顔・振り向きをCyclesで実レンダリングする。両目の閉じ、母音、髪と衣装の接触を確認する。
- 技法　[lids](techniques.md#lids) [mouth](techniques.md#mouth)

### talk

**二人の会話と切り返し**

- 検索　会話 対話 セリフ 台詞 切り返し 視線 目線
- 作画　二人の目の高さと相手を見る点を平面図に置く。聞き手が意味を受け取る瞬間を台詞とは別に描く。
- 撮影　肩越しの前景を分け、逆側の画でも視線先と画面左右を照合する。
- 再検査　相手が移動したように見えたら、両カットの目の高さと視線軸を原図で再確認。
- 技法　[layout](techniques.md#layout) [lids](techniques.md#lids) [mouth](techniques.md#mouth) [cut](techniques.md#cut)

### whisper

**ささやきから強い一言へ**

- 検索　囁き ささやき 口パク 発声 叫び リップシンク プレスコ
- 作画　息を吸う胸、閉じた唇、開く顎、語尾に残る頬を音源に振る。大声では首筋まで動かす。
- 撮影　口内と顎下の影を分け、横顔でも歯と唇の前後を保つ。
- 再検査　無音でも声量差が読めるか。閉鎖音が抜けたら音頭と唇を照合。
- 技法　[beat](techniques.md#beat) [mouth](techniques.md#mouth) [shadow](techniques.md#shadow)

### blink

**まばたきと目の芝居**

- 検索　目パチ 瞬き まばたき 閉眼 ウインク 伏し目
- 作画　視線を外す前後のどちらで閉じるか決め、閉じる速さと開く速さを変える。
- 撮影　前髪とまつ毛のマットを分けて瞳の反射をまぶたで隠す。
- 再検査　閉眼でも反射が残る時は層順、目尻が跳ねる時は中目の形を修正。
- 技法　[lids](techniques.md#lids) [clean](techniques.md#clean) [matte](techniques.md#matte)

### glance

**呼ばれて振り向く**

- 検索　振り向 振向 振り返 振りむ ふりむ 見返る 顔の回転 横顔
- 作画　音に気づく瞳、首、肩の順を決め、正面から横顔まで奥の頬と耳の出入りを描く。
- 撮影　髪のかぶりと襟の影を別に通し、顔の向きで縁光を切る。
- 再検査　鼻が止まって頭だけ回る時は首軸を取り直す。肩の到着後も髪を追う。
- 技法　[turn](techniques.md#turn) [tap](techniques.md#tap) [delay](techniques.md#delay) [rim](techniques.md#rim)

### pause

**言葉をのみ込む沈黙**

- 検索　間を置く 無言 沈黙 ためらい 溜め 息 呼吸
- 作画　言いかけの顎を閉じ、視線を保ったまま鎖骨の上下と指の緩みで時間を描く。
- 撮影　カメラを固定し胸元の陰とまつ毛の線を残す。環境の動きを台詞の代わりにしない。
- 再検査　音を切って決心が変わる位置を探す。曖昧なら息の切替を引き直す。
- 技法　[sheet](techniques.md#sheet) [mouth](techniques.md#mouth) [pose](techniques.md#pose)

### smile

**笑顔がほどける**

- 検索　微笑 笑う 笑っ 笑顔 笑い 表情変化 喜び
- 作画　本音が出る箇所を眉、頬、口角から一つ選び、残りが追う順を決める。
- 撮影　照明を固定し、下まぶたと頬の色境界が同じ弧に沿うようにする。
- 再検査　顔全体が一斉に動けば各部の開始点を再配分。歯列のちらつきも確認。
- 技法　[lids](techniques.md#lids) [mouth](techniques.md#mouth) [clean](techniques.md#clean)

### cry

**こらえた涙が落ちる**

- 検索　涙 泣き 泣く 号泣 うるむ
- 作画　水が下まぶたに溜まり、縁を越え、頬から離れる形を描く。瞬きと流れ出しをつなぐ。
- 撮影　顔の面に沿う膜と離れた滴を分け、光源側の小さな反射を残す。
- 再検査　頭の回転で涙が肌を滑れば接着区間と落下開始の座標を分け直す。
- 技法　[lids](techniques.md#lids) [shape](techniques.md#shape) [surface](techniques.md#surface)

### surprise

**驚きとギャグの落差**

- 検索　驚き びっくり ギャグ コメディ デフォルメ リアクション
- 作画　平常の顔、収縮、見開き、戻りを描き、誇張する一瞬のシルエットを選ぶ。
- 撮影　顔の周囲を簡略化し、筆線や残像は転換時だけに重ねる。
- 再検査　過剰に長い崩しで別人に見えたら通常の顔に戻る原画を前へ寄せる。
- 技法　[pose](techniques.md#pose) [lids](techniques.md#lids) [smear](techniques.md#smear)

## 身体と日常動作

### walk

**歩き出しと立ち止まり**

- 検索　歩行 歩き 歩く 歩い 散歩 足滑り 足が滑 接地
- 作画　最初に荷重を抜く足を決め、最後の一歩で腰が支持足へ追い付くまでを描く。
- 撮影　地面の印と足裏を登録し、踵が離れるにつれ接地影を狭める。
- 再検査　足の裏が床を流れたら、腰の移動、足の支点、背景の送りを順に切り分ける。
- 技法　[step](techniques.md#step) [force](techniques.md#force) [shadow](techniques.md#shadow)

### run

**走りと急制動**

- 検索　走り 走る 走っ 駆け ダッシュ 急停止 疾走
- 作画　蹴り、空中、接地、沈みをつなぎ、止まる前に足を腰より先へ出す。手と胸は遅れて収める。
- 撮影　靴と路面を同じカメラで追い、接地後に砂や水が離れる層を置く。
- 再検査　背景を止めて推進が読めるか。跳ね過ぎは腰の弧、滑りは支持区間を直す。
- 技法　[step](techniques.md#step) [arc](techniques.md#arc) [delay](techniques.md#delay) [guide](techniques.md#guide)

### stairs

**階段を上り下りする**

- 検索　階段 段差 上る 下りる 坂道
- 作画　各段の奥行きと高さを側面図に描く。上りは先に荷重を引き上げ、下りは着地脚を緩める。
- 撮影　踏み面を投影し、蹴込みや手すりで隠れる足をマスクする。
- 再検査　一段飛ばしや足先の貫通を側面と本番画角で追い、段ごとの支持を再指定。
- 技法　[guide](techniques.md#guide) [step](techniques.md#step) [book](techniques.md#book)

### jump

**跳躍と着地**

- 検索　ジャンプ 跳躍 着地 跳ぶ 飛び降り 落下
- 作画　沈みから踏み切り、頂点、着地、吸収を置く。空中で伸縮する手足と重心軌道を分ける。
- 撮影　床に落ちる影の位置と幅を高度で変え、接触するコマで足元につなぐ。
- 再検査　空中で軌道が折れたら腰の弧、着地が軽ければ膝の沈みと影を修正。
- 技法　[arc](techniques.md#arc) [force](techniques.md#force) [shadow](techniques.md#shadow)

### sit

**座る・立ち上がる**

- 検索　着席 座る 立ち上が 椅子 腰掛け
- 作画　座面に触れる前後で支持を足から骨盤へ移す。立つ時は胸を足上に運ぶ。
- 撮影　座面の圧縮と衣装の折れを別に描き、背もたれと肘の前後を合わせる。
- 再検査　臀部が浮く時は座面高、布が突き抜ける時は接触時のひだを再設計。
- 技法　[force](techniques.md#force) [guide](techniques.md#guide) [delay](techniques.md#delay)

### lift

**重い荷物を持ち上げる**

- 検索　荷物 持ち上げ 重さ 重量 押す 引く
- 作画　指を掛け、肘が張り、腰を落としてから荷が離れる。置いた後の肩の抜けまで描く。
- 撮影　荷の底面と床の隙間が開く瞬間に接地影を切り替える。
- 再検査　腕だけ先に伸びたら荷の離床コマと足の踏ん張りを同じ表に戻す。
- 技法　[hands](techniques.md#hands) [force](techniques.md#force) [shadow](techniques.md#shadow)

### give

**手渡しと握手**

- 検索　手渡 受け渡し 握手 指先 つかむ 掴む 持つ
- 作画　渡す手と受ける手の支えが重なる区間を置き、親指と他指が離れる順を決める。
- 撮影　小物を基準に奥指、物、手前指を分け、双方の落ち影を切り替える。
- 再検査　物が瞬間移動すれば両手を外して物の弧を確認。指の消失はマットを直す。
- 技法　[hands](techniques.md#hands) [tap](techniques.md#tap) [matte](techniques.md#matte)

### door

**扉を開けて入る**

- 検索　ドア 扉 入室 引き戸 ノブ
- 作画　取っ手を握る位置と支点を決め、体を逃がす動きと手が離れる相を描く。
- 撮影　回転扉は軸、引き戸はレールを登録。開口から見える美術と床の光を連動させる。
- 再検査　手の滑り、扉裏の空白、光の先行を別々に確認して該当層を直す。
- 技法　[hands](techniques.md#hands) [guide](techniques.md#guide) [book](techniques.md#book) [rim](techniques.md#rim)

### eat

**食べる・飲み込む**

- 検索　食事 食べ 飲む 咀嚼 箸 コップ
- 作画　運ぶ量を決め、唇が触れる前後で一口分を減らす。顎、喉、息の戻りをつなぐ。
- 撮影　食器の縁と口、箸先と食材の遮蔽を分け、傾きに対して液面を描く。
- 再検査　口が空のまま動く時は接触と量の変化を同時刻で比較。
- 技法　[hands](techniques.md#hands) [mouth](techniques.md#mouth) [matte](techniques.md#matte)

### cook

**湯気の立つ料理の寄り**

- 検索　料理 飯テロ 麺 湯気 炊きたて 調理
- 作画　麺や具の重み、持ち上げた時の滴、湯気が香りを運ぶ向きを描く。
- 撮影　器と食材の絵肌を貼り分け、湯気を顔の前と奥に分けて濃さを調整。
- 再検査　湯気を抜いても食感が残るか。模様の滑りと口を隠す濃度を直す。
- 技法　[vapor](techniques.md#vapor) [surface](techniques.md#surface) [shape](techniques.md#shape)

### wind

**風で髪や衣装がなびく**

- 検索　風 髪 なび マフラー スカート 布 揺れもの
- 作画　風上のひと束から根元、腹、先端へ曲がりを伝え、止み際の遅れを描く。
- 撮影　髪の手前と奥、布裏、体に落ちる影を分け、木の葉の流れも同じ風向きにする。
- 再検査　体ごと傾く時は根元、束が一枚になる時は位相と負形を調整。
- 技法　[delay](techniques.md#delay) [clean](techniques.md#clean) [shadow](techniques.md#shadow)

### hug

**抱き留める・支え合う**

- 検索　抱擁 ハグ 抱き 支え合う 二人芝居
- 作画　接触前の間を取り、胸と肩で勢いを受け、前腕から指へ圧を移す。
- 撮影　二人の腕と背中の前後表を作り、服のつぶれと接触影を合わせる。
- 再検査　顔を隠しても体重移動が読めるか。肩を抜ける手は反対側からも見直す。
- 技法　[force](techniques.md#force) [hands](techniques.md#hands) [matte](techniques.md#matte)

### continuity

**コマごとに絵は違うのに動きが飛ぶ**

- 検索　コマ間 各コマ フレーム間 滑らか スムーズ なめらか カクカク カクつ ガタつ 動きが飛 ポーズが飛 微振動 形が揺 関節角 ジャーク
- 作画　動き出し、最速、接触、収束を通しコマで指定。腰と作用点の軌道に各コマの印を打ち、間隔の急変を意図した箇所と照合する。
- 撮影　固定カメラの人物、カメラを戻した合成、書き出し後を同じ時刻で比較。足元は床、顔の細部は頭部に合わせて別に見る。
- 再検査　最初に跳ねる層を特定。前後の原画を保って中間原画と間隔を直し、意図した打点と復帰、隣のカットまで実速再生する。
- 技法　[spacing](techniques.md#spacing) [register](techniques.md#register) [arc](techniques.md#arc) [smear](techniques.md#smear)

### svg-3d-design

**SVG & 3D Design で題字と立体小物を設計する**

- 検索　SVG ベクター 題字 紋章 ロゴ 道具の設計 立体小物 パラメトリック CAD 3Dアセット
- 作画　OpenAIの SVG & 3D Design スキルを使う。承認画と表示寸法を揃え、題字や紋章の輪郭と重なりを編集可能なパスに分ける。
- 撮影　立体小物の厚み、支点、手との接点をBlenderで確認する。人物セルとは別に、カメラと同じ時刻で出力する。
- 再検査　SVGは納品寸法でのPNGと見比べる。3Dは本番の画角と別角度で接続を確認する。保存版を開き直し、一部を編集して全体への影響を調べる。
- 技法　[design](techniques.md#design) [guide](techniques.md#guide) [book](techniques.md#book)

### world-first

**物理世界で芝居を確かめてから原画を描く**

- 検索　物理世界 世界主導 世界モデル 物理シミュレーション 世界状態 接地イベント world-first JEPA 接地拘束 走りながら振り返る
- 作画　設定画の承認後、脚本の意図に沿って重心、支持足、首、毛束と衣服を動かす。カメラを選び、投影を基にAstraが表情と線を描く。誇張する点と理由を記録する。
- 撮影　astrally direct world world.json NEW_TAKE --guides で毎コマの状態を確認。カメラの変更には --reuse を使う。支持開始に landing ID を付け、人物別の混合打ちと世界の時刻を分け、合成時に world を照合する。
- 再検査　接地のずれは骨格と拘束、毛束の消失はIDと作画、影のずれは光と代理形状を先に調べる。該当工程を直し、同じ時刻と全区間で再確認する。
- 技法　[guide](techniques.md#guide) [step](techniques.md#step) [turn](techniques.md#turn) [hair-dynamics](techniques.md#hair-dynamics) [mixed-exposure](techniques.md#mixed-exposure) [register](techniques.md#register)

### cel-cg

**2Dセルと不可視プロキシで撮影する**

- 検索　hybrid ハイブリッド 不可視プロキシ 3Dプロキシ 2Dセル 3DCG合成 古いマスク 1コマずれ 原画比較 同位相 2コマ打ち 3コマ打ち 接地影 深度 OpenEXR Cycles
- 作画　承認したアートワークと投影ガイドから人物別に原画と理想形を描く。中割りは透過セルだけに適用し、人物別に1〜3コマ打ちを選ぶ。
- 撮影　Blenderで人物の代理形状をカメラから隠し、影と反射を残す。素材を確認して astrally direct hybrid hybrid.json --lock-inputs で固定。毎コマの投影と奥行きを使って astrally direct hybrid hybrid.json NEW_TAKE で合成する。
- 再検査　同じセルの表示中も足と床の接点、前景の遮蔽、影の向きを追う。direct cut-report の phases で顔・袖・手を同位相でも比較する。顔の回り込みには追加原画、手と道具の交差には専用マスクを用意する。
- 技法　[guide](techniques.md#guide) [register](techniques.md#register) [book](techniques.md#book) [multi](techniques.md#multi) [palette](techniques.md#palette)

### rife

**原画の間を補間して動きを試す**

- 検索　RIFE-Metal 中割り 自動補間 フレーム補間 高FPS化 キーフレーム 原画間 理想形 中割りAI AI中割り
- 作画　人物別に極、接触、方向転換の原画を決める。各補間区間の片端以上に承認済みの理想形を置き、透過セル・通しコマ・SHA-256・承認者・守る特徴を KEYS/character.json に記す。
- 撮影　人物だけを astrally direct inbetween KEYS NEW_TAKE --character ID --edit cut.json で試す。単独カットは --fps 24、高FPS化は --factor 2。背景は3DCG工程へ渡す。
- 再検査　理想形と前後の原画を全生成コマと照合する。目口、指、輪郭、透過、接地が崩れれば描き直し、承認後に理想形を追加して再生成する。
- 技法　[arc](techniques.md#arc) [spacing](techniques.md#spacing) [register](techniques.md#register)

### smooth

**連番をつないだ時に速い動きが細切れに見える**

- 検索　モーションブラー 動体ブレ 滑らか スムーズ 連番 動画結合 motion blur smoothness buttery
- 作画　固定カメラで中割りと接点を検査し、目、指、オバケなど残す線を指定する。
- 撮影　処理前の合成連番を保存し、ショットごとに動きの推定を区切る。0度と90度の試写を同じ音と尺で比べる。
- 再検査　二重線やにじみ、接触の遅れが出たら保護範囲と角度を見直す。元から跳ねる箇所は作画やカメラに戻る。
- 技法　[spacing](techniques.md#spacing) [shutter](techniques.md#shutter) [smear](techniques.md#smear)

## スポーツ・音楽・群衆

### swing

**球技の一打とフォロースルー**

- 検索　球技 野球 テニス スイング 打つ スポーツ
- 作画　足から腰、胸、手へ回転が伝わる順を描き、打点で球の軌道を切り替える。
- 撮影　打点を共通座標にし、残像を前後に分けて球と手を残す。
- 再検査　打音だけ先に聞こえたら接触画と音を合わせ、重さは支持脚から修正。
- 技法　[force](techniques.md#force) [beat](techniques.md#beat) [smear](techniques.md#smear)

### catch

**投球からキャッチまで**

- 検索　ボール 投げ キャッチ 捕球 パス
- 作画　放す指と球の弧を決め、受ける手が相手の勢いを吸収するまで描く。
- 撮影　手の前から掌の中へ球の層を移し、画面外を通る時間も保持する。
- 再検査　切り返しで球の高さや方向が飛べば一つの空間に軌跡を戻す。
- 技法　[arc](techniques.md#arc) [hands](techniques.md#hands) [cut](techniques.md#cut)

### chase

**追走とすれ違い**

- 検索　追走 追跡 すれ違 追い越 レース
- 作画　二人の足順と距離が縮む経過を俯瞰で決め、抜き去る瞬間の姿勢差を描く。
- 撮影　焦点人物だけを追い、道路の基準線と手前の遮蔽物を分ける。
- 再検査　前後関係の誤読は並ぶコマと抜けるコマの輪郭を開いて直す。
- 技法　[step](techniques.md#step) [multi](techniques.md#multi) [cut](techniques.md#cut)

### impact

**ぶつかる瞬間と反動**

- 検索　衝突 衝撃 インパクト アクション 反動 激突
- 作画　接触までの空間、つぶれる形、跳ね返る方向を決め、周辺の布や小物へ反動を送る。
- 撮影　粉塵と短い筆跡を別出力し、触れる輪郭を隠さない。
- 再検査　効果を切っても接触が分かるか。軽ければ受け側の遅れと形を修正。
- 技法　[force](techniques.md#force) [smear](techniques.md#smear) [hybrid](techniques.md#hybrid)

### sing

**歌唱とマイク**

- 検索　歌唱 歌う 歌い 歌っ マイク ボーカル デュエット
- 作画　ブレス、子音、伸ばす音、語尾を打ち、視線先と握り直しを声の強弱に合わせる。
- 撮影　マイクと口の間隔を追い、逆光でも唇と指の線を分ける。
- 再検査　口元、把持、照明を順に戻し、声の頂点で読めなくなる部位を特定。
- 技法　[beat](techniques.md#beat) [mouth](techniques.md#mouth) [hands](techniques.md#hands) [stage](techniques.md#stage)

### band

**弦楽器と鍵盤の演奏**

- 検索　ギター ベース 鍵盤 ピアノ 演奏 運指 バンド
- 作画　譜面と手元映像を対照し、音より前の指の移動、押さえる指、発音する手を別に記す。
- 撮影　楽器側の目印に指腹を登録し、弦と指、黒鍵と白鍵の遮蔽を合わせる。
- 再検査　音の直前から離すまでを往復。届かない時は手首と楽器の角度から直す。
- 技法　[beat](techniques.md#beat) [hands](techniques.md#hands) [capture](techniques.md#capture)

### drums

**打楽器の連打**

- 検索　ドラム 太鼓 打楽器 連打
- 作画　左右の打順と強拍を表にし、打面への到着と跳ね返りの高さを描き分ける。
- 撮影　打面の座標を固定し、速い軌道の跡を接触前後で切る。
- 再検査　音と接触の数を突き合わせ、二重に見える打点は残像を短くする。
- 技法　[beat](techniques.md#beat) [arc](techniques.md#arc) [smear](techniques.md#smear)

### dance

**ダンスと隊形変化**

- 検索　ダンス 踊り 踊る 踊っ 振付 群舞 フォーメーション
- 作画　拍ごとに支持脚と腰の向きを採り、揃える極と個別に遅れる目線・手首を分ける。
- 撮影　床の立ち位置、反射、裾の影を対応付け、回転時の前後入替を確認。
- 再検査　俯瞰で交差と足滑り、正面で顔の重なりを直す。
- 技法　[beat](techniques.md#beat) [capture](techniques.md#capture) [step](techniques.md#step) [delay](techniques.md#delay)

### concert

**ライブと客席の一体感**

- 検索　ライブ 舞台 ステージ 観客 ペンライト コンサート
- 作画　客席へ応える目線とメンバーの合図を決め、観客の反応に時間差を付ける。
- 撮影　主光、スクリーン、縁光、床反射、客席を分け、引きから寄りの明暗を調整。
- 再検査　点灯だけで拍を作っていないか無照明版と比較。主役が消えれば背景光を下げる。
- 技法　[stage](techniques.md#stage) [crowd](techniques.md#crowd) [beat](techniques.md#beat)

### crowds

**雑踏から一人を見つける**

- 検索　群衆 モブ 人混み 雑踏 通行人 駅前
- 作画　主役が見える隙間を先に取り、横断する人の歩幅と方向、立ち止まる人の反応を分ける。
- 撮影　近景を個別の遮蔽層にし、遠景は衣装の分布と影の密度を整理。
- 再検査　主役を見失う区間と重複する顔を探し、該当人物の経路と位相を変更。
- 技法　[crowd](techniques.md#crowd) [step](techniques.md#step) [book](techniques.md#book)

## 美術・カメラ・乗り物

### wide

**街や部屋を見せる導入**

- 検索　全景 導入 風景 街並み 室内 背景美術 ロング 建物 CG背景 背景CG 3DCG 画面設計
- 作画　人物の通り道、視線先、足元の基準点を3DCG工程に渡す。背景だけのカットはCGで制作する。
- 撮影　遠景の明暗を整理し、人物が通る場所の輪郭と空を分ける。
- 再検査　縮小で次の場所が読めない時は目印の配置と背景の筆密度を再調整。
- 技法　[design](techniques.md#design) [layout](techniques.md#layout) [air](techniques.md#air) [atlas](techniques.md#atlas)

### pan

**横移動と多層背景**

- 検索　横パン カメラパン パンする パンし PAN パン撮影 横移動 追い撮り マルチプレーン 視差
- 作画　開始・最速・停止で人物の位置を置き、柱による遮蔽と新たに見える範囲を3DCG側と確認する。
- 撮影　首振りと平行移動を区別し、手前の柱と遠景を共通カメラから送る。
- 再検査　前中後の三点で速度と端を追う。着地の跳ねは最後の間隔と隣のカットを直す。
- 技法　[multi](techniques.md#multi) [book](techniques.md#book) [cut](techniques.md#cut) [atlas](techniques.md#atlas)

### zoom

**顔への寄りと引き**

- 検索　ズーム 寄り 寄る 引き画 トラックアップ ドリー TU TB
- 作画　最も寄る時の瞳や輪郭を原寸で用意し、開始と終端に残る構図を決める。
- 撮影　画角変更と前進を選別し、最大倍率と移動範囲から原画実寸を検査する。
- 再検査　最寄りで線が甘ければ元絵へ戻る。背景が不自然に動けばレンズ設定を見直す。
- 技法　[lens](techniques.md#lens) [match](techniques.md#match) [multi](techniques.md#multi)

### orbit

**被写体の周りを回り込む**

- 検索　回り込 回転カメラ 廻り込み 旋回 カメラマップ 3DBG
- 作画　正面、横切り、背面の構図を取り、隠れていた頬や建物裏の形を先に用意。
- 撮影　床と壁を別投影し、面の裏は別原図へ。作画の輪郭と3Dの接点を登録する。
- 再検査　柱の伸び、左右反転、背景の穴を全経路で調べ、投影面やカメラを直す。
- 技法　[project](techniques.md#project) [guide](techniques.md#guide) [turn](techniques.md#turn)

### pov

**主観で駆け抜ける**

- 検索　主観 POV 一人称 手ブレ 手持ち 走り抜け
- 作画　視線の先と手前を横切る物の順を決め、足音に合わせた上下動と注視を別に描く。
- 撮影　滑らかな基準経路に揺れを足し、四隅とドア枠の見切れを再計算。
- 再検査　揺れを切っても進路が分かるか。酔う動きは上下量と停止直前の振動を調整。
- 技法　[project](techniques.md#project) [multi](techniques.md#multi) [beat](techniques.md#beat)

### focus

**前景から奥へ焦点を送る**

- 検索　ピント ボケ 被写界深度 フォーカス ラックフォーカス
- 作画　視線を移す理由を決め、前後の対象を両方とも鮮明に描き切る。
- 撮影　ボケる手前と背後を別出力し、両者が一時重なる区間を検討する。
- 再検査　境界が二重なら隠れた背景を埋める。何も読めない空白は受け渡し時刻を直す。
- 技法　[lens](techniques.md#lens) [book](techniques.md#book) [matte](techniques.md#matte)

### train

**車窓と車内の芝居**

- 検索　電車 列車 車窓 車内 バス つり革
- 作画　窓枠と顔を基準に揺れを描き、つり革と髪に別の遅れを持たせる。
- 撮影　車内、ガラス反射、近くの柱、遠景を分け、反射を窓の内側に切る。
- 再検査　車外と反射が同速なら座標を分離。窓柱の通過で顔が飛べば遮蔽を点検。
- 技法　[multi](techniques.md#multi) [project](techniques.md#project) [delay](techniques.md#delay) [matte](techniques.md#matte)

### drive

**車が曲がり加速する**

- 検索　車両 自動車 自転車 カーブ ドライブ タイヤ 道路
- 作画　道の曲率と接地印を置き、旋回へ入る体の傾きと抜けた後の揺り戻しを描く。
- 撮影　路面上の進行距離から車輪の回転を取り、車体、接地影、背景の送りを分ける。
- 再検査　路面の印と車輪を追い、滑走と見かけの逆回転を切り分けて移動量と模様を直す。
- 技法　[guide](techniques.md#guide) [project](techniques.md#project) [shadow](techniques.md#shadow)

### flight

**空を飛び雲を抜ける**

- 検索　飛行 飛ぶ 雲海 上昇 滑空 空撮
- 作画　水平線に対する上昇、傾き、雲に隠れる順を置き、手前を抜ける形を誇張する。
- 撮影　遠い雲、一時的に覆う雲、抜けた後の光を別層にし、距離で濃度を変える。
- 再検査　速度が消えたら近景の基準点、方向を失えば雲を抜ける時の地平を見直す。
- 技法　[multi](techniques.md#multi) [air](techniques.md#air) [smear](techniques.md#smear)

### glass

**鏡と窓ガラスの映り込み**

- 検索　鏡 反射 ガラス 映り込み 映り込 映りこ 窓に映 写り込 ショーウィンドウ
- 作画　実体と映る側の視点を決め、鏡面越しに見える側の手と視線も描く。
- 撮影　透過像、反射像、ガラスの傷を分け、面の枠で切り、視点移動で見える範囲を更新。
- 再検査　顔の左右と映る距離、傷の滑りを確認。反射用の視点と面の座標を別々に修正。
- 技法　[guide](techniques.md#guide) [surface](techniques.md#surface) [matte](techniques.md#matte)

## 天候・水・火・光

### vfx

**光・水・雲と大気のVFX**

- 検索　VFX 特殊効果 レンダリングエフェクト 光 水面 雲 霧 煙 光芒 ブルーム グレア フレア キラキラ 集光 コースティクス ボリューム 大気散乱 粒子
- 作画　線、目、手、接触点の保護マスクと人物の止めを指定。効果の発生源と前後関係をCGに渡す。
- 撮影　承認画から該当する効果を拾う。照明と影、水面の反射・屈折と集光、雲の密度と散乱、飛沫を同じ時計で計算し、HDR合成で光のにじみを調整する。Metalの試験は astrally direct sandbox init PROJECT --template vfx を使う。
- 再検査　処理前後の遮蔽、白飛び、線を比較する。astrally direct check-vfx TAKE60 TAKE120 で60fpsと120fpsの共通時刻と局所的な明滅を調べ、合成を通して再生する。
- 技法　[rim](techniques.md#rim) [shadow](techniques.md#shadow) [water](techniques.md#water) [air](techniques.md#air) [vapor](techniques.md#vapor) [drift](techniques.md#drift) [matte](techniques.md#matte)

### rain

**降り始めから本降りへ**

- 検索　雨 降雨 夕立 豪雨 雨粒 傘
- 作画　最初の一滴を受ける肩や手を描き、雨脚が増す順を決める。
- 撮影　遠い雨、手前の雨、当たり、濡れた反射を分ける。傘の下では直撃を切る。
- 再検査　傘の裏や屋内の雨漏れ、足より早い跳ねを見つけて遮蔽と発生時刻を修正。
- 技法　[rainfx](techniques.md#rainfx) [water](techniques.md#water) [matte](techniques.md#matte)

### puddle

**水たまりを踏む**

- 検索　水たまり 水溜まり 水跳ね 波紋 濡れた路面 接地イベント 足音
- 作画　靴が触れる形から水の押し出し、飛沫の頂点、波紋が広がる順を描く。
- 撮影　靴底の landing ID を hybrid の water.landings に渡す。同じ世界座標と時刻で反射・波紋・飛沫・足音を合わせ、飛沫を靴の前と後ろへ振り分ける。
- 再検査　輪が足と一緒に移動したら波源を地面に固定。飛沫や足音が早ければ支持開始と steps.onsets を確認する。
- 技法　[step](techniques.md#step) [water](techniques.md#water) [rainfx](techniques.md#rainfx)

### snow

**雪の中を歩く**

- 検索　雪 吹雪 降雪 粉雪 足跡
- 作画　風を受ける姿勢と足を抜く重さを描き、足跡と崩れを接地順で残す。
- 撮影　近景の大きな片と奥の粒を分け、風向き、ボケ、積もる面の明度を揃える。
- 再検査　人物の輪郭を雪が追う時は粒の空間、足跡が飛ぶ時は床の登録を直す。
- 技法　[drift](techniques.md#drift) [step](techniques.md#step) [lens](techniques.md#lens)

### petals

**花吹雪と舞い落ちる葉**

- 検索　花びら 桜 花吹雪 落ち葉 木の葉 紙吹雪
- 作画　目が追う一片に翻る表裏を描き、主役が気づく一瞬を決める。
- 撮影　残りを風の向きと高さ別に流し、前後で大きさを変える。
- 再検査　すべて同時に裏返れば回転の位相、目を隠す時間が長ければ主片の弧を直す。
- 技法　[drift](techniques.md#drift) [arc](techniques.md#arc) [lids](techniques.md#lids)

### ocean

**波打ち際と航跡**

- 検索　海 波打ち際 航跡 引き波 波頭 波 波しぶき 水面
- 作画　うねり、崩れ、白い縁、引き際を描き、足や船が押す水を別に設計。
- 撮影　水面と飛沫を分離し、遠景の波長と手前の泡の寿命をカメラ移動に合わせる。
- 再検査　泡だけが岸に貼り付く時は流れ、船より先に航跡が出れば波源を直す。
- 技法　[water](techniques.md#water) [shape](techniques.md#shape) [multi](techniques.md#multi)

### fallwater

**滝・川・流水**

- 検索　滝 流水 川 渓流 水流
- 作画　流れが岩で分かれ、落差で細くなり、下で砕ける形をつなぐ。
- 撮影　落ち口の水膜、下流の泡、奥に立つ飛沫を分け、岩の縁で隠す。
- 再検査　上へ昇るように見えたら流れの特徴点と霧の動きを別々に修正。
- 技法　[shape](techniques.md#shape) [water](techniques.md#water) [vapor](techniques.md#vapor)

### dive

**水中へ潜る**

- 検索　水中 水泳 潜る 海中 泡 ダイビング
- 作画　水面を越える位置を体の部位ごとに記し、髪と布に抵抗、気泡に上昇を描く。
- 撮影　水上と水中を面で切り、遠くの減衰と水越しの歪みを別に重ねる。
- 再検査　水面で体が千切れればマスク、背景まで一様に揺れれば変位領域を戻す。
- 技法　[delay](techniques.md#delay) [drift](techniques.md#drift) [heat](techniques.md#heat) [air](techniques.md#air)

### fog

**霧の中から現れる**

- 検索　霧 霞 雲 もや 砂嵐 逆巻く
- 作画　初めに読ませる輪郭と最後に出す表情を決め、奥行きごとに隠す形を描く。
- 撮影　奥の層、人物を横切る層、手前の薄い膜を分けて流速と透けを調整。
- 再検査　人物だけ急に濃くなる時は中間の層を追加。灰一色なら奥から濃度を組み直す。
- 技法　[air](techniques.md#air) [vapor](techniques.md#vapor) [hybrid](techniques.md#hybrid)

### flame

**炎と揺れる明かり**

- 検索　炎 焚き火 火炎 火の粉 ろうそく
- 作画　根元、膨らみ、くびれ、ちぎれて昇る先端をずらし、輪郭に休みを作る。
- 撮影　芯と外炎、火の粉、受け面を分離。燃える面の大きさに合わせ周囲の明るさを変える。
- 再検査　光を抜いて炎に見えるか。機械的な点滅は形の変化と照り返しを対応させる。
- 技法　[shape](techniques.md#shape) [rim](techniques.md#rim) [drift](techniques.md#drift)

### smoke

**ゆっくり巻く煙と砂塵**

- 検索　煙 煙幕 砂塵 土煙 ほこり 粉塵 蒸気
- 作画　発生源の圧と風を決め、輪郭の大きな巻きに小さなひだを追従させる。
- 撮影　主形、内部陰影、ちぎれる粒を分離。接地する土煙と上る煙で流向を変える。
- 再検査　泡の列に見えたら同形の反復を崩し、発生と薄れる端を描き直す。
- 技法　[vapor](techniques.md#vapor) [hybrid](techniques.md#hybrid) [drift](techniques.md#drift)

### blast

**破裂と膨張のエフェクト**

- 検索　爆発 破裂 破片 破砕 砂ぼこり
- 作画　明るい一瞬から大きく開く形、遅れる煙、散って落ちる小片まで時間差を描く。
- 撮影　手描きの負形を保護して細片と霧を足す。手前を横切る層だけに軌跡を残す。
- 再検査　小片が主形を埋めたら密度を下げ、衝撃が弱ければ原画の間隔を見直す。
- 技法　[hybrid](techniques.md#hybrid) [burst](techniques.md#burst) [vapor](techniques.md#vapor)

### lightning

**雷と一瞬の陰影**

- 検索　雷 稲妻 電撃 閃光 稲光
- 作画　空を走る主線と細い枝を分け、照らされた人物の影の反転を別紙にする。
- 撮影　発光の芯、雲の光、地面の照り返しを分け、音との距離感を決める。
- 再検査　強い明滅の反復を避け、静止と低輝度版で輪郭と露出の戻りを検査。
- 技法　[flash](techniques.md#flash) [beat](techniques.md#beat) [shadow](techniques.md#shadow)

### fireworks

**夜空に広がる花火**

- 検索　花火 夏祭り 打ち上げ 光跡
- 作画　見上げる顔、開く花、消える先端のどこを主役にするか決め、目線と反応を描く。
- 撮影　発生、拡散、尾、煙を分け、カメラ移動に応じ奥の粒を隠す。顔の反射を別出力。
- 再検査　平面に見えたら奥行き、空が白くなれば尾の重なりと露出を修正。
- 技法　[burst](techniques.md#burst) [rim](techniques.md#rim) [vapor](techniques.md#vapor)

### mirage

**真夏の陽炎**

- 検索　陽炎 かげろう 熱気 蜃気楼 夏の日差し
- 作画　揺らす遠景の境界と、揺らさない顔や標識の輪郭を決める。
- 撮影　熱源の上から奥の像だけを変位させ、地面の照り返しと分ける。
- 再検査　画面全体が泳げばマット位置、直線が裂ければ変位量と外側の余白を直す。
- 技法　[heat](techniques.md#heat) [matte](techniques.md#matte) [rim](techniques.md#rim)

### magic

**変身と光の粒**

- 検索　変身 魔法 オーラ 発光 粒子 キラキラ
- 作画　変化前後のシルエットをそろえ、どの形が何に変わるか中間原画でつなぐ。
- 撮影　形に沿う発光と離れる粒を別にし、目と手にマスクを置いて読みやすくする。
- 再検査　光を消しても変化がつながるか。空白は中間原画、飽和は光の合計を直す。
- 技法　[pose](techniques.md#pose) [tap](techniques.md#tap) [burst](techniques.md#burst) [expose](techniques.md#expose)

## 時間帯と心理表現

### sunset

**夕暮れの逆光**

- 検索　夕方 夕景 夕焼け 夕暮れ 逆光 斜光 リムライト
- 作画　太陽と人物の位置から光が当たる頬、髪の端、長い落ち影の向きを決める。
- 撮影　夕景の色指定を先に置き、光側の縁と受け面を分け、建物の遮光を切る。
- 再検査　顔が黒く沈めば肌の指定、全周が光れば縁マスク、影の逆転は光向きを修正。
- 技法　[palette](techniques.md#palette) [rim](techniques.md#rim) [shadow](techniques.md#shadow)

### night

**夜景とネオンの中の人物**

- 検索　夜 夜景 夜道 月明かり ネオン 夜間 暗所
- 作画　暗部に残す目鼻と道の境界を選び、通過する光の順に顔の面を描き分ける。
- 撮影　夜用の色指定に看板の映り込みと点光源を加え、暗さの残る範囲を取る。
- 再検査　縮小と暗い背景で主役が読めるか。持ち上げ過ぎは環境色、潰れは局所色を戻す。
- 技法　[palette](techniques.md#palette) [air](techniques.md#air) [rim](techniques.md#rim)

### window

**室内に差す木漏れ日**

- 検索　木漏れ日 室内光 窓光 日差し 光芒 入射光
- 作画　窓や葉の形から床と服に落ちる光を描き、人物が横切る位置を印す。
- 撮影　遮る枝、斜めの光、受け面のマスク影を分け、動く面の折れに合わせる。
- 再検査　影が顔に貼り付く時は窓側と顔側の座標を分け、光の漏れを切る。
- 技法　[shadow](techniques.md#shadow) [rim](techniques.md#rim) [guide](techniques.md#guide)

### dawn

**夜明けと時間経過**

- 検索　夜明け 朝焼け 日没 時間経過 タイムラプス
- 作画　空の変化に対して影の長さ、窓の点灯、人物の目覚めの順を決める。
- 撮影　夜・中間・朝の色指定を用意し、露出と面ごとの色移りを分ける。
- 再検査　中間だけ濁る時は空と肌を別に指定。影が飛べば光源の経路を直す。
- 技法　[palette](techniques.md#palette) [expose](techniques.md#expose) [sheet](techniques.md#sheet)

### memory

**回想と夢の境目**

- 検索　回想 夢 心象 幻想 記憶 オーバーラップ
- 作画　現実と記憶で対応する手や目印を決め、同じ位置で二つの構図をつなぐ。
- 撮影　重ねる区間と筆致が変わる区間を分離し、戻る時の基準色を保存。
- 再検査　色を外しても時間の切替が読めるか。二重像が残れば境界と切替位置を修正。
- 技法　[wipe](techniques.md#wipe) [design](techniques.md#design) [air](techniques.md#air)

### tableau

**絵画的な決め画**

- 検索　ハーモニー 止め絵 止め画 決め画 一枚絵 余韻
- 作画　動きが極まる瞬間を選び、人物の内側まで背景と筆致を合わせた画を設計。
- 撮影　線画と美術を重ね、前後の演技はコマごとに描く。純粋な静止は演出指定がある区間に限る。
- 再検査　切替時の顔と線のずれを修正。静止表示の長さと演技の枚数を分ける。
- 技法　[harmony](techniques.md#harmony) [brush](techniques.md#brush) [pose](techniques.md#pose)

### retro

**セル撮影の質感を現代の素材で作る**

- 検索　セル画 アナログ フィルム 多重露光 透過光 レトロ
- 作画　筆のむら、線の濃淡、光のにじみを見本から別々に選び、動くものと固定するものを決める。
- 撮影　色面と光を別露出にし、手描きフィルターを切り替えて比較。意図のない揺れや汚れを足さない。
- 再検査　静止色のちらつきと線の痩せを検査。原因の層だけを基準版へ戻す。
- 技法　[expose](techniques.md#expose) [brush](techniques.md#brush) [matte](techniques.md#matte)

### opening

**OP・EDの曲に合わせた場面転換**

- 検索　OP ED オープニング エンディング MV 場面転換 ワイプ アイリス
- 作画　歌の句と画の切れ目を並べ、拍に乗せる動作と次の画へ持ち越す動作を決める。
- 撮影　前景で次カットを開く境界を作り、文字を置く場所と余白を通しで確保する。
- 再検査　拍のずれ、見切れ、向きの飛びを音ありと無音で確かめ、編集点か原画を直す。
- 技法　[beat](techniques.md#beat) [wipe](techniques.md#wipe) [cut](techniques.md#cut)

### lens-mv

**レンズに触れる芝居で拍を刻む短編MV**

- 検索　MV ミュージックビデオ カット割り レンズに触 靴底 手前を覆 遮蔽つなぎ 音ハメ フラッシュカット 疑似R2V 擬似R2V R2V 統合リファレンス Grok I2V BGM差し替え BGMを差し替 音声差し替え 音声を差し替
- 作画　同じ衣装の承認画を見ながら、目が合う瞬間、指がレンズに届く瞬間、手が退いた後の表情を描き分ける。寄りでも目の形と飾りの左右を守る。
- 撮影　3Dで指先とレンズ前面の距離を追い、接触を演出するならその後にカメラを傾ける。手前を覆う動き、細部の挿入、顔に戻って表情を見せる尺を決める。色替えと構図の切替を分ける。
- 再検査　無音で手がカメラを動かしたと読めるか。反応が先走ればCGの開始コマを直す。音付きで拍と表情の戻りを確認し、顔を見失えば挿入を一つ抜く。
- 技法　[reference-sheet](techniques.md#reference-sheet) [foreground-pass](techniques.md#foreground-pass) [beat](techniques.md#beat) [beat-insert](techniques.md#beat-insert) [audio-swap](techniques.md#audio-swap)

### perspective

**手前に飛び出す誇張ポーズ**

- 検索　金田パース 誇張 パース 外連味 スピード線 オバケ 残像
- 作画　迫る手と奥に残す顔の比率を極で決め、出入りの通過形から通常の形へ戻す。
- 撮影　共通レイアウトと異なる区域だけ補正。線や筆跡は顔の負形を避ける。
- 再検査　手前の形が別物に見えれば通常比率との中間を描き、接点の誤差を再確認。
- 技法　[smear](techniques.md#smear) [guide](techniques.md#guide) [brush](techniques.md#brush)

## CG合成の修正

### toon

**顔を回すとセル影が割れる**

- 検索　セルルック トゥーン 法線 頬の影 影が割 影がちらつく 鼻影
- 作画　承認画で頬から顎の影の境界を選び、回転中に現れてよい面を決める。
- 撮影　陰影だけ出し、形状と法線を別々に表示。必要な区画に限定して参照面の法線を使う。
- 再検査　光を左右と背面に振り、稜線と影を再確認。輪郭の差を法線で隠さない。
- 技法　[normal](techniques.md#normal) [turn](techniques.md#turn) [passes](techniques.md#passes)

### join

**作画とCGの切り替えが目立つ**

- 検索　CG合成 3DCG なじませ 馴染ませ CGが浮く 線幅 色トレス 作画合わせ
- 作画　切替前後の同じ部位を同じ大きさで並べ、線と色の見本、重心と極を採る。
- 撮影　線、色、陰、光を共通の構成にし、差のある層だけ合わせる。遠景で細部を整理する。
- 再検査　静止時は線と陰、動く時は間隔とカメラを切り分け、切替前後の全尺を再生。
- 技法　[passes](techniques.md#passes) [match](techniques.md#match) [brush](techniques.md#brush) [sheet](techniques.md#sheet)

### edge

**髪や輪郭に白縁が出る**

- 検索　白縁 黒縁 アルファ フリンジ 抜け ハロ 透過不良
- 作画　線だけ、塗りだけ、両方の絵を用意し、毛先や指の穴の正しい形を示す。
- 撮影　黒白の下地と実背景に一層ずつ重ね、ぼかしや色補正の前後を比較。
- 再検査　全素材で同じなら入力設定、特定の輪郭だけなら元のマスクを直して最寄りでも見る。
- 技法　[matte](techniques.md#matte) [clean](techniques.md#clean) [passes](techniques.md#passes)

### boil

**清書した輪郭がちらつく**

- 検索　線ブレ 線が沸く 線が泳ぐ 動画検査 中割り 線のちらつき 線がちらつ 輪郭がちらつ タップ割り
- 作画　ラフ・修正・清書を同じ見当で重ね、固定点から線端までの幅をめくって追う。
- 撮影　固定カメラの線画、彩色、縮小、書き出しの順に再生し、初めて揺れる工程を探す。
- 再検査　形なら中割り、画素なら縮小処理を修正。残す筆の揺らぎまで均一化しない。
- 技法　[tap](techniques.md#tap) [clean](techniques.md#clean) [register](techniques.md#register) [brush](techniques.md#brush) [match](techniques.md#match)

### slip

**小物や模様が空間を滑る**

- 検索　模様が滑る テクスチャ 位置ずれ 位置ズレ 登録 見当 接触ずれ
- 作画　手、道具、絵柄に別の基準点を取り、止めたい二点と動いてよい一点を指定する。
- 撮影　カメラ、物の移動、模様座標を順に戻し、相対位置を記録する。
- 再検査　全点が動けばカメラや時刻、模様のみなら貼り方、指のみなら把持原画へ戻る。
- 技法　[guide](techniques.md#guide) [hands](techniques.md#hands) [surface](techniques.md#surface)

### double

**落ち影と撮影影が二重になる**

- 検索　二重影 パラ掛け パラがけ パラ影 影が浮く 影のずれ 接地影 影合わせ
- 作画　主光の向きと、床に触れている部分、演出で暗くする範囲を原図で区別。
- 撮影　立体の影と手描き影を単独で出し、同じ暗さを担当する部分を一方から外す。
- 再検査　照明変化で濃さが跳ねれば両パスの重複、床の浮きなら接触点を調べる。
- 技法　[shadow](techniques.md#shadow) [passes](techniques.md#passes) [guide](techniques.md#guide)

### timing

**CGの動きだけ滑らか過ぎる**

- 検索　タイミング タメ ツメ 滑らかすぎ カクつき コマ打ち 中割
- 作画　作画の動き出し、最大の移動、極、余韻を画面上で採り、CG側も同じ時刻で間隔を設計。
- 撮影　毎コマのカメラと物の位置を別々に出す。コマの間引きで合わせず、軌道の緩急を更新。
- 再検査　カメラを外してもずれる時は物の間隔、戻すと跳ぶ時は時刻と追従を修正。
- 技法　[sheet](techniques.md#sheet) [guide](techniques.md#guide) [capture](techniques.md#capture)

### grade

**合成すると色が濁る**

- 検索　色ずれ 色味 色指定 色彩設計 色が濁 白飛び 黒潰れ カラコレ
- 作画　指定色の肌、白、背景の最暗部を基準に置き、時間帯で残したい差を示す。
- 撮影　素の合成、光、拡散、出力変換を順に確認。入力の色空間と重複した変換を記録。
- 再検査　同じ表示条件で書き出しを照合。最初に色が変わった工程だけ戻して比較する。
- 技法　[palette](techniques.md#palette) [passes](techniques.md#passes) [air](techniques.md#air) [expose](techniques.md#expose)

## 遮蔽と表情の修正

### occlude

**瞳や表情が隠れて読めない**

- 検索　目が見えな 目が隠れ 瞳が隠れ 瞳がつぶれ 目が消え 目が潰れ 目が読めな 顔が隠れ 表情が見えな
- 作画　視線が届くコマを決め、開眼の仮顔と実際のまばたきを並べる。前髪や眼鏡なしでも瞳を追えるか見る。
- 撮影　前髪、窓の反射、縁光などを一層ずつ戻す。視線を隠した最初の層の位置かタイミングだけを変える。
- 再検査　人物だけで読めなければ目と首の原画、合成で消えれば該当マスクの見当を直す。
- 技法　[lids](techniques.md#lids) [turn](techniques.md#turn) [matte](techniques.md#matte) [passes](techniques.md#passes)

### closeup

**アップでCGの表情が硬い**

- 検索　顔アップ 顔のアップ 顔の寄り 表情が硬 レタッチ CG顔 作監修正
- 作画　口角、下まぶた、眉のどこが表情を決めるか選び、承認画と同じ向きで左右の形を確認。
- 撮影　輪郭、陰影、反射を単独にし、モデルの修正と許可された仕上げの範囲を分ける。
- 再検査　固定顔と本番の動きで比較。全角度に出る差は共有モデル、特定の表情だけなら動きから修正。
- 技法　[retouch](techniques.md#retouch) [normal](techniques.md#normal) [match](techniques.md#match)

## 役柄ごとの動き

### stroll

**歩きながら話す二人の胸上**

- 検索　ローリング スライド 歩きながら バストアップ 並んで歩 上半身
- 作画　画面外の左右の足順を置き、二人の歩幅差と、相手の言葉にうなずく動きを重ねる。
- 撮影　頭の上下と背景の横移動を別々に確認。基準線に沿って髪と襟の遅れを描く。
- 再検査　口を隠しても誰が話を聞いているか確認。全員が同調したら肩と視線の位相を変える。
- 技法　[bob](techniques.md#bob) [mouth](techniques.md#mouth) [delay](techniques.md#delay)

### link

**手をつないで歩く**

- 検索　手をつな 手を繋 手つなぎ 手繋ぎ 恋人 横並び
- 作画　二人の歩幅を先に決め、指が触れてから手を握り、片方に引かれて肩が前へ出る動きを描く。
- 撮影　掌の共通接点と二人の足取りを別々に記録。指の前後が切り替わる形を描き足す。
- 再検査　肩が伸び切る時は二人の距離、指が浮く時は掌の相対角度を修正。
- 技法　[hands](techniques.md#hands) [step](techniques.md#step) [force](techniques.md#force)

### pet

**四足の動物が駆け寄る**

- 検索　猫 犬 馬 四足 動物 子猫 ペット 尻尾
- 作画　実際の歩様で四脚の順を採り、気づく耳、向き直る頭、加速する胴、尾の収束を設計。
- 撮影　胴体の奥に入る脚を分離し、各足裏に個別の影を置く。
- 再検査　側面と本番で接地表を照らす。足数が曖昧なら奥脚の抜けと肩の高さを調整。
- 技法　[paws](techniques.md#paws) [delay](techniques.md#delay) [shadow](techniques.md#shadow)

### mecha

**巨大なロボットが立ち上がる**

- 検索　ロボット メカ 巨大 重厚 機械 重量感
- 作画　足元と比較物を置き、重心移動、上体の起き上がり、止まった後の余振りを描く。
- 撮影　仰角の強い構図と設定の画角を並べ、手前の誇張と関節の重なりを別に確認。
- 再検査　軽く見えたら始動のタメと停止後の揺れ、形が消えたらカメラと負形を直す。
- 技法　[pose](techniques.md#pose) [force](techniques.md#force) [guide](techniques.md#guide) [smear](techniques.md#smear)

### slow

**テンポを落とし、動きを滑らかにつなぐ**

- 検索　テンポ 早すぎ 速すぎ 速過ぎ ゆっくり 1/4速 1/4の速度 4分の1 0.25倍 0.25速 スロー スローモーション 時間伸縮 長回し 緩急
- 作画　演出で1/4速を選んだ区間だけ、同じfpsで原画の時間間隔を約4倍にする。部分的なスローなら元の速さに戻す位置も記す。軌道に沿って毎コマ中割りし、動き出しと収まりは間隔を詰める。
- 撮影　髪、粒子、背景、カメラも変更後の時刻に合わせる。尺や音、原動画の時刻が固定なら、同期を守り動作を絞る。
- 再検査　人物だけを通常再生し、途中の停止や急な飛びがあれば中間原画と間隔を直す。合成後も前後のカットと続けて見る。
- 技法　[sheet](techniques.md#sheet) [arc](techniques.md#arc) [spacing](techniques.md#spacing) [delay](techniques.md#delay)

### stars

**星空から宇宙へ引く**

- 検索　星空 宇宙 星雲 天の川 夜空 星屑
- 作画　引きの最後に読ませる星の並びを描き、人物と重なる星を選別する。
- 撮影　ほぼ動かない星空と手前を漂う光点を別にし、手前だけに距離による視差と寿命を与える。
- 再検査　遠い星まで同じ速さで流れたら座標を直す。縮小で明滅すれば点の大きさと出力処理を確認。
- 技法　[multi](techniques.md#multi) [drift](techniques.md#drift) [lens](techniques.md#lens)

## 芝居と撮影の引き継ぎ

### cadence

**同じカットで人物ごとにコマ打ちを変える**

- 検索　混合打ち 打ち替え コマ抜き 交互打ち コマ打ち フルコマ 1コマ 2コマ 3コマ 二コマ 三コマ
- 作画　各人の動き出しと接触を別々に置き、相手と接するコマを揃える。原画と承認済みの理想形の間を表示コマ数の列にする。
- 撮影　補間試写では人物ごとに astrally direct inbetween KEYS NEW_TAKE --character ID --edit cut.json --timing timing.json を使う。例として40→46の間に別の原画や理想形がなく等倍なら `{"40":[2,1,3]}` で40・42・43に絵を替える。カメラと背景は毎コマ更新する。
- 再検査　report.json の key・rife・hold と表示元を全コマ照合し、人物単体と合成で接点を確認。止めの間に足が流れたら表示配分と床の投影を分けて直す。
- 技法　[mixed-exposure](techniques.md#mixed-exposure) [transfer-sheet](techniques.md#transfer-sheet) [spacing](techniques.md#spacing)

### handoff

**原画の表情が動画や仕上げで変わる**

- 検索　動検 動画検査 作監修 作画監督修正 原画トレス 原トレ 線撮 紙パラ シートチェック 転記 動画番号 空セル 欠番
- 作画　修正紙で守る輪郭と動線を決め、元原画と清書を交互に見る。人物別に目や口の別セルも含めて全枚をめくる。
- 撮影　色や効果を足す前に、線撮と動画番号を同じシートで照合する。線の乱れとセルの取り違えを別に記録する。
- 再検査　番号が合わなければ転記元へ、番号が合って形が違えば最初に崩れる工程へ戻す。修正版で前後の芝居も実速確認する。
- 技法　[transfer-sheet](techniques.md#transfer-sheet) [line-check](techniques.md#line-check) [clean](techniques.md#clean)

### sequence-light

**切り返しやモンタージュで光の意図が消える**

- 検索　カラースクリプト 色台本 色彩台本 キーショット チャイルドショット モンタージュ 照明合わせ 影のつながり 光の連続性
- 作画　前後の色台本を並べ、心境が変わる位置と、同じ光の下で保つ肌色・目の読みやすさを示す。
- 撮影　基準カットの影を3DCGで合わせ、関連カットに展開する。光源色を入れる前後を比較し、色指定と撮影の補正を分ける。
- 再検査　切り返しで影が跳ねるなら光と遮蔽物を確認。光が一様になり転換が消えたら色台本と照合して該当カットの補正を戻す。
- 技法　[color-script](techniques.md#color-script) [key-lighting](techniques.md#key-lighting) [palette](techniques.md#palette)

### motion

**60fpsで接点を保ち、髪と袖を遅らせる**

- 検索　60fps 120fps 高フレームレート ネイティブ60fps 骨格 IK 足滑り 関節 メッシュ変形 追従運動
- 作画　承認画を人物別に分け、支点、接触中の座標、曲げる向きと髪や布の遅れを motion.json に記す。顔や交差する指は必要なコマで描き替える。
- 撮影　astrally direct motion motion.json takes/lead60 で納品fpsの姿勢を計算。人物単体で確認してから同じ時刻のCGと合成する。
- 再検査　review_frames の前後で線と接点を確認する。全コマで手足の滑り、前後順、保持、余振りの収まりを原画と照合する。
- 技法　[spacing](techniques.md#spacing) [step](techniques.md#step) [delay](techniques.md#delay) [hands](techniques.md#hands)

### hair

**振り向くと毛束の形が崩れる**

- 検索　毛束 毛髪 髪の揺れ 毛先 毛根 形状崩れ hair XPBD
- 作画　頭頂の重なり、横髪のカーブ、毛先とハイライトを原画で確認。主束と遊び毛を分け、毛根と追従先を固定する。
- 撮影　direct motion の --guides-only で全区間の形を調べ、通常の試写で線と影を同じガイドに沿わせる。顔の芝居と背景は別に確認する。
- 再検査　direct hair-quality で変更前後の同じ範囲を比較。原画、中割り、合成、圧縮後を順にたどり、最初に形が変わる工程を直す。
- 技法　[hair-dynamics](techniques.md#hair-dynamics) [delay](techniques.md#delay) [spacing](techniques.md#spacing)
