"""P3 界面层：RolePicker 的翻页 / 找卡 / 点卡 / 确认选中。"""

from __future__ import annotations

import pytest

import random as module_random

from action.basics.selection.pick_role import (
    MASTERY_UNFINISHED,
    MASTERY_LABEL_NODE,
    MATRIX_CLICKS,
    MATRIX_SELECT_POLLS,
    MAX_POWER,
    TAB_CLICKS,
    TAB_POLLS,
    TAB_UNSELECTED_SCORE,
    WEIGHT_PER_ATTRIBUTE,
    WEIGHT_PER_GENERATION,
    WEIGHT_PICK,
    PickRequest,
    PickResult,
    RolePicker,
    xywh,
)

from test_support.fakes import (
    FakeBestResult,
    FakeContext,
    FakeRecognitionResult,
)

ROLES = {
    "露西亚·逆冕": {
        "name": "逆冕",
        "template": ["t/逆冕.png"],
        "metadata": {"ice": 100, "generation": 1},
    },
    "里·超刻": {
        "name": "超刻",
        "template": ["t/超刻.png"],
        "metadata": {"fire": 100, "generation": 2},
    },
    "赛琳娜·希声": {
        "name": "希声",
        "template": ["t/希声.png"],
        "metadata": {"ice": 100, "generation": 3},
    },
}

MATRIX_ROLES = {
    "里·超刻": {
        "name": "超刻",
        "template": ["人物索引/里/超刻/矩阵_超刻.png"],
        "metadata": {"fire": 100},
    },
    "露西亚·逆冕": {
        "name": "逆冕",
        "template": ["人物索引/露西亚/逆冕/矩阵_逆冕.png"],
        "metadata": {"ice": 100},
    },
}

OWNED = (100, 200, 60, 80)
TRIAL = (100, 100, 60, 80)
OTHER = (100, 400, 60, 80)
BOTTOM = (100, 600, 60, 80)


def _result(boxes) -> FakeRecognitionResult:
    if not boxes:
        return FakeRecognitionResult(hit=False)
    return FakeRecognitionResult(
        hit=True, best_result=boxes[0], filtered_results=list(boxes)
    )


class _PickContext(FakeContext):
    """按 entry + 覆盖参数返回脚本化结果的 Context。"""

    def __init__(
        self,
        cards: list[dict],
        *,
        pages: list[list[dict]] | None = None,
        detail_texts: list[str] | None = None,
        tab_box: tuple[int, int, int, int] | None = None,
        tab_boxes: dict[str, tuple[int, int, int, int]] | None = None,
    ) -> None:
        super().__init__()
        self.cards = cards
        self.pages = pages
        self._page_index = 0
        self.detail_texts = detail_texts or []
        self.tab_box = tab_box
        self.tab_boxes = tab_boxes or {}
        self.recognition_calls: list[str] = []
        self._power_card: dict | None = None
        self._mastery_card: dict | None = None
        self.mastery_number_overrides: list[dict] = []
        # 矩阵选中框：按顺序返回；用完（或没给）一律算选中
        self.selected_seq: list[bool] = []
        self.selected_rois: list[list[int]] = []
        # tab 确认：按顺序返回「还没切过去」；用完（或没给）一律算切过去了
        self.tab_unselected_seq: list[bool] = []
        self.tab_thresholds: list[float] = []

    def _current_cards(self) -> list[dict]:
        if self.pages is None:
            return self.cards
        return self.pages[min(self._page_index, len(self.pages) - 1)]

    def run_action(self, entry, pipeline_override=None):
        if self.pages is not None:
            if entry == "滑动_选人":
                self._page_index += 1
            elif entry == "反向滑动_选人":
                self._page_index = max(0, self._page_index - 1)
        return super().run_action(entry, pipeline_override)

    def run_recognition(self, entry, image=None, pipeline_override=None):
        self.recognition_calls.append(entry)
        cards = self._current_cards()
        if entry == "矩阵选中框":
            self.selected_rois.append(
                list(pipeline_override["矩阵选中框"]["recognition"]["param"]["roi"])
            )
            hit = self.selected_seq.pop(0) if self.selected_seq else True
            return _result([FakeBestResult(box=(0, 0, 1, 1))] if hit else [])
        if entry == "识别角色":
            template = pipeline_override["识别角色"]["recognition"]["param"]["template"]
            wanted = set(template) if isinstance(template, (list, tuple)) else {template}
            hits = [c for c in cards if wanted & set(c["template"])]
            # loose=True 的卡只出现在 all_results（框架 0.5 收集线以上、节点阈值以下）
            solid = [
                FakeBestResult(box=c["box"], score=c.get("score", 0.9))
                for c in hits
                if not c.get("loose")
            ]
            loose = [
                FakeBestResult(box=c["box"], score=c.get("score", 0.6))
                for c in hits
                if c.get("loose")
            ]
            result = _result(solid)
            result.all_results = solid + loose
            return result
        if entry == "识别试用角色":
            roi = tuple(pipeline_override["识别试用角色"]["recognition"]["param"]["roi"])
            hit = any(c["trial"] and tuple(c["box"]) == roi for c in cards)
            return _result([FakeBestResult(box=(0, 0, 1, 1))] if hit else [])
        if entry == "识别战斗参数":
            # ROI 是卡片框放宽后的区域，左上角仍对齐卡片
            roi = tuple(pipeline_override["识别战斗参数"]["recognition"]["param"]["roi"])
            for card in cards:
                if tuple(card["box"])[:2] == roi[:2] and card.get("power") is not None:
                    self._power_card = card
                    return _result(
                        [FakeBestResult(box=card["box"], text="战斗参数")]
                    )
            return _result([])
        if entry == "识别战力":
            card = self._power_card
            if card and card.get("power") is not None:
                return _result(
                    [FakeBestResult(box=card["box"], text=str(card["power"]))]
                )
            return _result([])
        if entry == "识别精通标签":
            roi = tuple(pipeline_override["识别精通标签"]["recognition"]["param"]["roi"])
            for card in cards:
                if tuple(card["box"])[:2] == roi[:2]:
                    self._mastery_card = card
                    return _result([FakeBestResult(box=card["box"], text="精通等级")])
            return _result([])
        if entry == "识别精通数字":
            self.mastery_number_overrides.append(pipeline_override or {})
            label_override = (pipeline_override or {}).get(MASTERY_LABEL_NODE, {})
            roi = label_override.get("recognition", {}).get("param", {}).get("roi")
            card = next(
                (
                    c
                    for c in self._current_cards()
                    if roi is not None and tuple(c["box"])[:2] == tuple(roi)[:2]
                ),
                None,
            )
            if card and card.get("mastery_unfinished"):
                return _result([FakeBestResult(box=(0, 0, 1, 1), text="3")])
            return _result([])
        if entry == "识别详情面板":
            return _result(
                [FakeBestResult(box=(0, 0, 1, 1), text=text) for text in self.detail_texts]
            )
        if entry.startswith("打开"):
            if pipeline_override:  # 点完 tab 的确认：True = 标签还是未选中的样子
                self.tab_thresholds.append(
                    pipeline_override[entry]["recognition"]["param"]["threshold"]
                )
                still = self.tab_unselected_seq.pop(0) if self.tab_unselected_seq else False
                return _result([FakeBestResult(box=(0, 0, 1, 1))] if still else [])
            box = self.tab_boxes.get(entry, self.tab_box)
            if box:
                return _result([FakeBestResult(box=box)])
        return _result([])


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    """切 tab / 点卡里的 sleep 只是节奏控制，测试里换成空实现省时间。"""
    import action.basics.selection.pick_role as module

    class _Time:
        @staticmethod
        def sleep(_seconds):
            return None

    monkeypatch.setattr(module, "time", _Time)


