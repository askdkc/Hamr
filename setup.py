"""Ship the production guides from their canonical locations in both distributions."""

from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py

# Limit the bundle to public guides and their assets. Keep the relative paths
# between SKILL.md, the prompts and the other production documents intact.
SKILLS = Path("src/astrally/docs/skills.txt").read_text(encoding="utf-8").splitlines()
GUIDES = [
    "3D-CREATION-WORKFLOW",
    "AnimeEyes",
    "AnimeCharacterStudio",
    "AstrallyCostume",
    "AstrallyStudio",
    "AuthoredShots",
    "ArtDirectionPatterns",
    "BodyMasters",
    "CameraRequest",
    "CG-Studio-Production",
    "CharacterComparison",
    "CharacterFidelity",
    "DirectRendering",
    "EventReview",
    "EyeCatalogMetal",
    "FiberProduction",
    "Finishing",
    "FootageReconstruction",
    "CinematicLandscapes",
    "ImageBoard",
    "HumanoitHands",
    "JAPANIMATION-WORKFLOW",
    "Metal",
    "MovieWorkflow",
    "NativeShot",
    "PhotorealWalkthrough",
    "PortraitInstructions",
    "PortraitLayers",
    "PortraitTextiles",
    "PortraitTurntablePrompt",
    "ProceduralWorld",
    "PropSync",
    "ReferenceVideo",
    "Sakuga",
    "SakugaFields",
    "SakugaQuality",
    "SakugaV3",
    "SakugaV4",
    "SakugaTools",
    "Sculta",
    "SurfaceHairBSDF",
    "SurfaceProduction",
    "Upscale",
    "WorldHarness",
]


def production_files():
    skills = Path(".agents/skills")
    files = [
        Path("AGENTS.md"),
        Path("SOUL.md"),
        Path("docs/assets/eyes-v1.png"),
        Path("tools/benchmark_finish.py"),
        Path("tools/benchmark_edit_schedule.py"),
        Path("examples/skychime-events.json"),
        Path("tools/check_finish.py"),
        Path("examples/fiber/parting.json"),
        Path("examples/fiber/study.py"),
        Path("examples/procedural/sections.json"),
        Path("examples/procedural/cinematic-district.json"),
        *(
            Path("examples/procedural") / folder / name
            for folder in ("", "cinema")
            for name in (
                "cathedral.json",
                "station.json",
                "school.json",
                "japanimation.json",
                "seat.sculta",
                "support.sculta",
            )
        ),
        *(Path("docs") / f"{name}.md" for name in GUIDES),
        skills / "japanimation-workflow/scripts/check_canvas.py",
        skills / "japanimation-workflow/scripts/check_spacing.py",
        skills / "blender-core/LICENSE",
        skills / "blender-core/UPSTREAM.md",
        skills / "blender-character-workflow/LICENSE",
        skills / "blender-character-workflow/UPSTREAM.md",
        skills / "astrally-environment-production/scripts/audit_pair.py",
        skills / "astrally-environment-production/scripts/smoke_test.sh",
        skills / "astrally-threejs/scripts/capture-subject.mjs",
        skills / "astrally-blender-anything/requirements.txt",
    ]
    for ext in ("py", "cpp", "h", "swift", "sh", "json", "html"):
        files.extend(sorted(Path("tools/japanimation").glob(f"*.{ext}")))
    for ext in ("py", "hpp", "mm", "metal", "md"):
        files.extend(sorted(Path("tools/skychime").glob(f"*.{ext}")))
    for name in SKILLS:
        folder = skills / name
        files.append(folder / "SKILL.md")
        if name in {"astrally-blender-anything", "astrally-cinematic-landscapes"}:
            files.extend([folder / "LICENSE", folder / "UPSTREAM.md"])
        if name == "astrally-blender-anything":
            files.extend(sorted(folder.glob("scripts/*.py")))
            files.extend(sorted(folder.glob("scripts/blender/*.py")))
        if name.startswith("blender-"):
            files.extend(sorted(folder.glob("scripts/*.py")))
            files.extend(sorted(folder.glob("assets/addon_template/*.py")))
            files.extend(sorted(folder.glob("assets/addon_template/blender_manifest.toml")))
        for pattern in ("agents/openai.yaml", "references/*.md", "schemas/*.schema.json"):
            files.extend(sorted(folder.glob(pattern)))
    for path in files:
        if not path.is_file() or path.resolve() != Path.cwd() / path:
            raise ValueError(f"Missing or linked production resource: {path}")
        yield str(path)


class ProductionBuild(build_py):
    def get_source_files(self):
        return [*super().get_source_files(), *production_files()]

    def build_package_data(self):
        super().build_package_data()
        root = Path(self.build_lib) / "astrally" / "docs" / "production"
        for source in production_files():
            dest = root / source
            self.mkpath(str(dest.parent))
            self.copy_file(source, str(dest))


setup(cmdclass={"build_py": ProductionBuild})
