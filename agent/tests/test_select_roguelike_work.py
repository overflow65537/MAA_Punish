"""Tests for 宣叙妄响「携带作品」(action/basics/SelectRoguelikeWork.py)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import pytest

from action.basics import SelectRoguelikeWork as W
from action.basics.SelectRoguelikeWork import SelectRoguelikeWork

from test_support.fakes import FakeContext, FakeController, FakeTasker

TARGET = "佩利阿斯与梅丽桑德"
# 作品页格子（与截图一致：第 1 行 3 件、第 2 行 2 件，第 3 行为空）
SLOTS = {
    (369, 176): TARGET,
    (572, 176): "伦巴第人",
    (774, 176): "丙",
    (369, 360): "丁",
    (572, 360): "戊",
}
WORK_BUTTON = (790, 620, 111, 33)  # 难度页「选择作品」
USE_BOX = (974, 620, 53, 33)
DIFFICULTY_BOX = (51, 437, 61, 30)  # 任务设置里选的难度（精通）


@dataclass
class _Hit:
    box: tuple[int, int, int, int]
    text: str = ""

    @property
    def hit(self) -> bool:
        return True

    @property
    def best_result(self) -> Any:
        return self


class _Miss:
    hit = False


class _Controller(FakeController):
    def __init__(self, world: _World) -> None:
        super().__init__()
        self.world = world

    def post_click(self, x: int, y: int):
        self.world.click(x, y)
        return super().post_click(x, y)


class _World(FakeContext):
    """作品页 / 难度页的假场景。

    - 点作品格：右侧显示那件的名字；点空格子时右侧仍显示上一件（真机如此）。
    - 点「使用」：记下用了哪件；``auto_back`` 时游戏自动回难度页。
    - 从作品页回到难度页后，难度被重置成「入门」，要重新点一次。
    """

    def __init__(
        self,
        *,
        maxed: tuple[str, ...] = (),
        use_text: str = "使用",
        auto_back: bool = True,
        page_opens: bool = True,
    ) -> None:
        super().__init__()
        self.tasker = FakeTasker(controller=_Controller(self))
        self.maxed = set(maxed)
        self.use_text = use_text
        self.auto_back = auto_back
        self.page_opens = page_opens
        self.page = "difficulty"
        self.selected: str | None = None
        self.used: str | None = None
        self.difficulty = "精通"
        self.back_clicks = 0

    def click(self, x: int, y: int) -> None:
        bx, by, bw, bh = WORK_BUTTON
        ux, uy, uw, uh = USE_BOX
        dx, dy, dw, dh = DIFFICULTY_BOX
        if self.page == "difficulty" and bx <= x <= bx + bw and by <= y <= by + bh:
            if self.page_opens:
                self.page = "work"
            self.difficulty = "入门"
        elif self.page == "work" and (x, y) in SLOTS:
            self.selected = SLOTS[(x, y)]
        elif self.page == "work" and ux <= x <= ux + uw and uy <= y <= uy + uh:
            if self.use_text == "使用":
                self.used = self.selected
                if self.auto_back:
                    self.page = "difficulty"
        elif (x, y) == W.BACK_XY:
            self.back_clicks += 1
            self.page = "difficulty" if self.page == "work" else "outside"
        elif self.page == "difficulty" and dx <= x <= dx + dw and dy <= y <= dy + dh:
            self.difficulty = "精通"

    def run_recognition(self, entry: str, image: Any = None, pipeline_override: Any = None):
        self.recognition_calls.append({"entry": entry, "pipeline_override": pipeline_override})
        on_work = self.page == "work"
        if entry == W.PAGE_NODE:
            return _Hit((901, 281, 67, 24), "附加效果") if on_work else _Miss()
        if entry == W.DIFFICULTY_NODE:
            return _Hit((968, 617, 123, 38), "选定难度") if self.page == "difficulty" else _Miss()
        if entry == W.PICK_DIFFICULTY_NODE:
            return _Hit(DIFFICULTY_BOX) if self.page == "difficulty" else _Miss()
        if entry == W.NAME_NODE:
            return _Hit((958, 182, 219, 26), self.selected) if on_work and self.selected else _Miss()
        if entry == W.MAXED_NODE:
            ok = on_work and self.selected in self.maxed
            return _Hit((906, 451, 169, 18), "已满级，无法继续提升") if ok else _Miss()
        if entry == W.USE_NODE:
            return _Hit(USE_BOX, "使用") if on_work and self.use_text == "使用" else _Miss()
        return _Miss()


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(W, "_sleep", lambda context, seconds: None)
    monkeypatch.setattr(W, "PAGE_WAIT_S", 0.05)


def _run(world: _World, name: str = TARGET) -> bool:
    arg = type("Arg", (), {"custom_action_param": json.dumps({"name": name}), "box": WORK_BUTTON})()
    return SelectRoguelikeWork().run(world, arg).success


def test_uses_target_and_keeps_difficulty():
    world = _World()
    assert _run(world)
    assert world.used == TARGET
    assert world.page == "difficulty"
    assert world.difficulty == "精通"  # 游戏重置成入门后要重新点回来
    assert world.back_clicks == 0  # 点「使用」后游戏自动回难度页，不多退


def test_clicks_back_when_game_stays_on_work_page():
    world = _World(auto_back=False)
    assert _run(world)
    assert world.used == TARGET
    assert world.page == "difficulty"
    assert world.back_clicks == 1


@pytest.mark.parametrize(
    ("maxed", "expected"),
    [
        ((TARGET,), "伦巴第人"),  # 满级 → 下一件
        ((TARGET, "伦巴第人", "丙"), "丁"),  # 跳过连续满级的
        ((TARGET, "丙"), "伦巴第人"),
        (("丙", "丁", "戊", TARGET, "伦巴第人"), TARGET),  # 全都满级 → 还用目标
        (("伦巴第人",), TARGET),  # 别的满级不影响
    ],
)
def test_maxed_target_switches_to_next(maxed, expected):
    world = _World(maxed=maxed)
    assert _run(world)
    assert world.used == expected
    assert world.page == "difficulty"
    assert world.difficulty == "精通"


def test_wraps_around_to_earlier_work(monkeypatch):
    # 目标放在最后一格，后面没有作品了：回头用前面第一件没满级的
    monkeypatch.setitem(SLOTS, (572, 360), TARGET)
    monkeypatch.setitem(SLOTS, (369, 176), "甲")
    world = _World(maxed=(TARGET,))
    assert _run(world)
    assert world.used == "甲"


def test_already_in_use_does_not_click_use():
    world = _World(use_text="卸下", auto_back=False)
    assert _run(world)
    assert world.used is None
    assert world.page == "difficulty"
    assert world.difficulty == "精通"


def test_missing_work_continues_without_it():
    world = _World()
    assert _run(world, "不存在的作品")
    assert world.used is None
    assert world.page == "difficulty"
    assert world.difficulty == "精通"


def test_empty_name_does_nothing():
    world = _World()
    assert _run(world, "")
    assert world.tasker.controller.clicks == []


def test_page_not_opened_still_returns_success():
    world = _World(page_opens=False)
    assert _run(world)
    assert world.used is None
    assert world.page == "difficulty"
    assert world.back_clicks == 0