def _card(name, box, *, trial=False, **extra):
    card = {
        "name": name,
        "box": box,
        "template": ROLES[name]["template"],
        "trial": trial,
    }
    card.update(extra)
    return card


class TestXywh:
    def test_tuple_and_object(self):
        assert xywh((1, 2, 3, 4)) == (1, 2, 3, 4)

        class Rect:
            x, y, w, h = 5, 6, 7, 8

        assert xywh(Rect()) == (5, 6, 7, 8)


class TestPickByName:
    def test_picks_owned_card(self):
        context = _PickContext(
            [_card("露西亚·逆冕", TRIAL, trial=True), _card("露西亚·逆冕", OWNED)],
            detail_texts=["逆冕"],
        )

        result = RolePicker(context, ROLES).pick(
            PickRequest("露西亚·逆冕", max_pages=1)
        )

        assert result.ok is True
        assert context.tasker.controller.clicks == [(130, 240)]

    def test_trial_target_clicks_trial_card(self):
        context = _PickContext(
            [_card("露西亚·逆冕", TRIAL, trial=True), _card("露西亚·逆冕", OWNED)],
            detail_texts=["逆冕"],
        )

        result = RolePicker(context, ROLES).pick(
            PickRequest("露西亚·逆冕[试用]", max_pages=1)
        )

        assert result.ok is True
        assert context.tasker.controller.clicks == [(130, 140)]

    def test_allow_trial_false_refuses_trial_only(self):
        context = _PickContext(
            [_card("露西亚·逆冕", TRIAL, trial=True)], detail_texts=["逆冕"]
        )

        result = RolePicker(context, ROLES).pick(
            PickRequest("露西亚·逆冕", allow_trial=False, max_pages=1)
        )

        assert result.ok is False
        assert context.tasker.controller.clicks == []

    def test_click_without_confirmation_still_fails(self):
        """点下去但右侧详情没变 → 不能算成功（编入按钮常驻，不是信号）。"""
        context = _PickContext(
            [_card("露西亚·逆冕", OWNED)], detail_texts=["别人"]
        )

        result = RolePicker(context, ROLES).pick(
            PickRequest("露西亚·逆冕", max_pages=1)
        )

        assert result.ok is False
        # 失败后会回顶再搜一轮，所以点了两次
        assert context.tasker.controller.clicks == [(130, 240), (130, 240)]

    def test_unknown_role_fails_without_swiping(self):
        context = _PickContext([])

        result = RolePicker(context, ROLES).pick(PickRequest("不存在", max_pages=3))

        assert result.ok is False
        assert context.actions == []


class TestPaging:
    def test_swipes_until_max_pages(self):
        # 每页内容都在变（有变化），没到底也不能超过 max_pages。
        context = _PickContext(
            [],
            pages=[
                [_card("里·超刻", OTHER)],
                [_card("赛琳娜·希声", OTHER)],
            ],
        )

        RolePicker(context, ROLES).pick(PickRequest("露西亚·逆冕", max_pages=2))

        # 两轮各翻 2 页；轮间回顶 2 次
        assert context.actions.count("滑动_选人") == 4
        assert context.actions.count("反向滑动_选人") == 2

    def test_stops_when_page_does_not_change(self):
        context = _PickContext([_card("里·超刻", OTHER)])

        RolePicker(context, ROLES).pick(PickRequest("露西亚·逆冕", max_pages=5))

        # 第 2 页和第 1 页一样就到底了，不翻满 max_pages；每轮回顶一次。
        assert context.actions.count("滑动_选人") == 2
        assert context.actions.count("反向滑动_选人") == 1

    def test_stops_after_two_empty_pages(self):
        context = _PickContext([])

        RolePicker(context, ROLES).pick(PickRequest("露西亚·逆冕", max_pages=5))

        assert context.actions.count("滑动_选人") == 2
        assert context.actions.count("反向滑动_选人") == 1

    def test_different_names_at_same_box_are_not_bottom(self):
        """卡框位置相同但角色不同 = 换页了，不能只看框就误判到底。"""
        context = _PickContext(
            [],
            pages=[
                [_card("里·超刻", OWNED)],
                [_card("赛琳娜·希声", OWNED)],
            ],
        )

        RolePicker(context, ROLES).pick(PickRequest("露西亚·逆冕", max_pages=5))

        assert context.actions.count("滑动_选人") == 4
        assert context.actions.count("反向滑动_选人") == 2

    def test_finds_target_on_later_page(self):
        context = _PickContext(
            [],
            pages=[
                [_card("里·超刻", OTHER)],
                [_card("露西亚·逆冕", OWNED)],
            ],
            detail_texts=["逆冕"],
        )

        result = RolePicker(context, ROLES).pick(
            PickRequest("露西亚·逆冕", max_pages=5)
        )

        assert result.ok is True
        assert context.actions.count("滑动_选人") == 1
        assert context.tasker.controller.clicks == [(130, 240)]

    def test_stops_immediately_when_target_cage_is_zero(self, monkeypatch):
        """目标卡看到了但次数为 0：直接失败，不再翻页/回顶。"""
        from action.basics.selection.cage_bar import CageReading
        import action.basics.selection.pick_role as module

        monkeypatch.setattr(
            module,
            "measure_cage",
            lambda image, box: CageReading(count=0, blue=0, track=243),
        )
        context = _PickContext([_card("露西亚·逆冕", OWNED)], detail_texts=["逆冕"])

        result = RolePicker(context, ROLES).pick(
            PickRequest("露西亚·逆冕", max_pages=16, cage=True)
        )

        assert result.ok is False
        assert result.observed == {"露西亚·逆冕": 0}
        assert context.actions == []
        assert context.tasker.controller.clicks == []

    def test_stopping_signal_aborts(self):
        context = _PickContext([])
        context.tasker.stopping = True

        result = RolePicker(context, ROLES).pick(PickRequest("露西亚·逆冕"))

        assert result.ok is False
        assert context.actions == []


