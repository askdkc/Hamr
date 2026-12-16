"""Registered close-ups and joint inspections of a saved, articulated Blender revision."""

from pathlib import Path
from typing import Annotated, Literal

from PIL import Image, ImageDraw, ImageFont
from pydantic import Field, model_validator

from astrally.blender_bridge.runner import run_blender_script
from astrally.direct.shot import Vec
from astrally.movie.project import Name, Record, Sha, Text, fingerprint, read_json, sha256

from .board import TurnaroundBoard, checked, write_once
from .fit import _compare
from .overlay import _still


class Joint(Record):
    parent: Text
    child: Text
    axis: Vec
    panel: Name

    @model_validator(mode="after")
    def check_axis(self):
        if self.child == self.parent or abs(sum(x * x for x in self.axis) - 1) > 1e-5:
            raise ValueError("expected distinct parts and a unit axis")
        return self


class Hinge(Joint):
    kind: Literal["hinge"]
    pivot_mm: Vec
    degrees: float = Field(gt=-180, lt=180, allow_inf_nan=False)


class Slider(Joint):
    kind: Literal["slider"]
    millimeters: float = Field(allow_inf_nan=False)


class Plan(Record):
    version: Literal["astrally.mechanism/1"]
    board_sha256: Sha
    first_frame: int = Field(ge=1)
    last_frame: int = Field(le=1048574)
    cameras: dict[Name, Text]
    joints: dict[Name, Annotated[Hinge | Slider, Field(discriminator="kind")]] = Field(min_length=1)
    guards: list[Text] = Field(default_factory=list)
    tolerance_mm: float = Field(default=0.05, gt=0, allow_inf_nan=False)
    tolerance_deg: float = Field(default=0.1, gt=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def check_targets(self):
        if self.last_frame <= self.first_frame:
            raise ValueError("expected a forward frame range")
        if not {j.panel for j in self.joints.values()} <= self.cameras.keys():
            raise ValueError("each joint needs a detail camera")
        for joint in self.joints.values():
            if isinstance(joint, Hinge):
                measurable = abs(joint.degrees) > self.tolerance_deg
            else:
                measurable = abs(joint.millimeters) > self.tolerance_mm
            if not measurable:
                raise ValueError("travel must exceed tolerance")
        return self


def _previous(folder, plan, panels, root):
    report = read_json(folder / "report.json")
    if report.get("version") != "astrally.mechanism-report/1" or report.get(
        "plan_sha256"
    ) != fingerprint(plan.model_dump()):
        raise ValueError("previous inspection used different artwork or joint targets")
    measurements = folder / "measurements.json"
    if sha256(measurements) != report.get("measurements_sha256"):
        raise ValueError("previous measurements changed")
    proof = read_json(measurements)
    for key in plan.cameras:
        detail = report.get("details", {}).get(key, {})
        actual = _compare(root, panels[key], folder / key / "rest.png", None)
        if detail.get("camera") != proof["cameras"][key] or any(
            detail.get(k) != value for k, value in actual.items()
        ):
            raise ValueError(f"{key}: previous comparison changed")
    return report


def _sheet(folder, key, artwork, previous, proof):
    """Keep all six crops at identical scale. The strip marks every failed frame."""
    frames, stress = proof["frames"], proof["stress_frame"]
    first, last = frames[0]["frame"], frames[-1]["frame"]
    review = folder / "review"
    cells = [
        ("Artwork", artwork),
        (f"Rest   /   {first}", folder / "rest.png"),
        ("50% overlay", review / "overlay-50.png"),
        ("Previous rest", previous / key / "rest.png")
        if previous
        else ("RGBA difference", review / "difference.png"),
        (f"Inspection   /   {stress}", folder / "stress.png"),
        (f"End   /   {last}", folder / "end.png"),
    ]
    canvas = Image.new("RGB", (1032, 672), "#131920")
    draw = ImageDraw.Draw(canvas)
    try:
        font = ImageFont.load_default(size=17)
    except TypeError:
        font = ImageFont.load_default()
    draw.text((18, 15), key, font=font, fill="white")
    for i, (title, path) in enumerate(cells):
        x, y = 18 + i % 3 * 338, 56 + i // 3 * 280
        draw.text((x, y), title, font=font, fill="#afc3d1")
        draw.rectangle((x, y + 28, x + 319, y + 259), fill="#28323e")
        image = _still(path)
        scale = min(320 / image.width, 232 / image.height)
        size = tuple(max(1, round(n * scale)) for n in image.size)
        tile = image.resize(size, Image.Resampling.LANCZOS)
        canvas.paste(tile, (x + (320 - tile.width) // 2, y + 28 + (232 - tile.height) // 2), tile)
    failed = [i for i, row in enumerate(frames) if row["issues"]]
    draw.text(
        (18, 610),
        f"Mechanical issues in {len(failed)} of {len(frames)} frames",
        font=font,
        fill="#ff997e" if failed else "#80ddc9",
    )
    draw.rectangle((18, 640, 1013, 651), fill="#458f80")
    for i in failed:
        x = 18 + 996 * i // len(frames)
        draw.rectangle((x, 640, max(x, 17 + 996 * (i + 1) // len(frames)), 651), fill="#ff8467")
    canvas.save(review / "sheet.png")


def inspect(lock: Path, recipe: Path, scene: Path, out: Path, previous: Path | None = None):
    state = checked(lock)
    plan = Plan.model_validate(read_json(recipe))
    if not isinstance(state.board, TurnaroundBoard) or plan.board_sha256 != state.digest:
        raise ValueError("expected the pinned version 3 board")
    if scene.suffix != ".blend" or not scene.is_file():
        raise ValueError("expected a saved .blend revision")
    scene = scene.resolve(strict=True)
    revision = sha256(scene)
    panels = {p.id: p for p in state.board.panels if p.role == "detail"}
    sizes = {}
    for key in plan.cameras:
        if key not in panels:
            raise ValueError(f"{key}: expected a locked detail panel")
        with Image.open(panels[key].image.resolve(lock.parent)) as art:
            sizes[key] = art.size
    prior = _previous(previous, plan, panels, lock.parent) if previous else None
    out.mkdir(parents=True)
    worker = Path(__file__).with_name("mechanism_blender.py")
    job = dict(
        plan=plan.model_dump(), sizes=sizes, scene_sha256=revision, worker_sha256=sha256(worker)
    )
    write_once(out / "job.json", job)
    result = run_blender_script(
        worker,
        blender_args=["--factory-startup", "--disable-autoexec", str(scene)],
        render=True,
        script_args=[str(out.resolve())],
        timeout=1800,
    )
    (out / "blender.log").write_text(result.stdout + result.stderr, encoding="utf-8")
    if not result.success:
        raise ValueError("Blender inspection failed: " + (result.stdout + result.stderr)[-1500:])
    proof = read_json(out / "measurements.json")
    frames = proof["frames"]
    if [row["frame"] for row in frames] != list(range(plan.first_frame, plan.last_frame + 1)):
        raise ValueError("incomplete mechanism sweep")
    details = {}
    for key in plan.cameras:
        folder = out / key
        for name in ("rest", "stress", "end"):
            image = _still(folder / f"{name}.png")
            if image.size != sizes[key] or not image.getchannel("A").getbbox():
                raise ValueError(f"{key}: empty or misregistered {name} capture")
        detail = _compare(lock.parent, panels[key], folder / "rest.png", folder / "review")
        detail.update(camera=proof["cameras"][key], preserve=panels[key].preserve)
        if prior:
            old = prior["details"][key]
            if old["camera"] != detail["camera"]:
                raise ValueError(f"{key}: camera registration changed between revisions")
            detail["similarity_delta"] = detail["similarity"] - old["similarity"]
            detail["different_pixels_delta"] = detail["different_pixels"] - old["different_pixels"]
        _sheet(folder, key, panels[key].image.resolve(lock.parent), previous, proof)
        detail["sheet"] = f"{key}/review/sheet.png"
        details[key] = detail
    failures = [row for row in frames if row["issues"]]
    report = dict(
        version="astrally.mechanism-report/1",
        board_sha256=state.digest,
        scene_sha256=revision,
        plan_sha256=fingerprint(job["plan"]),
        measurements_sha256=sha256(out / "measurements.json"),
        previous_scene_sha256=prior["scene_sha256"] if prior else None,
        mechanics_passed=not failures,
        failed_frames=[row["frame"] for row in failures],
        first_failure=failures[0] if failures else None,
        stress_frame=proof["stress_frame"],
        end_travel=frames[-1]["joints"],
        details=details,
        art_approved=False,
    )
    if (
        fingerprint(read_json(out / "job.json")) != fingerprint(job)
        or sha256(scene) != revision
        or checked(lock).digest != state.digest
        or Plan.model_validate(read_json(recipe)) != plan
        or sha256(worker) != job["worker_sha256"]
    ):
        raise ValueError("inputs changed during inspection")
    write_once(out / "report.json", report)
    return report
