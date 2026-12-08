"""P5 采集层：RoleScanner 的顺序编号 / 去重 / 翻页 / 到底判定 / 次数读取。"""

from __future__ import annotations

import pytest

from action.basics.selection.scan_roles import (
    ScanRequest,
    RoleScanner,
    element_of,
)

from test_support.fakes import FakeBestResult, FakeContext, FakeRecognitionResult

ROLES = {
    "里·超刻": {"name": "超刻", "template": ["t/超刻.png"], "metadata": {"fire": 100}},
    "露西亚·逆冕": {"name": "逆冕", "template": ["t/逆冕.png"], "metadata": {"ice": 100}},
    "布偶熊·骇影": {"name": "骇影", "template": ["t/骇影.png"], "metadata": {"dark": 100}},
}

FIRE = (100, 100, 60, 80)
ICE = (100, 200, 60, 80)
DARK = (100, 300, 60, 80)
ICE_TRIAL = (100, 400, 60, 80)


def _result(boxes) -> FakeRecognitionResult:
    if not boxes:
        return FakeRecognitionResult(hit=False)
    return FakeRecognitionResult(
        hit=True, best_result=boxes[0], filtered_results=list(boxes)
    )


class _ScanContext(FakeContext):
    """按"已经滑了几次"选页；每页是一组卡片字典。"""

    def __init__(self, pages: list[list[dict]], *, end_hit: bool = False) -> None:
        super().__init__()
        self.pages = pages or [[]]
        self.end_hit = end_hit
        self.forward_swipes = 0

    @property
    def page_index(self) -> int:
        return min(self.forward_swipes, len(self.pages) - 1)

    def run_action(self, entry, pipeline_override=None):
        if entry == "滑动_选人":
            self.forward_swipes += 1
        return super().run_action(entry, pipeline_override)

    @property
    def page(self) -> list[dict]:
        return self.pages[self.page_index]

    def run_recognition(self, entry, image=None, pipeline_override=None):
        page = self.page
        if entry == "识别角色":
            template = pipeline_override["识别角色"]["recognition"]["param"]["template"]
            hits = [c for c in page if c["template"] == template]
            # loose=True 的卡只挂在 all_results（框架 0.5 收集线以上、节点阈值以下）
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
            hit = any(c.get("trial") and tuple(c["box"]) == roi for c in page)
            return _result([FakeBestResult(box=(0, 0, 1, 1))] if hit else [])
        if entry == "检查到未解锁角色":
            return _result([FakeBestResult(box=(0, 0, 1, 1))] if self.end_hit else [])
        if entry.startswith("识别囚笼次数"):
            roi = tuple(pipeline_override[entry]["recognition"]["param"]["roi"])
            for card in page:
                if tuple(card["box"]) == roi and card.get("cage") is not None:
                    if entry == f"识别囚笼次数{card['cage']}" and card["cage"] > 0:
                        return _result([FakeBestResult(box=(0, 0, 1, 1))])
            return _result([])
        return _result([])


def _card(name, box, *, trial=False, cage=None, **extra):
    card = {
        "name": name,
        "box": box,
        "template": ROLES[name]["template"],
        "trial": trial,
    }
    if cage is not None:
        card["cage"] = cage
    card.update(extra)
    return card


def _forward_swipes(context: FakeContext):
    return [a for a in context.actions if a == "滑动_选人"]


def _back_swipes(context: FakeContext):
    return [a for a in context.actions if a == "反向滑动_选人"]


class TestElementOf:
    def test_picks_highest_element_score(self):
        assert element_of({"metadata": {"ice": 60, "fire": 100}}) == "fire"

    def test_missing_metadata(self):
        assert element_of({}) == ""
        assert element_of(None) == ""

    def test_non_numeric_ignored(self):
        assert element_of({"metadata": {"ice": "x", "fire": 40}}) == "fire"