class TestMaxPower:
    def test_picks_highest_power_on_page(self):
        context = _PickContext(
            [
                _card("露西亚·逆冕", OWNED, power=5000),
                _card("里·超刻", OTHER, power=7000),
            ],
            detail_texts=["超刻"],
        )

        result = RolePicker(context, ROLES).pick(
            PickRequest(MAX_POWER, max_pages=1)
        )

        assert result.ok is True
        assert result.name == "里·超刻"
        assert context.tasker.controller.clicks == [(130, 440)]

    def test_ignores_cards_without_power(self):
        context = _PickContext(
            [
                _card("露西亚·逆冕", OWNED, power=5000),
                _card("里·超刻", OTHER),
            ],
            detail_texts=["逆冕"],
        )

        result = RolePicker(context, ROLES).pick(
            PickRequest(MAX_POWER, max_pages=1)
        )

        assert result.ok is True
        assert result.name == "露西亚·逆冕"

    def test_no_recognized_card_returns_false(self):
        context = _PickContext([])

        result = RolePicker(context, ROLES).pick(
            PickRequest(MAX_POWER, max_pages=1)
        )

        assert result.ok is False


class _ScoredContext(_PickContext):
    """同一张卡被多个角色模板命中时按给定分数返回（验证"留分最高的"）。"""

    def __init__(self, cards, scores, **kwargs):
        super().__init__(cards, **kwargs)
        self.scores = scores

    def run_recognition(self, entry, image=None, pipeline_override=None):
        if entry != "识别角色":
            return super().run_recognition(entry, image, pipeline_override)
        template = pipeline_override["识别角色"]["recognition"]["param"]["template"]
        wanted = set(template) if isinstance(template, (list, tuple)) else {template}
        hits = [c for c in self.cards if wanted & set(c["template"])]
        if not hits:
            return _result([])
        box = hits[0]["box"]
        best = FakeBestResult(box=box, score=self.scores.get(hits[0]["name"], 0.0))
        return FakeRecognitionResult(hit=True, best_result=best, filtered_results=[best])


class TestWeightPick:
    """肉鸽选人：先按角色权重（代数）挑人，同一角色多张卡时再比战力。"""

    def test_generation_beats_power(self):
        """代数高的角色胜出，哪怕它的战力低得多（超刻 1794 对 艾拉 5606 的场景）。"""
        context = _PickContext(
            [
                _card("赛琳娜·希声", OWNED, power=1794),
                _card("露西亚·逆冕", OTHER, power=5606),
            ],
            detail_texts=["希声"],
        )

        result = RolePicker(context, ROLES).pick(PickRequest(WEIGHT_PICK, max_pages=1))

        assert result.ok is True
        assert result.name == "赛琳娜·希声"
        assert context.tasker.controller.clicks == [(130, 240)]

    def test_same_generation_picks_higher_power(self):
        roles = {
            "露西亚·逆冕": {**ROLES["露西亚·逆冕"], "metadata": {"generation": 1}},
            "里·超刻": {**ROLES["里·超刻"], "metadata": {"generation": 1}},
        }
        context = _PickContext(
            [
                _card("露西亚·逆冕", OWNED, power=4000),
                _card("里·超刻", OTHER, power=6000),
            ],
            detail_texts=["超刻"],
        )

        result = RolePicker(context, roles).pick(PickRequest(WEIGHT_PICK, max_pages=1))

        assert result.ok is True
        assert result.name == "里·超刻"
        assert context.tasker.controller.clicks == [(130, 440)]

    def test_same_character_uses_higher_power_card(self):
        """同一角色出现本体 / 试用两张卡时，点战力最高的那张。"""
        context = _PickContext(
            [
                _card("里·超刻", TRIAL, trial=True, power=1794),
                _card("里·超刻", OWNED, power=2600),
            ],
            detail_texts=["超刻"],
        )

        result = RolePicker(context, ROLES).pick(PickRequest(WEIGHT_PICK, max_pages=1))

        assert result.ok is True
        assert result.name == "里·超刻"
        assert context.tasker.controller.clicks == [(130, 240)]

    def test_weight_is_generation_only(self):
        picker = RolePicker(_PickContext([]), ROLES)

        assert picker._role_weight("里·超刻") == 2 * WEIGHT_PER_GENERATION
        assert picker._role_weight("露西亚·逆冕", "ice") == (
            WEIGHT_PER_GENERATION + 100 * WEIGHT_PER_ATTRIBUTE
        )
        assert picker._role_weight("查无此人") == 0

    def test_page_cards_keeps_best_score_per_box(self):
        """同一张卡被两个模板命中（0.88 / 0.60）时留分高的，别让误配决定选谁。"""
        context = _ScoredContext(
            [
                _card("里·超刻", OWNED),
                _card("赛琳娜·希声", OWNED),
            ],
            scores={"里·超刻": 0.88, "赛琳娜·希声": 0.60},
        )

        cards = RolePicker(context, ROLES)._page_cards(None)

        assert [role for role, _box in cards] == ["里·超刻"]

    def test_no_recognized_card_returns_false(self):
        context = _PickContext([])

        result = RolePicker(context, ROLES).pick(PickRequest(WEIGHT_PICK, max_pages=1))

        assert result.ok is False


