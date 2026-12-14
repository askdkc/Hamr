"""A light table with two genuinely different directions on the same terrace."""

from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from astrally.harness import runner, studio
from astrally.harness.contracts import Material, World
from astrally.movie.project import read_json

TERRACE = Path(__file__).resolve().parents[1] / "examples" / "world" / "terrace.json"


def settings() -> dict[str, Any]:
    return dict(
        version="astrally.directions/1",
        title="Tidepool",
        subtitle="A study of two tides. </script><svg onload=alert(1)>",
        cover="wide",
        samples=2,
        looks={
            "dawn": dict(name="Dawn", intention="Amber on the deck."),
            "dusk": dict(
                name="Dusk",
                intention="Cool the light over the water.",
                lights={"sunset": dict(gain=0.3, color=[0.2, 0.5, 1.0])},
                exposure=-0.4,
                contrast=True,
            ),
        },
    )


def mock_worker(
    renderer: str,
    temp: Path,
    world: dict[str, Any],
    scene: Path,
    build: bool,
    jobs: list,
    assets: dict,
    log: Path,
) -> None:
    assert renderer == "stub" and build
    assert len(assets) == 2
    runner.write(temp / "world-audit.json", {"reopened": True})
    for shot, folder in jobs:
        path = Path(folder)
        runner.write(
            path / "device.json",
            dict(
                engine="CYCLES_METAL",
                device=["stub"],
                shot=shot["id"],
                samples=[dict(frame=n) for n in shot["frames"]],
            ),
        )
        for n in shot["frames"]:
            frame = Image.new("RGB", (480, 270), (50, 80, n))
            frame.save(path / f"{n - shot['start']:06d}.png")


