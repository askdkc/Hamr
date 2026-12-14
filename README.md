# Astrally CG Production

Use Astrally with Astra to plan shots, build editable 3D scenes and check renders against approved artwork.

## Install on Apple silicon

Start with [Homebrew](https://brew.sh/) and Xcode with the Metal Toolchain. In a new folder, run

```sh
curl -fsSLO https://raw.githubusercontent.com/askdkc/astrally/master/setup.sh
sh setup.sh
```

Already cloned the repo? Run `./setup.sh` from its root instead. Setup installs the tools, builds Sculta, OpenCV and RIFE, and checks the installation.

## Use with Astra

Run `astrally` in any project folder. Codex starts with Astrally MCP enabled for that folder and session. Select Astra and try

> Read `astrally://agent/context`. Plan a moonlit harbor scene. Show me the artwork for approval before modeling.

[Installation options](docs/Installation.md) · [Astra tools](.agents/skills/astra-workflows/references/mcp.md) · [3D workflow](docs/3D-CREATION-WORKFLOW.md)