class TestMastery:
    def test_picks_first_unfinished(self):
        context = _PickContext(
            [
                _card("露西亚·逆冕", OWNED, mastery_unfinished=True),
                _card("里·超刻", OTHER, mastery_unfinished=True),
            ],
            detail_texts=["逆冕"],
        )

        result = RolePicker(context, ROLES).pick(
            PickRequest(MASTERY_UNFINISHED, max_pages=1)
        )

        assert result.ok is True
        assert result.name == "露西亚·逆冕"
        assert context.tasker.controller.clicks == [(130, 240)]

    def test_skips_finished_character(self):
        context = _PickContext(
            [
                _card("露西亚·逆冕", OWNED),
                _card("里·超刻", OTHER, mastery_unfinished=True),
            ],
            detail_texts=["超刻"],
        )

        result = RolePicker(context, ROLES).pick(
            PickRequest(MASTERY_UNFINISHED, max_pages=1)
        )

        assert result.name == "里·超刻"

    def test_mastery_is_one_and_call_with_label_roi_override(self):
        """整段精通判定只调一次 And；Python 只覆盖标签子节点的卡片 ROI。"""
        context = _PickContext(
            [_card("露西亚·逆冕", OWNED, mastery_unfinished=True)],
            detail_texts=["逆冕"],
        )

        result = RolePicker(context, ROLES).pick(
            PickRequest(MASTERY_UNFINISHED, max_pages=1)
        )

        assert result.ok is True
        override = context.mastery_number_overrides[-1]
        assert set(override) == {MASTERY_LABEL_NODE}
        roi = override[MASTERY_LABEL_NODE]["recognition"]["param"]["roi"]
        lx, ly, lw, lh = OWNED
        assert roi == (lx, ly, lw + 200, lh + 60)
        assert context.recognition_calls.count("识别精通数字") == 1


class TestElementTab:
    def test_unknown_element_is_ignored(self):
        context = _PickContext([_card("露西亚·逆冕", OWNED)], detail_texts=["逆冕"])

        result = RolePicker(context, ROLES).pick(
            PickRequest("露西亚·逆冕", element="wind", max_pages=1)
        )

        assert result.ok is True

    def test_forces_a_real_switch_before_target_tab(self):
        """目标 tab 本来就是选中态时，只点一次不会重置列表；先切到别的属性再切回来（#186）。"""
        context = _PickContext(
            [_card("露西亚·逆冕", OWNED)],
            detail_texts=["逆冕"],
            tab_boxes={
                "打开物理属性": (10, 300, 40, 40),
                "打开冰属性": (10, 360, 40, 40),
            },
        )

        result = RolePicker(context, ROLES).pick(
            PickRequest("露西亚·逆冕", element="ice", max_pages=1)
        )

        assert result.ok is True
        assert context.tasker.controller.clicks[:2] == [(30, 320), (30, 380)]
        assert context.tasker.controller.clicks[-1] == (130, 240)

    def test_no_other_tab_falls_back_to_single_click(self):
        """别家 tab 认不出来时不能卡住：退化成只点目标 tab。"""
        context = _PickContext(
            [_card("露西亚·逆冕", OWNED)],
            detail_texts=["逆冕"],
            tab_boxes={"打开冰属性": (10, 360, 40, 40)},
        )

        result = RolePicker(context, ROLES).pick(
            PickRequest("露西亚·逆冕", element="ice", max_pages=1)
        )

        assert result.ok is True
        assert context.tasker.controller.clicks[0] == (30, 380)

    def test_waits_until_tab_template_stops_matching(self):
        """点完 tab 持续匹配标签模板，不再匹配才算切过去；期间不多点。"""
        context = _PickContext([], tab_boxes={"打开冰属性": (10, 360, 40, 40)})
        context.tab_unselected_seq = [True, True, False]

        assert RolePicker(context, ROLES)._click_tab("ice") is True
        assert context.tasker.controller.clicks == [(30, 380)]
        assert context.tab_thresholds == [TAB_UNSELECTED_SCORE] * 3

    def test_tab_click_without_effect_is_clicked_again(self):
        context = _PickContext([], tab_boxes={"打开冰属性": (10, 360, 40, 40)})
        context.tab_unselected_seq = [True] * TAB_POLLS + [False]

        assert RolePicker(context, ROLES)._click_tab("ice") is True
        assert context.tasker.controller.clicks == [(30, 380)] * 2

    def test_tab_never_switches_reports_failure(self):
        context = _PickContext([], tab_boxes={"打开冰属性": (10, 360, 40, 40)})
        context.tab_unselected_seq = [True] * (TAB_CLICKS * TAB_POLLS)

        assert RolePicker(context, ROLES)._click_tab("ice") is False
        assert context.tasker.controller.clicks == [(30, 380)] * TAB_CLICKS

    def test_missing_tab_does_not_block(self):
        context = _PickContext([_card("露西亚·逆冕", OWNED)], detail_texts=["逆冕"])

        result = RolePicker(context, ROLES).pick(
            PickRequest("露西亚·逆冕", element="ice", max_pages=1)
        )

        assert result.ok is True


class TestSettle:
    def test_waits_for_stable_frame(self):
        """切 tab/翻页后第一帧可能是上一屏残留：要等到连续两帧一样再用。"""
        import numpy as np

        blank = np.zeros((8, 8, 3), dtype=np.uint8)
        cards = np.full((8, 8, 3), 200, dtype=np.uint8)
        context = _PickContext([])
        context.tasker.controller.image_seq = [blank, cards, cards]

        frame = RolePicker(context, ROLES)._wait_settled()

        assert np.array_equal(frame, cards)

    def test_identical_frames_are_same(self):
        import numpy as np

        image = np.zeros((8, 8, 3), dtype=np.uint8)

        assert RolePicker._same_image(image, image.copy()) is True
        assert RolePicker._same_image(image, np.full((8, 8, 3), 90, dtype=np.uint8)) is False
        assert RolePicker._same_image(image, None) is False
        assert RolePicker._same_image(b"a", b"a") is True
        assert RolePicker._same_image(b"a", b"b") is False


