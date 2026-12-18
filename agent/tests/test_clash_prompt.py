import numpy as np
import pytest

from recognition.exclusives.ClashPrompt import find_clash_center


def _frame(x, y, background, *, dot=True, ring=True):
    frame = np.full((720, 1280, 3), background, np.uint8)
    dy, dx = np.ogrid[-60:61, -60:61]
    dist = np.hypot(dx, dy)
    patch = frame[y - 60 : y + 61, x - 60 : x + 61]
    if dot:
        patch[dist <= 12] = 250
    if ring:
        patch[(dist >= 44) & (dist <= 48)] = 225
    return frame


@pytest.mark.parametrize("x, y", [(1024, 540), (994, 557), (1078, 485)])
@pytest.mark.parametrize("background", [22, 145, 185])
def test_detect_offset_and_translucent_background(x, y, background):
    center = find_clash_center(_frame(x, y, background))
    assert center is not None
    assert np.hypot(center[0] - x, center[1] - y) <= 4


def test_reject_incomplete_prompts_and_solid_flash():
    assert find_clash_center(_frame(1024, 540, 15, ring=False)) is None
    assert find_clash_center(_frame(1024, 540, 15, dot=False)) is None
    assert find_clash_center(_frame(1024, 540, 255, dot=False, ring=False)) is None
    assert find_clash_center(_frame(850, 540, 15)) is None
    assert find_clash_center(np.zeros((360, 640, 3), np.uint8)) is None
