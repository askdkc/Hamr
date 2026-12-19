import pytest
from astrally.production.art_direction_motion import observe


def test_camera_similarity_does_not_become_hair_motion():
    first=dict(ordinal=30,pts="1.015",anchors=[[5,0],[5,10]],marks={"tip":[1,2],"other":None})
    # Rotate, shift and zoom 2x; head-relative tip stays fixed.
    nx=lambda p:[3-2*p[1],-8+2*p[0]]
    second=dict(ordinal=32,pts="1.1",anchors=[nx(p) for p in first["anchors"]],
                marks={"tip":nx(first["marks"]["tip"]),"other":None})
    a,b=observe([first,second])
    assert a["marks"]==b["marks"]
    assert b["pts"]=="11/10"
    wrong=dict(second,marks={"tip":[-4,-12],"other":None})
    assert observe([first,wrong])[1]["marks"]["tip"]!=a["marks"]["tip"]
    assert observe([first,dict(second,marks={"tip":None})])[1]["marks"]["tip"] is None
    with pytest.raises(ValueError,match="increase"):
        observe([second,first])
    with pytest.raises(ValueError,match="collapsed"):
        observe([dict(first,anchors=[[1,1],[1,1]])])