class TestPowerDirection:
    """战力判向（#186）：页底卡战力跟目标比大小，判断目标在下面还是上面。"""

    def _picker(self, cards, target_power):
        context = _PickContext(cards)
        picker = RolePicker(context, ROLES)
        picker._hints_left = 8
        return picker, context, PickRequest("露西亚·逆冕", element="ice", power=target_power)

    def test_target_is_below(self):
        picker, _, request = self._picker(
            [_card("赛琳娜·希声", (100, 100, 60, 80), power=7000)], 6000
        )

        assert picker._direction_hint(None, request) == "down"

    def test_target_is_above(self):
        picker, _, request = self._picker(
            [_card("赛琳娜·希声", (100, 100, 60, 80), power=5000)], 6000
        )

        assert picker._direction_hint(None, request) == "up"

    def test_same_power_tier_is_ambiguous(self):
        picker, _, request = self._picker(
            [_card("赛琳娜·希声", (100, 100, 60, 80), power=6040)], 6000
        )

        assert picker._direction_hint(None, request) is None

    def test_without_cached_power_does_nothing(self):
        picker, _, request = self._picker(
            [_card("赛琳娜·希声", (100, 100, 60, 80), power=5000)], None
        )

        assert picker._direction_hint(None, request) is None

    def test_uses_bottom_card_ignoring_floated_top(self):
        """已编入的角色会浮到最上面，战力乱序；只信最下面那张。"""
        picker, _, request = self._picker(
            [
                _card("露西亚·逆冕", (100, 100, 60, 80), power=9999),  # 浮顶
                _card("赛琳娜·希声", (100, 300, 60, 80), power=5000),  # 页底
            ],
            6000,
        )

        assert picker._direction_hint(None, request) == "up"

    def test_budget_limits_how_many_times_it_asks(self):
        picker, _, request = self._picker(
            [_card("赛琳娜·希声", (100, 100, 60, 80), power=7000)], 6000
        )
        picker._hints_left = 1

        assert picker._direction_hint(None, request) == "down"
        assert picker._direction_hint(None, request) is None  # 预算用完就不再识别


class TestOvershoot:
    def test_goes_back_one_page_when_hint_says_up(self, monkeypatch):
        context = _PickContext(
            [],
            pages=[
                [_card("里·超刻", OWNED)],
                [_card("赛琳娜·希声", OWNED)],
            ],
        )
        picker = RolePicker(context, ROLES)
        hints = iter(["down", "up"])
        monkeypatch.setattr(
            picker, "_direction_hint", lambda image, request: next(hints, None)
        )
        backs: list[int] = []
        monkeypatch.setattr(picker, "_swipe_page_back", lambda: backs.append(1))

        picker._search_pages(PickRequest("露西亚·逆冕", max_pages=3, power=6000))

        assert backs == [1]


class TestRetryRound:
    def test_second_round_goes_back_to_top(self, monkeypatch):
        """第一轮没找到 → 回顶（按本轮下滑页数）再搜一轮。"""
        context = _PickContext([])
        picker = RolePicker(context, ROLES)
        rounds = []

        def _search(request):
            rounds.append(1)
            if len(rounds) == 1:
                return None, 3
            return PickResult(True, request.target), 0

        backs: list[int] = []
        monkeypatch.setattr(picker, "_search_pages", _search)
        monkeypatch.setattr(picker, "_back_to_top", lambda n: backs.append(n))

        result = picker.pick(PickRequest("露西亚·逆冕", max_pages=3))

        assert result.ok is True
        assert len(rounds) == 2
        assert backs == [3]

    def test_max_power_does_not_retry(self, monkeypatch):
        context = _PickContext([])
        picker = RolePicker(context, ROLES)
        rounds = []

        monkeypatch.setattr(
            picker,
            "_search_pages",
            lambda request: (rounds.append(1), (None, 0))[1],
        )

        result = picker.pick(PickRequest("@max_power", max_pages=3))

        assert result.ok is False
        assert len(rounds) == 1

    def test_weight_does_not_retry(self, monkeypatch):
        context = _PickContext([])
        picker = RolePicker(context, ROLES)
        rounds = []

        monkeypatch.setattr(
            picker,
            "_search_pages",
            lambda request: (rounds.append(1), (None, 0))[1],
        )

        result = picker.pick(PickRequest(WEIGHT_PICK, max_pages=3))

        assert result.ok is False
        assert len(rounds) == 1

    def test_mastery_unfinished_does_not_retry(self, monkeypatch):
        """扫全表挑一张：第二轮必然是同一份列表，只跑一轮。"""
        context = _PickContext([])
        picker = RolePicker(context, ROLES)
        rounds = []

        monkeypatch.setattr(
            picker,
            "_search_pages",
            lambda request: (rounds.append(1), (None, 0))[1],
        )

        result = picker.pick(PickRequest(MASTERY_UNFINISHED, max_pages=5))

        assert result.ok is False
        assert len(rounds) == 1


class TestRequestValidation:
    def test_empty_target_rejected(self):
        context = _PickContext([])

        assert RolePicker(context, ROLES).pick(PickRequest("")).ok is False


class _PhantomContext(_PickContext):
    """模拟框架行为：没命中时 box=null，但 all_results 里还挂着低分候选。"""

    def __init__(self, cards, *, phantom_box, detail_texts=None):
        super().__init__(cards, detail_texts=detail_texts or [])
        self.phantom_box = phantom_box

    def run_recognition(self, entry, image=None, pipeline_override=None):
        if entry == "识别角色":
            template = pipeline_override["识别角色"]["recognition"]["param"]["template"]
            real = [c for c in self.cards if c["template"] == template]
            if real:
                return super().run_recognition(entry, image, pipeline_override)
            # 没命中：hit=False，但候选里有框
            return FakeRecognitionResult(
                hit=False,
                best_result=None,
                filtered_results=[FakeBestResult(box=self.phantom_box)],
            )
        return super().run_recognition(entry, image, pipeline_override)


class TestNoPhantomHits:
    def test_power_mode_ignores_unmatched_roles(self):
        """没命中的角色不能贡献卡框，否则会点到空位、还会认错名字。"""
        context = _PhantomContext(
            [_card("露西亚·逆冕", OWNED, power=5000)],
            phantom_box=(81, 127, 82, 82),
            detail_texts=["逆冕"],
        )

        result = RolePicker(context, ROLES).pick(PickRequest(MAX_POWER, max_pages=1))

        assert result.ok is True
        assert result.name == "露西亚·逆冕"
        assert context.tasker.controller.clicks == [(130, 240)]


class _BelowThresholdContext(_PickContext):
    """复现 2026-12-07 真机现象：角色只在一处过阈值，0.5~阈值 的候选挂在 all_results。

    框架的 ``all_results`` 门槛是写死的 0.5（与节点 threshold 无关），所以一旦某角色
    在页面任何一处过阈值，它在别人卡上 0.5~阈值 的候选也会被挂出来——按 all_results
    取卡位就会张冠李戴。
    """

    def __init__(self, cards, *, phantom_boxes, phantom_score=0.592, **kwargs):
        super().__init__(cards, **kwargs)
        # 模板路径 → 只存在于 all_results 的假卡框（分数取真机实测的 0.592）
        self.phantom_boxes = phantom_boxes
        self.phantom_score = phantom_score

    def run_recognition(self, entry, image=None, pipeline_override=None):
        if entry != "识别角色":
            return super().run_recognition(entry, image, pipeline_override)
        template = pipeline_override["识别角色"]["recognition"]["param"]["template"]
        wanted = set(template) if isinstance(template, (list, tuple)) else {template}
        real = super().run_recognition(entry, image, pipeline_override)
        phantoms = [
            FakeBestResult(box=box, score=self.phantom_score)
            for tpl, boxes in self.phantom_boxes.items()
            if tpl in wanted
            for box in boxes
        ]
        if real.hit and phantoms:
            real.all_results = list(real.filtered_results) + phantoms
        return real


