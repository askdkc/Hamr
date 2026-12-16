"""Exercise scene selection, linked techniques and source expansion through Astrally."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from astrally.docs.japanimation import lookup, plan, read_cards, search
from astrally.docs.production import production_root

FOLDER = production_root() / ".agents/skills/japanimation-workflow/references"


def cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "astrally.cli", "--json", "docs", "japanimation", *args],
        capture_output=True,
        text=True,
        timeout=20,
    )


def test_every_template_and_account_is_reachable() -> None:
    scenes = read_cards(FOLDER, "scenes")
    methods = read_cards(FOLDER, "techniques")
    accounts = read_cards(FOLDER, "sources")
    assert scenes.keys().isdisjoint(methods)
    full = plan(FOLDER, list(scenes))
    assert full == {"scenes": scenes, "techniques": methods, "sources": accounts}
    assert len({source["url"] for source in accounts.values()}) == len(accounts)
    for entries, field in ((scenes, "技法"), (methods, "出典")):
        for entry in entries.values():
            ids = entry[field].split()
            assert ids and len(set(ids)) == len(ids)


def test_combined_cut_preserves_priority_and_deduplicates_evidence() -> None:
    response = cli("--plan", "glance", "run", "rain", "night", "glance", "delay")
    assert response.returncode == 0, response.stderr
    result = json.loads(response.stdout)
    assert list(result["scenes"]) == ["glance", "run", "rain", "night"]
    assert "1/4速" in result["template"] and result["scenes"]["glance"]["再検査"]
    assert {"turn", "step", "rainfx", "palette"} <= result["techniques"].keys()
    assert result["techniques"]["delay"]["手順"]
    expected = {k for t in result["techniques"].values() for k in t["出典"].split()}
    assert result["sources"].keys() == expected
    assert any("cgworld.jp" in item["url"] for item in result["sources"].values())


def test_character_plan_hands_off_ideals_and_cg_separately() -> None:
    result = cli("--plan", "rife", "wide")
    assert result.returncode == 0, result.stderr
    sheet = json.loads(result.stdout)
    assert "キャラクターのみ" in sheet["template"]
    assert "理想形" in sheet["template"] and "3DCG" in sheet["template"]
    assert "character.json" in sheet["scenes"]["rife"]["作画"]
    assert "--character ID" in sheet["scenes"]["rife"]["撮影"]
    assert "3DCG" in sheet["scenes"]["wide"]["作画"]


def test_character_modeling_starts_with_the_complete_sheet_and_follows_the_video():
    from astrally.production.board import TURNAROUND, TurnaroundSheets

    result = cli("--plan", "character-modeling")
    assert result.returncode == 0, result.stderr
    sheet = json.loads(result.stdout)
    form = sheet["template"]
    assert "設定指示書" in form and "カット作業票" not in form
    assert re.findall(r"!\[.*?\]\(views/(\w+)\.png\)", form) == list(TURNAROUND)
    assert re.findall(r"!\[.*?\]\(studies/(\w+)\.png\)", form) == [
        key for key in TurnaroundSheets.model_fields if key not in TURNAROUND
    ]
    assert list(sheet["techniques"]) == [
        "model-sheet",
        "head-sections",
        "eye-profile",
        "hair-sections",
        "costume-light",
        "character-rig",
        "turn-test",
    ]
    assert sheet["sources"]["s70"]["url"] == "https://x.com/manaimovie/status/2132791365281120381"
    source = cli("--source", "manaimovie")
    assert source.returncode == 0, source.stderr
    assert json.loads(source.stdout)["techniques"] == sheet["techniques"]
    for cue in ("設定指示書", "全身８方向", "3D modeling", "アニメキャラクター生成", "VTuber"):
        assert "character-modeling" in search(FOLDER, cue)["scenes"]


def test_character_generation_hands_off_the_full_prompt_once():
    prompt = (FOLDER / "character-prompt.md").read_text(encoding="utf-8")
    assert re.findall(r"^■ Phase (\d+)", prompt, re.M) == [str(i) for i in range(1, 15)]
    assert all(word in prompt for word in ("3d_data", "C++", "GLB", "作業時間と自律的な作業継続"))
    assert json.loads(cli("--plan", "character-modeling").stdout)["character_prompt"] == prompt
    output = subprocess.check_output(
        [
            sys.executable,
            "-m",
            "astrally.cli",
            "docs",
            "japanimation",
            "--plan",
            "character-modeling",
            "world-first",
            "character-modeling",
        ],
        text=True,
        timeout=20,
    )
    assert output.count(prompt) == 1
    assert output.index("カット作業票") < output.index(prompt)


def test_only_character_generation_includes_production_instructions():
    for options in (
        {},
        {"query": "VTuber"},
        {"source": "s70"},
        {"ids": ["model-sheet"]},
        {"ids": ["face-library", "world-first"]},
    ):
        _, documents = lookup(FOLDER, **options)
        assert "character_prompt" not in documents


def test_character_sheet_precedes_cut_form_in_a_combined_plan():
    result = cli("--plan", "world-first", "character-modeling", "model-sheet")
    assert result.returncode == 0, result.stderr
    form = json.loads(result.stdout)["template"]
    assert form.count("キャラクター設定指示書") == 1
    assert form.index("キャラクター設定指示書") < form.index("カット作業票")


def test_new_cut_separates_direction_evidence_and_pending_acceptance() -> None:
    response = cli("--plan", "world-first")
    assert response.returncode == 0, response.stderr
    template = json.loads(response.stdout)["template"]
    fields = dict(
        line[2:].split("　", 1)
        for line in template.splitlines()
        if line.startswith("- ") and "　" in line
    )
    assert "監督のGO" in fields["制作開始の判断"]
    assert "fps" in fields["納品条件"]
    assert all(term in fields["3D人物の造形"] for term in ("Python", "mm", "カーブ", "0枚"))
    assert all(term in fields["Cycles動作確認"] for term in ("瞬き", "笑顔", "振り向き"))
    assert all(
        term in fields["Astraの初回確認"] for term in ("初版動画", "全指摘", "再出力版", "全編再生")
    )
    assert "再現手順" in fields["技術比較"]
    assert "ピークメモリ" in fields["実測と採否"]
    assert {"技術検証", "独立レビュー", "Astraの判断と残る課題", "共通化"} <= fields.keys()
    assert fields["監督の最終承認"].startswith("未承認")
    assert "記入例" not in template


def test_technique_without_scene_is_selective() -> None:
    result = plan(FOLDER, ["hands"])
    assert result["scenes"] == {}
    assert list(result["techniques"]) == ["hands"]
    assert all(source["記録"] for source in result["sources"].values())
    assert result["sources"].keys() == set(result["techniques"]["hands"]["出典"].split())


def test_find_multiple_cues_in_one_cut() -> None:
    response = cli("--search", "雨の夜に走って振り向く")
    assert response.returncode == 0, response.stderr
    assert {"glance", "run", "rain", "night"} <= json.loads(response.stdout)["scenes"].keys()
    assert "pan" in search(FOLDER, "ＰＡＮ")["scenes"]
    assert not any(search(FOLDER, "unrelated").values())
    assert "opening" not in search(FOLDER, "speed")["scenes"]


def test_bad_selection_fails_without_partial_sheet() -> None:
    response = cli("--plan", "rain", "../unknown")
    assert response.returncode == 2 and response.stdout == ""
    assert "../unknown" in json.loads(response.stderr)["error"]
    with pytest.raises(ValueError):
        search(FOLDER, "　")


def test_broken_links_fail_before_output(tmp_path: Path) -> None:
    for kind in ("scenes", "techniques", "sources"):
        path = FOLDER / f"{kind}.md"
        data = path.read_text(encoding="utf-8")
        if kind == "techniques":
            data = data.replace("[s01](sources.md#s01)", "[absent](sources.md#absent)")
        (tmp_path / path.name).write_text(data, encoding="utf-8")
    with pytest.raises(ValueError, match="absent"):
        plan(tmp_path, ["design"])


@pytest.mark.parametrize(
    ("query", "scene", "technique"),
    [
        ("窓に映った顔と瞬き", "glass", "lids"),
        ("目が隠れる", "occlude", None),
        ("駆けて振り返る", "glance", "turn"),
        ("タップ割り", "boil", "tap"),
        ("テンポが早すぎる", "slow", "sheet"),
        ("１／４の速度でスムーズに間を埋める", "slow", "spacing"),
        ("各コマの変化がスムーズに見えない", "continuity", "spacing"),
        ("連番にモーションブラーを適用", "smooth", "shutter"),
        ("RIFE-Metalで原画の中割りと高FPS化", "rife", "spacing"),
        ("キャラクターの理想形を渡す", "rife", None),
        ("輪郭がちらついて微振動がある", "boil", "register"),
        ("金田パース", "perspective", "smear"),
        ("猫の四足歩行", "pet", "paws"),
    ],
)
def test_language_variants(query: str, scene: str, technique: str | None) -> None:
    result = search(FOLDER, query)
    assert scene in result["scenes"]
    if technique:
        assert technique in result["techniques"]


@pytest.mark.parametrize(
    ("query", "scene", "method", "source"),
    [
        ("作監修を原画トレスに反映する", "handoff", "line-check", "s03"),
        ("動検で線撮を確認", "handoff", "line-check", "s04"),
        ("紙パラで顔の形を追う", "handoff", "line-check", "s55"),
        ("空セルの転記", "handoff", "transfer-sheet", "s62"),
        ("２コマから１コマに打ち替える", "cadence", "mixed-exposure", "s63"),
        ("プレスコに口パクを合わせる", "whisper", "mouth", "s64"),
        ("カラースクリプトで明暗を設計", "sequence-light", "color-script", "s65"),
        ("キーショットの影のつながり", "sequence-light", "key-lighting", "s66"),
    ],
)
def test_production_cue_to_sheet_and_evidence(query, scene, method, source):
    hits = search(FOLDER, query)
    assert scene in hits["scenes"] and method in hits["techniques"]
    sheet = plan(FOLDER, [scene])
    assert source in sheet["techniques"][method]["出典"].split()
    assert sheet["sources"][source]["該当箇所"]


def test_lens_mv_links_the_edit_and_reference_accounts():
    result = cli("--plan", "lens-mv")
    assert result.returncode == 0, result.stderr
    sheet = json.loads(result.stdout)
    assert {"reference-sheet", "beat", "beat-insert", "audio-swap"} <= sheet["techniques"].keys()
    assert "MV試写時" in sheet["template"]
    assert "参照専用" in sheet["techniques"]["reference-sheet"]["手順"]
    assert "s67" in sheet["techniques"]["beat-insert"]["出典"].split()
    assert "s68" in sheet["techniques"]["reference-sheet"]["出典"].split()
    for cue, method in (
        ("疑似R2V", "reference-sheet"),
        ("フラッシュカット", "beat-insert"),
        ("靴底で手前を覆う", "foreground-pass"),
        ("音声を差し替える", "audio-swap"),
    ):
        hits = search(FOLDER, cue)
        assert "lens-mv" in hits["scenes"] and method in hits["techniques"]

    result = cli("--source", "Eris Create Lab")
    assert result.returncode == 0, result.stderr
    evidence = json.loads(result.stdout)
    assert {key: card["url"] for key, card in evidence["sources"].items()} == {
        "s67": "https://x.com/Eris_Create_Lab/status/2131225609489793165",
        "s68": "https://x.com/Eris_Create_Lab/status/2130982686332498194",
    }
    assert set(evidence["scenes"]["lens-mv"]["match"].split()) == {
        "reference-sheet",
        "foreground-pass",
        "beat-insert",
        "audio-swap",
    }
    assert "最大遮蔽" in sheet["template"]
    assert "foreground-pass" in sheet["techniques"]
    assert set(sheet["techniques"]["foreground-pass"]["出典"].split()) == {
        "s67",
        "s68",
    }


def test_reverse_lookup_only_follows_direct_citations():
    from astrally.docs.japanimation import from_source

    catalog = plan(FOLDER, list(read_cards(FOLDER, "scenes")))
    for source, account in catalog["sources"].items():
        result = from_source(FOLDER, source)
        assert result["sources"] == {source: account}
        methods = {k for k, v in catalog["techniques"].items() if source in v["出典"].split()}
        assert methods == result["techniques"].keys()
        assert result["scenes"]
        for key, scene in catalog["scenes"].items():
            hits = methods.intersection(scene["技法"].split())
            assert hits == set(result["scenes"].get(key, {}).get("match", "").split())


def test_work_title_and_source_id_cli():
    result = cli("--source", "正解するカド")
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert list(data["sources"]) == ["s64"]
    assert "交互" in data["sources"]["s64"]["記録"]
    assert data["scenes"]["cadence"]["match"] == "mixed-exposure"
    assert "spacing" not in data["techniques"] and "template" not in data
    assert "s29" in search(FOLDER, "すずめの戸締まりの雨")["sources"]
    assert "s63" in search(FOLDER, "Ｓ６３")["sources"]
    assert "sources" not in search(FOLDER, "s6")
    assert "s65" not in search(FOLDER, "on").get("sources", {})
    assert search(FOLDER, "ONIのカラースクリプト")["sources"].keys() == {"s65", "s66"}
    assert "cadence" not in search(FOLDER, "12コマで振り向く")["scenes"]
    assert "mixed-exposure" not in search(FOLDER, "２３コマ目")["techniques"]
    bad = cli("--source", "s999")
    assert bad.returncode == 2 and bad.stdout == ""
    assert "s999" in json.loads(bad.stderr)["error"]


def test_paper_flipping_does_not_route_to_shadows():
    for text in ("紙パラ", "パララックス", "パラメトリック"):
        assert "double" not in search(FOLDER, text)["scenes"]
    assert "double" in search(FOLDER, "パラ掛け")["scenes"]
