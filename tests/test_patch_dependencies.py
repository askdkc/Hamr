from dataclasses import replace
import pytest
from astrally.finish.patch_dependencies import FrameReceipt, changed_ordinals

def test_ordinal_and_three_independent_bytes_and_scene_settings():
    rows=[FrameReceipt(i,'1'*64,'2'*64,'3'*64,'4'*64) for i in range(5)]
    assert changed_ordinals(rows,rows[::-1])==()
    assert changed_ordinals(rows,rows[1:])==()
    for fld in ('base_sha256','donor_sha256','mask_sha256','shot_settings_sha256'):
        edit=replace(rows[3],**{fld:'a'*64})
        assert changed_ordinals(rows,[*rows[:3],edit,rows[4]])==(3,)
    assert changed_ordinals(rows,[*rows,replace(rows[2],ordinal=5)])==(5,)
    with pytest.raises(ValueError,match='duplicated'):
        changed_ordinals(rows,[rows[3],rows[3]])
    with pytest.raises(ValueError,match='digest'):
        replace(rows[1],donor_sha256='x')