class TestBelowThresholdCandidates:
    """低于节点阈值的候选不能当卡（否则会点到别人的卡）。"""

    def test_hits_ignore_all_results_candidates(self):
        picker = RolePicker(
            _BelowThresholdContext([], phantom_boxes={"t/逆冕.png": [(9, 9, 60, 80)]}),
            ROLES,
        )
        reco = FakeRecognitionResult(
            hit=True,
            best_result=FakeBestResult(box=(1, 2, 3, 4)),
            filtered_results=[FakeBestResult(box=(1, 2, 3, 4))],
            all_results=[
                FakeBestResult(box=(1, 2, 3, 4)),
                FakeBestResult(box=(9, 9, 60, 80)),
            ],
        )

        assert picker._hits(reco) == [(1, 2, 3, 4)]

    def test_weight_pick_does_not_click_below_threshold_card(self):
        """希声权重最高，真命中在 (100,400)；逆冕的卡 (100,600) 只是它的 0.592 候选。"""
        context = _BelowThresholdContext(
            [
                _card("里·超刻", OWNED),
                _card("赛琳娜·希声", OTHER),
                _card("露西亚·逆冕", BOTTOM, power=9999),
            ],
            phantom_boxes={"t/希声.png": [BOTTOM]},
            detail_texts=["希声"],
        )

        result = RolePicker(context, ROLES).pick(PickRequest(WEIGHT_PICK, max_pages=1))

        assert result.ok is True
        assert result.name == "赛琳娜·希声"
        # 只能点希声真正过阈值的框，不能顺着 0.592 候选点到逆冕的卡 (130,640)
        assert context.tasker.controller.clicks == [(130, 440)]


class TestMatrixMode:
    """矩阵循生右侧没有角色详情面板：身份用卡面识别结果，点中即选中。"""

    MATRIX_ROLES = {
        "里·超刻": {
            "name": "超刻",
            "template": ["人物索引/里/超刻/矩阵_超刻.png"],
            "metadata": {"fire": 100},
        }
    }

    def test_click_without_detail_panel_is_success(self):
        card = {
            "name": "里·超刻",
            "box": OWNED,
            "template": ["人物索引/里/超刻/矩阵_超刻.png"],
            "mastery_unfinished": True,
            "trial": False,
        }
        context = _PickContext([card], detail_texts=[])

        result = RolePicker(context, self.MATRIX_ROLES).pick(
            PickRequest(MASTERY_UNFINISHED, max_pages=1, matrix=True)
        )

        assert result.ok is True
        # 身份来自卡面识别（0.99 那份），不再因为读不到详情面板而退化成空名字
        assert result.name == "里·超刻"
        assert context.tasker.controller.clicks == [(130, 240)]

    def test_mastery_click_waits_for_selected_frame(self):
        card = {
            "name": "里·超刻",
            "box": OWNED,
            "template": ["人物索引/里/超刻/矩阵_超刻.png"],
            "mastery_unfinished": True,
            "trial": False,
        }
        context = _PickContext([card], detail_texts=[])
        context.selected_seq = [False, True]

        result = RolePicker(context, self.MATRIX_ROLES).pick(
            PickRequest(MASTERY_UNFINISHED, max_pages=1, matrix=True)
        )

        assert result.ok is True
        assert result.name == "里·超刻"
        assert context.tasker.controller.clicks == [(130, 240)]

    def test_trial_card_keeps_trial_suffix(self):
        card = {
            "name": "里·超刻",
            "box": OWNED,
            "template": ["人物索引/里/超刻/矩阵_超刻.png"],
            "mastery_unfinished": True,
            "trial": True,
        }
        context = _PickContext([card], detail_texts=[])

        result = RolePicker(context, self.MATRIX_ROLES).pick(
            PickRequest(MASTERY_UNFINISHED, max_pages=1, matrix=True)
        )

        # 本体 / 试用是两张独立的卡：试用标记单独认一次，名字带后缀
        assert result.ok is True
        assert result.name == "里·超刻[试用]"


class TestMatrixNamedPick:
    TARGET = "里·超刻"

    def _card(self, box, **kwargs):
        return _card(
            self.TARGET, box, template=MATRIX_ROLES[self.TARGET]["template"], **kwargs
        )

    def _pick(self, context):
        return RolePicker(context, MATRIX_ROLES).pick(
            PickRequest(self.TARGET, element="fire", max_pages=2, matrix=True)
        )

    def test_visible_target_needs_no_element_switch(self):
        context = _PickContext([self._card(OWNED)], tab_box=(25, 100, 30, 30))

        assert self._pick(context) == PickResult(True, self.TARGET)
        assert context.tasker.controller.clicks == [(130, 240)]
        assert context.actions == []

    def test_stop_before_first_page_does_not_click(self):
        context = _PickContext([self._card(OWNED)])
        context.tasker.stopping = True

        assert not self._pick(context).ok
        assert context.tasker.controller.clicks == []

    def test_finds_full_mastery_target_on_next_page(self):
        other = _card(
            "露西亚·逆冕",
            OTHER,
            template=MATRIX_ROLES["露西亚·逆冕"]["template"],
            mastery_unfinished=True,
        )
        context = _PickContext([], pages=[[other], [self._card(OWNED)]])

        assert self._pick(context) == PickResult(True, self.TARGET)
        assert context.tasker.controller.clicks == [(130, 240)]
        assert "打开火属性" in context.recognition_calls
        assert "矩阵选中框" in context.recognition_calls
        assert "识别精通数字" not in context.recognition_calls
        assert "识别详情面板" not in context.recognition_calls

    def test_stronger_trial_of_same_character_is_allowed(self):
        context = _PickContext(
            [
                self._card(OWNED, power=2100),
                self._card(TRIAL, trial=True, power=6000),
            ]
        )

        assert self._pick(context) == PickResult(True, self.TARGET + "[试用]")
        assert context.tasker.controller.clicks == [(130, 140)]

    def test_weak_template_match_never_selects_a_substitute(self):
        context = _PickContext([self._card(TRIAL, trial=True, loose=True)])

        assert not self._pick(context).ok
        assert context.tasker.controller.clicks == []

    def test_target_disappears_before_click(self, monkeypatch):
        context = _PickContext([self._card(OWNED)])
        monkeypatch.setattr(RolePicker, "_wait_settled", lambda self: context.cards.clear())

        assert not self._pick(context).ok
        assert context.tasker.controller.clicks == []

    def test_unconfirmed_selection_fails(self):
        context = _PickContext([self._card(OWNED)])
        context.selected_seq = [False] * (MATRIX_CLICKS * MATRIX_SELECT_POLLS)

        assert not self._pick(context).ok
        assert context.tasker.controller.clicks == [(130, 240)] * MATRIX_CLICKS