class TestScanOrder:
    def test_numbers_per_element_in_screen_order(self):
        context = _ScanContext(
            [
                [
                    _card("里·超刻", FIRE),
                    _card("露西亚·逆冕", ICE),
                    _card("布偶熊·骇影", DARK),
                    _card("露西亚·逆冕", ICE_TRIAL, trial=True),
                ]
            ],
            end_hit=True,
        )

        result = RoleScanner(context, ROLES).scan(ScanRequest(max_pages=3))

        assert [c.name for c in result.cache.cards("fire")] == ["里·超刻"]
        assert [c.name for c in result.cache.cards("ice")] == [
            "露西亚·逆冕",
            "露西亚·逆冕[试用]",
        ]
        assert [c.name for c in result.cache.cards("dark")] == ["布偶熊·骇影"]
        assert result.pages == 1

    def test_sorted_by_y_not_by_template_order(self):
        """同一页里必须先按屏幕位置排序再编号。"""
        context = _ScanContext(
            [
                [
                    _card("布偶熊·骇影", DARK),
                    _card("露西亚·逆冕", ICE),
                    _card("里·超刻", FIRE),
                ]
            ],
            end_hit=True,
        )

        result = RoleScanner(context, ROLES).scan(ScanRequest(max_pages=1))

        assert [c.name for c in result.cache.cards("fire")] == ["里·超刻"]
        assert [c.name for c in result.cache.cards("ice")] == ["露西亚·逆冕"]

    def test_unknown_role_not_counted(self):
        context = _ScanContext([[_card("里·超刻", FIRE)]], end_hit=True)
        roles = dict(ROLES)
        roles.pop("里·超刻")

        result = RoleScanner(context, roles).scan(ScanRequest(max_pages=1))

        assert result.cards == 0
        assert result.cache.is_empty is True


class TestDedupe:
    def test_same_card_seen_twice_is_not_counted_twice(self):
        page1 = [_card("露西亚·逆冕", ICE), _card("里·超刻", FIRE)]
        page2 = [_card("露西亚·逆冕", ICE), _card("布偶熊·骇影", DARK)]
        context = _ScanContext([page1, page2])

        result = RoleScanner(context, ROLES).scan(ScanRequest(max_pages=5))

        assert [c.name for c in result.cache.cards("ice")] == ["露西亚·逆冕"]
        assert [c.name for c in result.cache.cards("dark")] == ["布偶熊·骇影"]

    def test_owned_and_trial_are_different_cards(self):
        context = _ScanContext(
            [[_card("露西亚·逆冕", ICE), _card("露西亚·逆冕", ICE_TRIAL, trial=True)]],
            end_hit=True,
        )

        result = RoleScanner(context, ROLES).scan(ScanRequest(max_pages=1))

        assert len(result.cache.cards("ice")) == 2


class TestCage:
    """次数读数本身在 test_cage_bar.py 里验；这里只验"什么时候读、读到的值怎么落"。

    ``measure_cage`` 被替换成"按卡框查表"，避免为了造条去拼截图。
    """

    @staticmethod
    def _patch_measure(monkeypatch, mapping: dict[tuple, int | None]):
        import action.basics.selection.scan_roles as module
        from action.basics.selection.cage_bar import CageReading

        def _fake(image, box):
            value = mapping.get(tuple(box))
            if value is None:
                return CageReading(count=None)
            return CageReading(count=value, blue=value * 10, track=30)

        monkeypatch.setattr(module, "measure_cage", _fake)

    def test_reads_cage_only_when_asked(self, monkeypatch):
        self._patch_measure(monkeypatch, {FIRE: 2})
        context = _ScanContext([[_card("里·超刻", FIRE)]], end_hit=True)

        plain = RoleScanner(context, ROLES).scan(ScanRequest(max_pages=1))
        assert plain.cache.cards("fire")[0].cage == 3  # 默认满次数

        with_cage = RoleScanner(context, ROLES).scan(
            ScanRequest(max_pages=1, read_cage=True)
        )
        assert with_cage.cache.cards("fire")[0].cage == 2

    def test_zero_cage_when_bar_empty(self, monkeypatch):
        self._patch_measure(monkeypatch, {FIRE: 0})
        context = _ScanContext([[_card("里·超刻", FIRE)]], end_hit=True)

        result = RoleScanner(context, ROLES).scan(
            ScanRequest(max_pages=1, read_cage=True)
        )

        assert result.cache.cards("fire")[0].cage == 0

    def test_unreadable_bar_falls_back_to_full(self, monkeypatch):
        """读不到条（界面不对/被挡）不能写成 0，否则整页都会被过滤掉。"""
        self._patch_measure(monkeypatch, {FIRE: None})
        context = _ScanContext([[_card("里·超刻", FIRE)]], end_hit=True)

        result = RoleScanner(context, ROLES).scan(
            ScanRequest(max_pages=1, read_cage=True)
        )

        assert result.cache.cards("fire")[0].cage == 3


