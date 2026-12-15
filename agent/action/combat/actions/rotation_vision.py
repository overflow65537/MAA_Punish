"""PC 默认键位的信号球与核心条。只读取按键附近的小块画面。"""

from __future__ import annotations

import time

import numpy as np

from action.combat.actions.battle_snapshot import BattleSnapshot
from action.combat.actions.signal_ball_vision import VisionConfig, _classify_hue, bgr_to_hsv

_CONFIG = VisionConfig()
_PC_SLOTS = (1207, 1121, 1035, 949, 863, 777, 691, 605)


def _key(image, x, y):
    # 白色方块内还有深色键名，整片技能闪光不能算键帽。
    patch = image[y-5:y+6, x-5:x+6].min(axis=2)
    return bool(np.count_nonzero(patch > 185) >= 60 and np.count_nonzero(patch < 145) >= 4)


def pc_layout(image):
    return (isinstance(image, np.ndarray) and image.ndim == 3
            and image.shape[0] == 720 and 1280 <= image.shape[1] <= 1284
            and _key(image, 1054, 683))


def read_snapshot(role, image):
    if not pc_layout(image):
        if role.phase == "confirm" and time.monotonic() < role._wait_hud_until:
            return BattleSnapshot(current_color=role.color, current_cls=role.cls_name)
        return None
    # 数字键从右往左连续排列。遇到没有键帽的槽立即停止，避免吃到背景特效。
    slots = []
    for x in _PC_SLOTS:
        if not _key(image, x, 539):
            break
        slots.append(image[478:522, x-22:x+22, :3])
    colors = []
    if slots:
        hsv = bgr_to_hsv(np.concatenate(slots, axis=0))
        for tile in np.split(hsv, len(slots)):
            colored = tile[(tile[:, :, 1] >= 80) & (tile[:, :, 2] >= 145)]
            color, votes = _classify_hue(colored[:, 0], _CONFIG)
            colors.append(color if color and votes[color] >= 80 else None)
    return BattleSnapshot(
        ball_sequence=tuple(colors), ball_count=len(slots),
        energy_ready=_key(image, 915, 683),
        current_color=role.color, current_cls=role.cls_name,
    )


def calibrated(image):
    """V 形校准条已到两翼的 80% 刻度。切入自带的校准值也算在内。"""
    if not pc_layout(image):
        return False
    for x in (614, 666):
        b, g, r = image[655:660, x-2:x+3, :3].astype(np.int16).transpose(2, 0, 1)
        if np.count_nonzero((b > 170) & (g > 135) & (b - r > 45)) < 7:
            return False
    return True


def in_calibration(image):
    """明晰梦进入校准后，1 号球由人形变为放射状。蓄满校准条时仍可能是人形。"""
    if not pc_layout(image) or not _key(image, 1207, 539):
        return False
    icon = image[480:530, 1182:1232, :3].min(axis=2)
    # 取左、上、右下三条白色射线，同时检查射线间的空隙，排除蓄力图标和白光。
    left = icon[18:23, 5:13].mean()
    top = icon[5:12, 21:24].mean()
    lower = icon[37:43, 36:42].mean()
    gaps = icon[13:19, 17:21].mean() + icon[30:36, 27:33].mean()
    return bool(min(left, top) > 170 and lower > 110 and left + top - gaps > 110)


def feral_charge(image):
    """超束条自左向右变紫。左端已点亮时才对右端作判断。"""
    if not pc_layout(image):
        return None
    b, g, r = image[622:642, 617:663, :3].astype(np.int16).transpose(2, 0, 1)
    purple = (b > 155) & (b - g > 45) & (r - g > 8)
    # 紫色攻击光柱会把槽下方的计数背景一起染紫。
    if purple[12:].mean() > 0.60:
        return None
    purple = purple[:11]
    if purple[:, :12].sum() < 22 or purple[:, 15:28].sum() < 20:
        return None
    return bool(purple[:, -9:].sum() >= 24)


def feral_drained(image):
    """超束条从右往左消耗，只剩左端时仍须继续普攻。"""
    if not pc_layout(image):
        return False
    b, g, r = image[622:633, 617:631, :3].astype(np.int16).transpose(2, 0, 1)
    return bool(np.count_nonzero((b > 155) & (b - g > 45) & (r - g > 8)) < 10)


def max_stacks(image):
    """校准弹计数上限是 30。只判定两位数中十位的 3 和个位的空心 0。"""
    if not pc_layout(image):
        return False
    b, g, r = image[622:631, 634:646, :3].astype(np.int16).transpose(2, 0, 1)
    ink = (b > 150) & (g > 145) & (b - r > 50)
    # 3 的右下竖笔、0 的右上竖笔，以及 0 内部的空白，排除 20/26/28 和满屏蓝光。
    return bool(
        20 <= ink.sum() <= 67
        and ink[:2, :5].sum() >= 3 and ink[4:6, 2:5].sum() >= 2
        and ink[6:8, 4].any() and ink[8, :5].sum() >= 2
        and ink[:2, 7:12].sum() >= 3 and ink[2:5, 10:12].sum() >= 2
        and ink[5:8, 6:8].sum() >= 2 and ink[8, 7:].sum() >= 2
        and ink[2:8, 8:10].sum() <= 1
    )


def loaded_rounds(image):
    """明晰梦主弹仓的六颗子弹，右边的小弹仓不参与判断。"""
    if not pc_layout(image):
        return None
    rounds = 0
    for x, y in ((640, 603), (620, 615), (660, 615), (620, 638), (660, 638), (640, 650)):
        b, g, r = image[y-3:y+4, x-3:x+4, :3].astype(np.int16).transpose(2, 0, 1)
        if np.count_nonzero((b > 165) & (g > 145) & (b - r > 65)) >= 25:
            rounds += 1
    if not rounds:
        # 最后一发位于正上方，射击后整个弹仓会随动画偏移数个像素。
        b, g, r = image[594:613, 631:650, :3].astype(np.int16).transpose(2, 0, 1)
        if np.count_nonzero((b > 165) & (g > 145) & (b - r > 65)) >= 25:
            return 1
    return rounds


def torch_state(image):
    """破渊执炬者的回响刻度和白球。固定的四个技能键不计入球数。"""
    if not pc_layout(image) or not _key(image, 1035, 547):
        return None
    marks = 0
    for x in (580, 643, 705):
        b, g, r = image[623:630, x-7:x+7, :3].astype(np.int16).transpose(2, 0, 1)
        if np.count_nonzero((r > 155) & (r - g > 60) & (r - b > 30)) < 40:
            break
        marks += 1
    stars = 0
    for x in _PC_SLOTS[:3]:
        star = image[452:466, x-5:x+5, :3].min(axis=2)
        if np.count_nonzero(star > 170) < 16:
            break
        stars += 1
    return marks, stars
