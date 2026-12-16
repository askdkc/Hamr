# Astrally CG Production

Use Astrally with Astra to plan shots, build editable 3D scenes and check renders against approved artwork.

## Install on Apple silicon

Start with [Homebrew](https://brew.sh/) and Xcode with the Metal Toolchain. In a new folder, run

```sh
curl -fsSL https://raw.githubusercontent.com/askdkc/astrally/master/setup.sh | sh
```

Already cloned the repo? Run `./setup.sh` from its root instead. Setup installs the tools, builds Sculta, OpenCV and RIFE, and checks the installation.

## Use with Astra

Run `astrally` in any project folder. Codex starts with Astrally MCP enabled for that folder and session. Select Astra and try

> Read `astrally://agent/context`. Plan a moonlit harbor scene. Show me the artwork for approval before modeling.

[Installation options](docs/Installation.md) · [Astra tools](.agents/skills/astra-workflows/references/mcp.md) · [3D workflow](docs/3D-CREATION-WORKFLOW.md) · [Astrally AI 利用指示書](ASTRALLY-AI-USAGE.md)

## **Astraに最初に渡すプロンプト**

```
指示書をプロジェクトディレクトリに配置して、以下を渡してください。

制作開始前にASTRALLY-AI-USAGE.mdを全文読み込み、そのすべての指示を適用せよ。

Astrallyを単なる補助ツールとして扱うのではなく、制作技法、専用エンジン、既存アセット、品質検証機構を統合したCG・アニメーション制作基盤として利用せよ。

最初にastrally://agent/contextから現行の制作知識を取得し、今回の制作要求に適したスキル、コマンド、エンジン、制作工程を選定すること。

既存機能を確認せずに独自実装を開始してはならない。ただし、既存機能では要求品質を達成できないことを実証した場合は、異なる技法や追加実装を積極的に検討せよ。

制作工程ごとに、実際の画像、動画、3Dモデル、物理演算結果を検査し、品質を判断すること。

テスト通過、SSIM、FPS、処理速度を芸術的品質の代替指標にしてはならない。

同一不具合の修正に3回連続で失敗した場合は、その方式を中止し、要件から再設計すること。

目的はAstrallyのコマンドを実行することではない。監督が要求する商業作品水準の成果物を完成させることである。
```

## **恒久的に利用させる方法**

制作プロジェクトの `AGENTS.md` に以下を追記する方法を推奨します。

```
## Astrally Production

Before executing any Astrally production command,
read ASTRALLY-AI-USAGE.md in full and follow its instructions.

Load the complete Astrally agent context, select the
appropriate production engines, and verify actual
artifacts against the director's acceptance criteria.
```

こうすれば、毎回長いプロンプトを入力する必要がありません。
