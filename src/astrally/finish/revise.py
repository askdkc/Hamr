"""Explicit frame edits. Preserve source-time and refuse ambiguous linked edits."""

import json
from typing import Literal

from pydantic import Field

from astrally.movie.project import Name, Record, read_json

from .timeline import Edit


class Change(Record):
    op: Literal["trim", "split", "roll", "ripple", "slip", "slide"]
    clip: Name
    frames: int
    right: Name | None = None


class Changes(Record):
    changes: list[Change] = Field(min_length=1)


def apply(edit, change):
    c = next((v for v in edit.clips if v.id == change.clip), None)
    if c is None:
        raise ValueError(f"Missing clip {change.clip}")
    track = [v for v in edit.clips if v.track == c.track]
    index = track.index(c)
    prev = track[index - 1] if index else None
    following = track[index + 1] if index + 1 < len(track) else None
    op, n = change.op, change.frames

    def require_unit(clip):
        if clip.speed != "1" or clip.ramp or clip.transition != "cut":
            raise ValueError("Edit retimed or transitioning handles in the source recipe")

    def next_cut():
        if not following or c.end != following.start:
            raise ValueError("Needs an adjacent outgoing cut")
        require_unit(following)

    if op == "slip":
        c.first += n
    elif op == "split":
        require_unit(c)
        if not change.right or not c.start < n < c.end or c.fade_in or c.fade_out:
            raise ValueError("Split needs a new right ID and an interior frame without fades")
        right = c.model_copy(deep=True)
        right.id = change.right
        right.first += n - c.start
        right.start = n
        c.end = n
        edit.clips.append(right)
    elif op == "ripple":
        require_unit(c)
        if c.track:
            raise ValueError("Ripple uses the primary clock")
        boundary = c.end
        for s in edit.clips + edit.audio + edit.titles + edit.holds + edit.black:
            if s is c:
                continue
            if s.start >= boundary:
                s.start += n
                s.end += n
            elif s.end > min(boundary, boundary + n):
                raise ValueError("Split or retime the cue spanning the ripple first")
        c.end += n
    elif op == "trim":
        require_unit(c)
        c.end += n
    else:
        next_cut()
        require_unit(c)
        if op == "slide":
            if not prev or prev.end != c.start:
                raise ValueError("Slide needs two adjacent cuts")
            require_unit(prev)
            prev.end += n
            c.start += n
        c.end += n
        following.start += n
        following.first += n
    # In-place assignment on the isolated copy must still satisfy all field bounds.
    result = Edit.model_validate(edit.model_dump())
    result.check()
    return result


def run(src, out, changes):
    if src.resolve().parent != out.resolve().parent:
        raise ValueError("Save the new recipe next to its source to preserve relative paths")
    edit = Edit.model_validate(read_json(src))
    edit.check()
    ops = Changes.model_validate(read_json(changes))
    for change in ops.changes:
        edit = apply(edit, change)
    with out.open("x", encoding="utf-8") as f:
        json.dump(edit.model_dump(exclude_defaults=True), f, ensure_ascii=False, indent=2)
    return dict(recipe=str(out), frames=edit.frames, clips=len(edit.clips))
