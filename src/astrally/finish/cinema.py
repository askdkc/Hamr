"""Local SMPTE theatrical packaging, separate from streaming profiles."""

import shutil
import subprocess
from fractions import Fraction
from xml.etree import ElementTree

from astrally.movie.project import sha256

from .delivery import checked, encode, inspect
from .profiles import PROFILES
from .storage import new_take, write


def run(take, out, name, ratio):
    job = checked(take)
    fps = Fraction(job["fps"])
    if fps not in (24, 25, 30, 48, 50, 60):
        raise ValueError("Author an integer theatrical edit rate")
    if not name.isascii() or not name.isalnum():
        raise ValueError("Use an alphanumeric cinema title")
    create, build, verify = commands = ("dcpomatic2_create", "dcpomatic2_cli", "dcpverify")
    missing = [app for app in commands if not shutil.which(app)]
    if missing:
        raise ValueError("Required cinema tools unavailable: " + ", ".join(missing))
    with new_take(out.resolve()) as work:
        film = work / "film"
        source = work / "picture.mov"
        profile = PROFILES["prores-hq"]
        hashes = encode(take, source, job, profile, False)
        receipt = inspect(source, job, profile, hashes)
        if checked(take)["outputs"] != job["outputs"]:
            raise ValueError("Cinema source changed")
        subprocess.run(
            [
                create,
                "--name",
                name,
                "--dcp-content-type",
                "SHR",
                "--standard",
                "SMPTE",
                "--dcp-frame-rate",
                str(fps),
                "--container-ratio",
                ratio,
                "--output",
                film,
                source,
            ],
            check=True,
        )
        subprocess.run([build, "--no-remote", film], check=True)
        packages = [p.parent for p in film.rglob("ASSETMAP*") if p.is_file()]
        if len(packages) != 1:
            raise ValueError("Expected one cinema package")
        folder = packages[0]
        verification = subprocess.run([verify, folder], capture_output=True, text=True, check=True)
        (work / "verification.txt").write_text(verification.stdout + verification.stderr)
        check_cpl(folder, fps, job["frames"])
        result = dict(
            master=sha256(take / "report.json"),
            mezzanine=receipt,
            package=str(folder.relative_to(work)),
            review="pending",
            assets={
                str(p.relative_to(folder)): sha256(p) for p in folder.rglob("*") if p.is_file()
            },
        )
        write(work / "report.json", result)
    return result


def check_cpl(folder, fps, frames):
    (cpl,) = folder.glob("CPL*.xml")
    root = ElementTree.parse(cpl).getroot()
    total = 0
    for reel in root.findall(".//{*}Reel"):
        durations = []
        for kind in ("MainPicture", "MainSound"):
            (element,) = reel.findall("./{*}AssetList/{*}" + kind)
            num, den = map(int, element.findtext("{*}EditRate").split())
            if Fraction(num, den) != fps:
                raise ValueError(f"Wrong {kind} edit rate")
            duration = int(element.findtext("{*}Duration"))
            entry = int(element.findtext("{*}EntryPoint", "0"))
            if (
                entry < 0
                or duration <= 0
                or entry + duration > int(element.findtext("{*}IntrinsicDuration"))
            ):
                raise ValueError("Invalid CPL source range")
            durations.append(duration)
        if durations[0] != durations[1]:
            raise ValueError("Reel picture/sound mismatch")
        total += durations[0]
    if total != frames:
        raise ValueError("Wrong CPL length")