class TestMatrixFallback:
    """翻完 max_pages 没找到精通未满 → 从有矩阵模板的角色里随机挑一个按名字找。"""

    ROLES = {
        "露娜·终焉": {
            "name": "终焉",
            "template": ["人物索引/露娜/终焉/矩阵_终焉.png"],
            "metadata": {"nihil": 100},
        },
        "拉弥亚·深谣": {
            "name": "深谣",
            "template": ["人物索引/拉弥亚/深谣/矩阵_深谣.png"],
            "metadata": {"ice": 100},
        },
    }

    def test_random_candidate_is_clicked(self, monkeypatch):
        monkeypatch.setattr(module_random, "choice", lambda seq: seq[0])
        card = {
            "name": "露娜·终焉",
            "box": OWNED,
            "template": ["人物索引/露娜/终焉/矩阵_终焉.png"],
            "trial": False,
        }
        context = _PickContext([card], detail_texts=[])

        result = RolePicker(context, self.ROLES).pick(
            PickRequest(
                MASTERY_UNFINISHED,
                max_pages=1,
                matrix=True,
                matrix_fallback=True,
            )
        )

        assert result.ok is True
        assert context.tasker.controller.clicks == [(130, 240)]

    def test_no_matrix_templates_fails(self, monkeypatch):
        context = _PickContext([], detail_texts=[])

        result = RolePicker(context, ROLES).pick(
            PickRequest(
                MASTERY_UNFINISHED,
                max_pages=1,
                matrix=True,
                matrix_fallback=True,
            )
        )

        assert result.ok is False

    def test_trial_card_is_accepted(self, monkeypatch):
        """矩阵里给的卡带「试玩」角标，兜底时不能因为没有本体就跳过。"""
        monkeypatch.setattr(module_random, "choice", lambda seq: seq[0])
        card = {
            "name": "露娜·终焉",
            "box": OWNED,
            "template": ["人物索引/露娜/终焉/矩阵_终焉.png"],
            "trial": True,
        }
        context = _PickContext([card], detail_texts=[])

        result = RolePicker(context, self.ROLES).pick(
            PickRequest(
                MASTERY_UNFINISHED,
                max_pages=1,
                matrix=True,
                matrix_fallback=True,
            )
        )

        assert result.ok is True

    def _two_cards(self, trial_power, own_power):
        template = ["人物索引/露娜/终焉/矩阵_终焉.png"]
        return [
            {"name": "露娜·终焉", "box": TRIAL, "template": template, "trial": True,
             "power": trial_power},
            {"name": "露娜·终焉", "box": OWNED, "template": template, "trial": False,
             "power": own_power},
        ]

    def _fallback(self, context):
        return RolePicker(context, self.ROLES).pick(
            PickRequest(
                MASTERY_UNFINISHED,
                max_pages=1,
                matrix=True,
                matrix_fallback=True,
            )
        )

    def test_weak_own_card_loses_to_trial(self, monkeypatch):
        """没练过的本体比试用卡弱：选试用卡。"""
        monkeypatch.setattr(module_random, "choice", lambda seq: seq[0])
        context = _PickContext(self._two_cards(5859, 4385), detail_texts=[])

        assert self._fallback(context).ok is True
        assert context.tasker.controller.clicks == [(130, 140)]

    def test_trained_own_card_beats_trial(self, monkeypatch):
        """本体练起来以后战斗参数更高：选本体。"""
        monkeypatch.setattr(module_random, "choice", lambda seq: seq[0])
        context = _PickContext(self._two_cards(5859, 6500), detail_texts=[])

        assert self._fallback(context).ok is True
        assert context.tasker.controller.clicks == [(130, 240)]

    def test_late_selected_frame_needs_no_second_click(self, monkeypatch):
        """选中框出来得慢：持续识别到它出现为止，不多点。"""
        monkeypatch.setattr(module_random, "choice", lambda seq: seq[0])
        context = _PickContext(self._two_cards(5859, 4385), detail_texts=[])
        context.selected_seq = [False] * (MATRIX_SELECT_POLLS - 1) + [True]

        assert self._fallback(context).ok is True
        assert context.tasker.controller.clicks == [(130, 140)]

    def test_click_without_effect_clicks_same_card_again(self, monkeypatch):
        """等满了选中框都没出现（点击没生效）：重新找到同一张卡再点，不会点到本体。"""
        monkeypatch.setattr(module_random, "choice", lambda seq: seq[0])
        context = _PickContext(self._two_cards(5859, 4385), detail_texts=[])
        context.selected_seq = [False] * MATRIX_SELECT_POLLS + [True]

        assert self._fallback(context).ok is True
        assert context.tasker.controller.clicks == [(130, 140), (130, 140)]

    def test_selected_frame_roi_follows_card(self, monkeypatch):
        """选中框只看这张卡左侧上下两个角框：头像框 x-14、y-12，宽 10 高 106。"""
        monkeypatch.setattr(module_random, "choice", lambda seq: seq[0])
        context = _PickContext(self._two_cards(5859, 6500), detail_texts=[])

        self._fallback(context)

        x, y = OWNED[:2]
        assert context.selected_rois == [[x - 14, y - 12, 10, 106]]

    def test_never_selected_stops_after_click_limit(self, monkeypatch):
        """选中框始终没出现：到点击上限就停，记警告后照旧往下走（读编队会兜住）。"""
        monkeypatch.setattr(module_random, "choice", lambda seq: seq[0])
        context = _PickContext(self._two_cards(5859, 6500), detail_texts=[])
        context.selected_seq = [False] * (MATRIX_CLICKS * MATRIX_SELECT_POLLS)

        assert self._fallback(context).ok is True
        assert context.tasker.controller.clicks == [(130, 240)] * MATRIX_CLICKS

    def test_missing_role_is_not_retried(self, monkeypatch):
        """翻完几页都找不到：直接失败，不重切属性页，也不换角色。"""
        monkeypatch.setattr(module_random, "choice", lambda seq: seq[0])
        card = {
            "name": "拉弥亚·深谣",
            "box": OWNED,
            "template": ["人物索引/拉弥亚/深谣/矩阵_深谣.png"],
            "trial": True,
        }
        context = _PickContext([card], detail_texts=[])

        assert self._fallback(context).ok is False
        assert context.tasker.controller.clicks == []

    def test_trial_only_refused_when_trial_not_allowed(self, monkeypatch):
        monkeypatch.setattr(module_random, "choice", lambda seq: seq[0])
        card = {
            "name": "露娜·终焉",
            "box": TRIAL,
            "template": ["人物索引/露娜/终焉/矩阵_终焉.png"],
            "trial": True,
        }
        context = _PickContext([card], detail_texts=[])

        result = RolePicker(context, self.ROLES).pick(
            PickRequest(
                MASTERY_UNFINISHED,
                max_pages=1,
                matrix=True,
                matrix_fallback=True,
                allow_trial=False,
            )
        )

        assert result.ok is False
        assert context.tasker.controller.clicks == []


