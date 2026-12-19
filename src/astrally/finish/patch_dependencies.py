"""Plan ordinal-safe local frame reuse from an immutable input receipt."""
from dataclasses import dataclass
import re

_HASH = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True, slots=True)
class FrameReceipt:
    ordinal: int
    base_sha256: str
    donor_sha256: str
    mask_sha256: str
    shot_settings_sha256: str

    def __post_init__(self):
        if type(self.ordinal) is not int or self.ordinal < 0:
            raise ValueError("invalid frame ordinal")
        for digest in (self.base_sha256,self.donor_sha256,self.mask_sha256,self.shot_settings_sha256):
            if not isinstance(digest,str) or _HASH.fullmatch(digest) is None:
                raise ValueError("invalid frame dependency digest")


def changed_ordinals(previous, current):
    """Return ordinals needing a render, assuming receipts bound to real bytes.

    Filesystem evidence and cached output verification belong to the caller.
    Dropped frames are intentionally not carried into any rebuilt output.
    """
    def index(receipts):
        by_frame={}
        for rec in receipts:
            if not isinstance(rec,FrameReceipt) or rec.ordinal in by_frame:
                raise ValueError("invalid or duplicated frame receipt")
            by_frame[rec.ordinal]=rec
        return by_frame
    prev=index(previous)
    now=index(current)
    return tuple(frame for frame in sorted(now) if now[frame]!=prev.get(frame))
