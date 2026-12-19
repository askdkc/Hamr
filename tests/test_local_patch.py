import numpy as np
import pytest

cv2 = pytest.importorskip("cv2")
from astrally.finish.local_patch import feathered_patch


def test_native_crop_equals_full_frame_at_edges_overlap_and_outside():
    rng=np.random.default_rng(109)
    base=rng.integers(0,256,(113,251,3),dtype=np.uint8)
    donor=rng.integers(0,256,base.shape,dtype=np.uint8)
    weights=[]
    regions=[]
    for band, points in [(16,[(-21,3),(30,8),(36,40)]),(8,[(20,-8),(64,4),(45,34)]),
                         (4,[(230,95),(260,102),(245,129)]),(9,[(280,1),(300,9),(270,12)])]:
        poly=np.array(points,np.int32)
        regions.append((band,[poly]))
        m=np.zeros(base.shape[:2],np.uint8)
        cv2.fillPoly(m,[poly],1)
        a=np.clip(1-cv2.distanceTransform(1-m,cv2.DIST_L2,5)/band,0,1)
        weights.append(a*a*(3-2*a))
    w=np.maximum.reduce(weights)
    start=base.astype(np.float32)
    want=np.round(start+(donor.astype(np.float32)-start)*w[...,None]).astype(np.uint8)
    got=feathered_patch(base,donor,regions)
    assert np.array_equal(got,want)
    assert np.array_equal(got[w==0],base[w==0])
    assert np.any(got!=base)
    assert not np.shares_memory(feathered_patch(base,donor,[]),base)
    with pytest.raises(ValueError,match="feather"):
        feathered_patch(base,donor,[(0,regions[0][1])])


def test_union_contours_does_not_knock_out_overlap():
    base=np.zeros((64,64,3),np.uint8)
    donor=np.full_like(base,255)
    p=np.array([(2,3),(31,3),(31,35),(2,35)],np.int32)
    q=np.array([(20,10),(45,10),(45,45),(20,45)],np.int32)
    pattern=[(3,[p,q])]
    assert feathered_patch(base,donor,pattern,union_contours=True)[20,25,0]==255
    assert feathered_patch(base,donor,pattern)[20,25,0]==0