class TestPowerScan:
    """扫描时读战力：选人导航拿它判断"目标在上还是在下"。"""

    @staticmethod
    def _patch_power(monkeypatch, value):
        import action.basics.selection.scan_roles as module

        monkeypatch.setattr(module, "read_power", lambda context, image, box: value)

    def test_reads_power_when_asked(self, monkeypatch):
        self._patch_power(monkeypatch, 7000)
        context = _ScanContext([[_card("里·超刻", FIRE)]], end_hit=True)

        result = RoleScanner(context, ROLES).scan(
            ScanRequest(max_pages=1, read_power=True)
        )

        assert result.cache.cards("fire")[0].power == 7000

    def test_power_off_by_default(self, monkeypatch):
        called: list[int] = []
        import action.basics.selection.scan_roles as module

        monkeypatch.setattr(
            module, "read_power", lambda *a, **k: called.append(1) or 7000
        )
        context = _ScanContext([[_card("里·超刻", FIRE)]], end_hit=True)

        result = RoleScanner(context, ROLES).scan(ScanRequest(max_pages=1))

        assert called == []
        assert result.cache.cards("fire")[0].power is None


class TestStopConditions:
    def test_stops_at_unlocked_signal(self):
        context = _ScanContext([[_card("里·超刻", FIRE)]], end_hit=True)

        result = RoleScanner(context, ROLES).scan(ScanRequest(max_pages=9))

        assert result.pages == 1
        assert [a for a in context.actions if '滑动' in a] == []

    def test_stops_when_all_templates_matched(self):
        """全角色玩家没有「未解锁」标志：所有模板都匹配到就结束。"""
        page = [_card("里·超刻", FIRE)]
        context = _ScanContext([page, page, page])

        result = RoleScanner(context, ROLES).scan(ScanRequest(max_pages=9))

        # 第 1 页认出超刻并把它的模板从待匹配里拿掉；后面两页认不出任何卡
        assert result.pages == 3
        assert result.cards == 1
        assert len(_forward_swipes(context)) == 2

    def test_stops_after_two_empty_pages(self):
        """列表到底后继续滑，页面不再变化；连续两页认不出就停。"""
        context = _ScanContext([[]], end_hit=False)

        result = RoleScanner(context, ROLES).scan(ScanRequest(max_pages=9))

        assert result.pages == 2
        assert result.ok is False
        assert len(_forward_swipes(context)) == 1

    def test_stops_at_max_pages(self):
        pages = [
            [_card("里·超刻", FIRE)],
            [_card("露西亚·逆冕", ICE)],
            [_card("布偶熊·骇影", DARK)],
        ]
        context = _ScanContext(pages)

        result = RoleScanner(context, ROLES).scan(ScanRequest(max_pages=2))

        assert result.pages == 2
        assert len(_forward_swipes(context)) == 1

    def test_restores_scroll_position(self):
        pages = [
            [_card("里·超刻", FIRE)],
            [_card("露西亚·逆冕", ICE)],
            [_card("布偶熊·骇影", DARK)],
        ]
        context = _ScanContext(pages)

        RoleScanner(context, ROLES).scan(ScanRequest(max_pages=3))

        assert len(_forward_swipes(context)) == 2
        assert len(_back_swipes(context)) == 2

    def test_restore_can_be_disabled(self):
        pages = [[_card("里·超刻", FIRE)], [_card("露西亚·逆冕", ICE)]]
        context = _ScanContext(pages)

        RoleScanner(context, ROLES).scan(ScanRequest(max_pages=2, restore_top=False))

        assert _back_swipes(context) == []

    def test_stopping_signal_aborts(self):
        context = _ScanContext([[_card("里·超刻", FIRE)]])
        context.tasker.stopping = True

        result = RoleScanner(context, ROLES).scan(ScanRequest(max_pages=5))

        assert result.cards == 0
        assert [a for a in context.actions if '滑动' in a] == []


class TestResult:
    def test_ok_only_when_something_found(self):
        empty = _ScanContext([[]], end_hit=True)
        assert RoleScanner(empty, ROLES).scan(ScanRequest(max_pages=1)).ok is False

        found = _ScanContext([[_card("里·超刻", FIRE)]], end_hit=True)
        assert RoleScanner(found, ROLES).scan(ScanRequest(max_pages=1)).ok is True


class _PhantomScanContext(_ScanContext):
    """没命中时框架仍会在 all_results 里挂低分候选——扫描不能把它们当卡。"""

    def run_recognition(self, entry, image=None, pipeline_override=None):
        result = super().run_recognition(entry, image, pipeline_override)
        if entry == "识别角色" and not result.hit:
            result.filtered_results = [FakeBestResult(box=(1, 1, 10, 10))]
        return result