@pytest.fixture
def table(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    tools = dict(numpy="test", ffmpeg="test", ffprobe="test")
    monkeypatch.setattr(runner, "runtime", lambda: ("stub", tools))
    monkeypatch.setattr(runner, "_worker", mock_worker)
    path = tmp_path / "directions.json"
    runner.write(path, settings())
    out = tmp_path / "table"
    receipt = studio.proof(TERRACE, path, out)
    assert receipt["technical_only"] and receipt["frames_per_look"] == 6
    runner.write(
        out / "choice.json",
        dict(
            version="astrally.choice/1",
            table_sha256=receipt["table_sha256"],
            look="dusk",
            notes="The cool key leaves the boards readable.",
        ),
    )
    return out


def test_direction_replays_full_world_without_promoting_preview(table: Path) -> None:
    choice, _, selected = studio._read_table(table, None, table / "choice.json")
    assert choice.look == "dusk" and "boards" in choice.notes
    deck = table / "deck"
    original = World.model_validate(read_json(TERRACE))
    assert selected.lights["sunset"].power == original.lights["sunset"].power * 0.3
    assert selected.finish.exposure == -0.4
    assert selected.cameras == original.cameras
    assert selected.shots == original.shots
    assert selected.samples == original.samples == 10
    assert read_json(deck / "proof-dusk.json")["samples"] == 2
    assert read_json(table / "table.json")["results"]["dusk"]["close"]["frames"] == [12, 18, 23]
    assert (deck / "dusk" / "close" / "000011.png").is_file()
    assert len(list((deck / "assets").glob("*"))) == 2
    assert str(TERRACE.parent) not in (deck / "world.json").read_text()
    assert "</script><svg" not in (table / "index.html").read_text()
    assert studio._read_table(table, "dawn", None)[2].lights == original.lights
    with pytest.raises(ValueError, match="locked Astra board"):
        runner._art(deck / "world.json", selected, False, None)


@pytest.mark.parametrize("item", ["world.json", "dawn/wide/000006.png", "proof-dusk.json"])
def test_changed_deck_invalidates_choice(table: Path, item: str) -> None:
    (table / "deck" / item).write_bytes(b"changed")
    with pytest.raises(ValueError, match="stale proof"):
        studio._read_table(table, None, table / "choice.json")


def test_wrong_table_and_unknown_look_fail_before_creating_take(table: Path) -> None:
    choice = read_json(table / "choice.json")
    runner.write(table / "wrong.json", {**choice, "table_sha256": "0" * 64})
    out = table.parent / "take"
    with pytest.raises(ValueError, match="different light table"):
        studio.take(table, out, None, table / "wrong.json")
    with pytest.raises(ValueError, match="unknown look"):
        studio.take(table, out, "other", None)
    assert not out.exists()


def test_deck_rejects_link_to_external_bytes(table: Path) -> None:
    (table / "deck" / "linked").symlink_to(TERRACE)
    with pytest.raises(ValueError, match="links"):
        studio._read_table(table, "dawn", None)


@pytest.mark.parametrize(
    ("edit", "reason"),
    [
        ({"cover": "lost"}, "cover"),
        ({"divisor": 2}, "aspect"),
        ({"samples": 65}, "samples"),
        ({"looks": {"red": dict(name="Red", intention="Only one.")}}, "looks"),
    ],
)
def test_invalid_brief_never_starts_renderer(tmp_path: Path, edit: dict, reason: str) -> None:
    runner.write(tmp_path / "in.json", {**settings(), **edit})
    with pytest.raises(ValueError, match=reason):
        studio.proof(TERRACE, tmp_path / "in.json", tmp_path / "out")
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize(("change", "error"), [({}, "distinct"), ({"lost": {}}, "no light")])
def test_no_effect_or_missing_lamp(tmp_path: Path, change: dict, error: str) -> None:
    d = settings()
    d["looks"]["dusk"] = dict(name="Dusk", intention="Same.", lights=change)
    runner.write(tmp_path / "directions.json", d)
    with pytest.raises(ValueError, match=error):
        studio.proof(TERRACE, tmp_path / "directions.json", tmp_path / "out")


def test_mineral_pigments_require_a_simple_color() -> None:
    pigments = dict(vein=[0.9, 0.8, 0.6], shade=[0.1, 0.1, 0.3])
    assert Material.model_validate(dict(color=[0.8, 0.5, 0.2], mineral=pigments)).mineral
    for name in ("copper", "cloth"):
        base = read_json(TERRACE)["materials"][name]
        with pytest.raises(ValueError, match="mineral"):
            Material.model_validate(dict(**base, mineral=pigments))


def test_sparse_moments_obey_half_open_cuts() -> None:
    assert studio._moments(19, 20) == [19]
    assert studio._moments(20, 22) == [20, 21]
    assert studio._moments(22, 40) == [22, 31, 39]


def test_ignore_only_finder_metadata(table: Path) -> None:
    folder = table / "deck" / "dusk"
    (folder / ".DS_Store").write_bytes(b"local preview state")
    assert studio._read_table(table, "dusk", None)[0].look == "dusk"
    (folder / "stray.txt").write_text("Unaccounted input")
    with pytest.raises(ValueError, match="stale proof"):
        studio._read_table(table, "dusk", None)


def test_effective_shader_change_invalidates_study(
    table: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    normal = runner.code

    def changed(*sources: Path) -> dict[str, str]:
        result: dict[str, str] = normal(*sources)
        if "materials_blender.py" in result:
            result["materials_blender.py"] = "0" * 64
        return result

    monkeypatch.setattr(runner, "code", changed)
    with pytest.raises(ValueError, match="effective scene"):
        studio._read_table(table, "dawn", None)


def test_renderer_drift_rejected(table: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tools = dict(numpy="test", ffmpeg="test", ffprobe="test", blender_version="changed")
    monkeypatch.setattr(runner, "runtime", lambda: ("stub", tools))
    with pytest.raises(ValueError, match="renderer"):
        studio._read_table(table, "dusk", None)


def test_pcm_identical_for_all_directions(table: Path) -> None:
    import wave

    deck = table / "deck"
    for name in ("dawn", "dusk"):
        selected = studio._read_table(table, name, None)[2]
        recipe = {**selected.model_dump(), "end": 24}
        path = table / f"{name}.wav"
        runner._sound(path, recipe)
        assert (deck / "soundtrack.wav").read_bytes() == path.read_bytes()
        with wave.open(str(path)) as stream:
            assert (stream.getnframes(), stream.getframerate(), stream.getnchannels()) == (
                96000,
                48000,
                2,
            )
    (deck / "soundtrack.wav").write_bytes(b"stale music")
    with pytest.raises(ValueError, match="stale proof"):
        studio._read_table(table, "dawn", None)


def test_project_archive_allows_only_named_files(tmp_path: Path) -> None:
    from zipfile import ZipFile

    from astrally.harness.folio import _archive
    from astrally.movie.project import sha256

    private = tmp_path / "private.txt"
    private.write_text("personal notes")
    frame = tmp_path / "image.png"
    Image.new("RGB", (80, 80), "red").save(frame)
    path = tmp_path / "work.zip"
    digest = _archive({"Screening/image.png": frame}, path, "Open here")
    assert sha256(path) == digest
    with ZipFile(path) as z:
        assert set(z.namelist()) == {"Read me.txt", "Screening/image.png"}
        assert z.read("Screening/image.png") == frame.read_bytes()
    with pytest.raises(FileExistsError):
        _archive({}, path, "Again")
    with pytest.raises(ValueError, match="invalid archive path"):
        _archive({"../out.txt": private}, tmp_path / "bad.zip", "")
    assert not (tmp_path / "bad.zip").exists()


def test_studio_shows_focal_length_for_each_frame():
    data = read_json(TERRACE)
    data["cameras"]["close"].update(lens_mm=72, end_lens_mm=40, ease=True)
    world = World.model_validate(data)
    summary = studio._summary(world, studio.Directions.model_validate(settings()))
    first, second = summary["shots"]
    assert first["zoom"] is None
    assert second["zoom"][0] == 72
    assert second["zoom"][-1] == 40
    assert len(second["zoom"]) == second["end"] - second["start"]
    assert second["zoom"] == sorted(second["zoom"], reverse=True)
