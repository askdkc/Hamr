"""Measure screen-space secondary motion against two visible head anchors."""
from __future__ import annotations

from fractions import Fraction
import math

def _point(value):
    if not isinstance(value,(list,tuple)) or len(value)!=2:
        raise ValueError("need an XY point")
    x,y=value
    if not all(type(v) in (int,float) and math.isfinite(v) for v in (x,y)):
        raise ValueError("nonfinite point")
    return complex(x,y)


def observe(rows):
    """Return continuous time, head-normalized traces and explicit gaps.

    A visible silhouette mark can be an extremum, not a single material point.
    No interpolation is inferred for occluded/uncertain landmarks.
    """
    frames=[]
    previous_time=previous_ordinal=None
    for row in rows:
        ordinal=row["ordinal"]
        if type(ordinal) is not int or ordinal<0 or (previous_ordinal is not None and ordinal<=previous_ordinal):
            raise ValueError("ordinals must increase")
        value=row["pts"]
        if not isinstance(value,str):
            raise ValueError("PTS must be an exact decimal or rational string")
        time=Fraction(value)
        if time<0 or (previous_time is not None and time<=previous_time):
            raise ValueError("presentation times must increase")
        nose,eye=map(_point,row["anchors"])
        axis=eye-nose
        if abs(axis)<=1:
            raise ValueError("head anchors have collapsed")
        evidence={}
        for name,p in row["marks"].items():
            if p is None:
                evidence[name]=None
            else:
                local=(_point(p)-nose)/axis
                evidence[name]=[local.real,local.imag]
        frames.append({"ordinal":ordinal,"pts":str(time),"marks":evidence})
        previous_time,previous_ordinal=time,ordinal
    return frames