class TestNoPhantomCards:
    def test_unmatched_roles_do_not_add_cards(self):
        context = _PhantomScanContext([[]], end_hit=True)

        result = RoleScanner(context, ROLES).scan(ScanRequest(max_pages=1))

        assert result.cards == 0
        assert result.cache.is_empty is True


class _BelowThresholdScanContext(_ScanContext):
    """角色真命中一处，但别人卡上 0.5~阈值 的候选也挂在 all_results 里。

    框架的门槛是写死的 0.5（与节点 threshold 无关），所以按 all_results 取卡位会把
    别人的卡也算成它的（口径同 pick_role.RolePicker._raw_results）。
    """

    def __init__(self, pages, *, phantom_boxes, phantom_score=0.592, **kwargs):
        super().__init__(pages, **kwargs)
        # 模板路径 → 只存在于 all_results 的假卡框
        self.phantom_boxes = phantom_boxes
        self.phantom_score = phantom_score

    def run_recognition(self, entry, image=None, pipeline_override=None):
        if entry != "识别角色":
            return super().run_recognition(entry, image, pipeline_override)
        template = pipeline_override["识别角色"]["recognition"]["param"]["template"]
        wanted = set(template) if isinstance(template, (list, tuple)) else {template}
        result = super().run_recognition(entry, image, pipeline_override)
        phantoms = [
            FakeBestResult(box=box, score=self.phantom_score)
            for tpl, boxes in self.phantom_boxes.items()
            if tpl in wanted
            for box in boxes
        ]
        if result.hit and phantoms:
            result.all_results = list(result.filtered_results) + phantoms
        return result


class TestBelowThresholdCandidates:
    def test_below_threshold_box_does_not_take_the_slot(self, monkeypatch):
        """幻影框比真卡更靠上时会把 (y,x) 顶掉，记进去的次数就变成"读不到 → 满次数"。"""
        import action.basics.selection.scan_roles as module
        from action.basics.selection.cage_bar import CageReading

        def _fake_measure(image, box):
            if tuple(box) == ICE:
                return CageReading(count=2, blue=20, track=30)
            return CageReading(count=None)

        monkeypatch.setattr(module, "measure_cage", _fake_measure)

        phantom = (100, 40, 60, 80)  # 比真卡 ICE(100,200) 更靠上
        context = _BelowThresholdScanContext(
            [[_card("露西亚·逆冕", ICE)]],
            phantom_boxes={"t/逆冕.png": [phantom]},
            end_hit=True,
        )

        result = RoleScanner(context, ROLES).scan(
            ScanRequest(max_pages=1, read_cage=True)
        )

        assert result.cards == 1
        assert result.cache.cards("ice")[0].cage == 2

class TestTrialCardRecovery:
    """同一角色本体和试用在同一页：两张卡都要进缓存，不能只剩一个。"""

    def test_below_threshold_trial_card_is_recorded(self):
        context = _ScanContext(
            [
                [
                    _card("露西亚·逆冕", ICE, score=0.93),
                    _card("露西亚·逆冕", ICE_TRIAL, trial=True, score=0.62, loose=True),
                ]
            ],
            end_hit=True,
        )

        result = RoleScanner(context, ROLES).scan(ScanRequest(max_pages=1))

        assert [c.name for c in result.cache.cards("ice")] == [
            "露西亚·逆冕",
            "露西亚·逆冕[试用]",
        ]
        assert result.cards == 2

    def test_below_threshold_box_without_badge_is_not_a_card(self):
        """没有试用角标的低分框还是噪声，别凭空多记一张卡。"""
        context = _ScanContext(
            [
                [
                    _card("露西亚·逆冕", ICE, score=0.93),
                    _card("布偶熊·骇影", DARK, score=0.61, loose=True),
                ]
            ],
            end_hit=True,
        )

        result = RoleScanner(context, ROLES).scan(ScanRequest(max_pages=1))

        assert [c.name for c in result.cache.cards("ice")] == ["露西亚·逆冕"]
        assert result.cache.cards("dark") == []
    def test_two_hits_of_the_same_role_on_one_page_are_recorded_once(self):
        """同一角色同页两处过阈值命中（模板抖动）只记一条，缓存条数与统计口径对齐。"""
        context = _ScanContext(
            [[_card("露西亚·逆冕", ICE), _card("露西亚·逆冕", (100, 500, 60, 80))]],
            end_hit=True,
        )

        result = RoleScanner(context, ROLES).scan(ScanRequest(max_pages=1))

        assert [c.name for c in result.cache.cards("ice")] == ["露西亚·逆冕"]
        assert result.cards == 1
