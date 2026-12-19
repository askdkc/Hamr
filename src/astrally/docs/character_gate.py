"""Fail closed on incomplete human review of an exact character candidate."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from astrally.movie.media import inspect_clip

ROLES = ("approved_front", "held_out", "action")
PARTS = {
    "head": frozenset(("face", "eyes", "hair")),
    "full_character": frozenset(("face", "eyes", "hair", "neck_shoulders",
                                 "hands", "costume", "accessories")),
}
SHA = re.compile(r"[0-9a-f]{64}")


def _digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _verified(root, record):
    if not isinstance(record, dict) or not isinstance(record.get("path"), str):
        raise ValueError("Expected a relative path and SHA-256")
    relative = Path(record["path"])
    digest = record.get("sha256")
    path = root / relative
    if relative.is_absolute() or ".." in relative.parts or path.resolve() != path or not path.is_file():
        raise ValueError(f"Invalid evidence path: {relative}")
    if not isinstance(digest, str) or not SHA.fullmatch(digest) or _digest(path) != digest:
        raise ValueError(f"Evidence digest mismatch: {relative}")
    return path, digest


def _identifier(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Expected a nonempty {label}")
    return value


def _verify_action(path, clock):
    fields=("frames","fps","width","height")
    if not isinstance(clock,dict) or set(clock)!=set(fields):
        raise ValueError("Action review requires an exact video clock")
    if any(type(clock[k]) is not int or clock[k]<1 for k in fields) or clock["frames"]<2:
        raise ValueError("Invalid action video clock")
    report=inspect_clip(path,**clock)
    if report["unique_frames"]<2:
        raise ValueError("Action video contains no distinct decoded frames")


def assess(root, plan):
    """Evaluate a review register; never infer likeness or director approval."""
    if not isinstance(plan,dict) or plan.get("version")!="astrally.character-review/1":
        raise ValueError("Unsupported character-review version")
    scope=plan.get("scope")
    if not isinstance(scope,str) or scope not in PARTS:
        raise ValueError("Unknown character-review scope")
    root=root.resolve()
    _, art=_verified(root,plan.get("approved_artwork"))
    candidate, revision=_verified(root,plan.get("candidate"))
    if candidate.suffix.lower() not in (".blend",".glb"):
        raise ValueError("Expected an editable Blender or GLB candidate")
    rows=plan.get("reviews")
    if not isinstance(rows,dict) or set(rows)-set(ROLES):
        raise ValueError("Unknown review role")
    blockers=[]
    states=set()
    artifacts=set()
    for role in ROLES:
        row=rows.get(role)
        if row is None:
            blockers.append(f"{role}: missing")
            continue
        if not isinstance(row,dict):
            raise ValueError(f"{role}: expected a review record")
        path, digest=_verified(root,row.get("evidence"))
        if digest in artifacts:
            raise ValueError("Cannot reuse identical evidence for separate roles")
        artifacts.add(digest)
        if row.get("candidate_sha256")!=revision or row.get("approved_art_sha256")!=art:
            raise ValueError(f"{role}: review is not bound to selected candidate and artwork")
        if role=="action":
            if path.suffix.lower() not in (".mp4",".mov"):
                raise ValueError("Action review requires an MP4 or MOV video artifact")
            _verify_action(path,row.get("clock"))
        else:
            angle=_identifier(row.get("camera_id"),"camera ID")
            if angle in states:
                raise ValueError("Held-out camera must differ from the approved-front camera")
            states.add(angle)
        _identifier(row.get("reviewed_by"),"reviewer")
        parts=row.get("parts")
        if not isinstance(parts,dict) or set(parts)-PARTS[scope]:
            raise ValueError(f"{role}: invalid parts")
        for part in sorted(PARTS[scope]):
            status=parts.get(part,"unreviewed")
            if status not in ("pass","regression","unresolved","unreviewed"):
                raise ValueError(f"{role}/{part}: invalid review outcome")
            if status!="pass":
                blockers.append(f"{role}/{part}: {status}")
    return {"ready_for_director":not blockers,"director_approval":"pending","blockers":blockers}