class _CrossRoleContext(_PickContext):
    """超刻的本体过阈值；超刻模板在逆冕的试用卡上还挂着一条 0.62 的串味候选。"""

    def __init__(self, cards, *, junk_score: float = 0.62, **kwargs):
        super().__init__(cards, **kwargs)
        self.junk_score = junk_score

    def run_recognition(self, entry, image=None, pipeline_override=None):
        if entry == "识别角色":
            template = pipeline_override["识别角色"]["recognition"]["param"]["template"]
            if tuple(template) == ("t/超刻.png",):
                hit = FakeBestResult(box=OWNED, score=0.93)
                return FakeRecognitionResult(
                    hit=True,
                    best_result=hit,
                    filtered_results=[hit],
                    all_results=[hit, FakeBestResult(box=TRIAL, score=self.junk_score)],
                )
        return super().run_recognition(entry, image, pipeline_override)


class TestTrialPairOnOnePage:
    """同一角色本体和试用在同一页：两张卡都要认出来，不能只留一个。"""

    def test_page_cards_returns_body_and_trial(self):
        context = _PickContext(
            [
                _card("里·超刻", OWNED, score=0.93),
                _card("里·超刻", TRIAL, trial=True, score=0.62, loose=True),
            ]
        )

        cards = RolePicker(context, ROLES)._page_cards(None)

        assert [name for name, _box in cards] == ["里·超刻[试用]", "里·超刻"]
        assert [box for _name, box in cards] == [TRIAL, OWNED]

    def test_weight_pick_sees_both_cards(self):
        """权重挑卡时两张卡是两个独立候选，比战力不会被"只剩一张"带偏。"""
        context = _PickContext(
            [
                _card("里·超刻", OWNED, score=0.93, power=2600),
                _card("里·超刻", TRIAL, trial=True, score=0.62, loose=True, power=3300),
            ],
            detail_texts=["超刻"],
        )

        result = RolePicker(context, ROLES).pick(PickRequest(WEIGHT_PICK, max_pages=1))

        assert result.ok is True
        assert context.tasker.controller.clicks == [(130, 140)]  # 试用的卡（战力更高）

    def test_trial_target_picks_below_threshold_card(self):
        context = _PickContext(
            [
                _card("里·超刻", OWNED, score=0.93),
                _card("里·超刻", TRIAL, trial=True, score=0.62, loose=True),
            ],
            detail_texts=["超刻"],
        )

        result = RolePicker(context, ROLES).pick(
            PickRequest("里·超刻[试用]", max_pages=1)
        )

        assert result.ok is True
        assert context.tasker.controller.clicks == [(130, 140)]

    def test_lone_trial_card_is_found(self):
        """本页只有试用卡（分数也在阈值以下）：也要能按名字选到。"""
        context = _PickContext(
            [_card("里·超刻", TRIAL, trial=True, score=0.64, loose=True)],
            detail_texts=["超刻"],
        )

        result = RolePicker(context, ROLES).pick(
            PickRequest("里·超刻[试用]", max_pages=1)
        )

        assert result.ok is True
        assert context.tasker.controller.clicks == [(130, 140)]

    def test_body_target_does_not_accept_low_score_trial(self):
        """找本体时低分候选不当数：只能靠真命中，别顺手选了试用。"""
        context = _PickContext(
            [_card("里·超刻", TRIAL, trial=True, score=0.64, loose=True)],
            detail_texts=["超刻"],
        )

        result = RolePicker(context, ROLES).pick(PickRequest("里·超刻", max_pages=1))

        assert result.ok is False
        assert context.tasker.controller.clicks == []

    def test_cross_role_junk_does_not_become_a_trial_card(self):
        """串味候选（本角色模板挂在别人试用卡上的低分框）不能算成本角色的试用卡。"""
        context = _CrossRoleContext(
            [
                _card("里·超刻", OWNED, score=0.93),
                _card("露西亚·逆冕", TRIAL, trial=True, score=0.66, loose=True),
            ],
            junk_score=0.62,
        )

        cards = RolePicker(context, ROLES)._page_cards(None)

        # 逆冕的试用卡分数更高、归属逆冕，而逆冕本页没有本体 → 谁都不该认这张
        assert [name for name, _box in cards] == ["里·超刻"]

    def test_matrix_page_does_not_invent_trial_cards(self):
        """矩阵界面没有详情面板，点完核对不了身份：不补低分试用卡。"""
        context = _PickContext(
            [
                {
                    "name": "里·超刻",
                    "box": OWNED,
                    "template": MATRIX_ROLES["里·超刻"]["template"],
                    "trial": False,
                    "score": 0.93,
                },
                {
                    "name": "里·超刻",
                    "box": TRIAL,
                    "template": MATRIX_ROLES["里·超刻"]["template"],
                    "trial": True,
                    "score": 0.62,
                    "loose": True,
                },
            ]
        )

        cards = RolePicker(context, MATRIX_ROLES)._page_cards(None, matrix=True)

        assert [name for name, _box in cards] == ["里·超刻"]
