"""选人链路三处缺陷的回归测试。

1. 战力读数只往大覆盖：同一角色同页多个命中位置，最后一个（边缘半张卡、
   读不到）不能把前面读到的真实战力覆盖成 0（v3.12.13 日志里誓焰 7408 → 0）。
2. 点击目标：本体/试用两张同头像卡在列表里时，必须点在目标那张上。
   资源里「找到角色」= And(识别角色, 识别试用角色) + box_index=1，找本体时后者
   原本被代码覆盖成"全色"，两张卡计数相同 → 取到靠上那张（厄愿潮声里就是试用）。
   现在资源里另加了「找到本体」= And(识别角色, 识别非试用角色)：后者是角标橙色的
   补集，角标盖住的那块使试用卡计数天然更低，Score 排序后取到无角标那张。
   Python 只负责按 trial 选节点名，颜色/排序/box_index 全在资源里。
3. 排他模式配队：同一角色不能同时占两个色位（pick=['布偶熊·骇影'] 曾配成
   支援=主C=同一人，还多花 40 秒去蓝位空找一遍）。
"""

from __future__ import annotations

import logging
from types import SimpleNamespace
from typing import Any

import pytest
from maa.define import OCRResult, Rect

from action.basics.RoleSelection import (
    RoleSelection,
    merge_role_power,
    pick_best_power,
)

from test_support.fakes import FakeContext


@pytest.fixture(autouse=True)
def _no_file_logger(monkeypatch):
    """RoleSelection 会往 debug/custom_*.log 追加写，单测里换成内存 logger。

    MAA 正在跑的时候那个文件被进程占用，直接实例化会 PermissionError。
    """
    monkeypatch.setattr(
        "action.basics.RoleSelection.LoggerComponent",
        lambda name: SimpleNamespace(logger=logging.getLogger(f"test.{name}")),
    )


class _FakeResult:
    """最小识别结果：带 all_results / best_result / box / hit。"""

    def __init__(
        self,
        all_results: list[Any] | None = None,
        best_result: Any | None = None,
        hit: bool = False,
    ) -> None:
        self.all_results = list(all_results or [])
        self.filtered_results = list(all_results or [])
        self.best_result = best_result
        self.hit = hit

    @property
    def box(self) -> Any | None:
        target = self.best_result
        if target is None:
            return None
        return getattr(target, "box", target)


class _ScriptedContext(FakeContext):
    """按 ROI 返回脚本化结果的 Context，用于复现同页多次命中的识别序列。"""

    def __init__(
        self,
        boxes: list[Rect],
        power_text_by_box: dict[tuple[int, int, int, int], str | None],
        trial_boxes: set[tuple[int, int, int, int]] | None = None,
    ) -> None:
        super().__init__()
        self.boxes = boxes
        self.power_text_by_box = power_text_by_box
        self.trial_boxes = trial_boxes or set()
        self.entries: list[str] = []

    @staticmethod
    def _roi(override: dict[str, Any] | None) -> tuple[int, int, int, int] | None:
        if not override:
            return None
        param = override[next(iter(override))]["recognition"]["param"]
        roi = param.get("roi")
        if isinstance(roi, Rect):
            return (roi.x, roi.y, roi.w, roi.h)
        if isinstance(roi, (list, tuple)) and len(roi) == 4:
            return tuple(int(v) for v in roi)  # type: ignore[return-value]
        return None

    def run_recognition(
        self,
        entry: str,
        image: Any = None,
        pipeline_override: dict[str, Any] | None = None,
    ) -> Any:
        self.entries.append(entry)
        if entry == "识别角色":
            from maa.define import TemplateMatchResult

            hits = [
                TemplateMatchResult(box=box, score=0.9 - index * 0.01)
                for index, box in enumerate(self.boxes)
            ]
            return _FakeResult(all_results=hits, best_result=hits[0], hit=True)
        if entry == "识别试用角色":
            roi = self._roi(pipeline_override)
            if roi in self.trial_boxes:
                inside = Rect(roi[0], roi[1], 4, 4)  # type: ignore[index]
                return _FakeResult(best_result=inside, hit=True)
            return _FakeResult(hit=False)
        if entry == "识别战斗参数":
            roi = self._roi(pipeline_override)
            text = self.power_text_by_box.get(roi)  # type: ignore[arg-type]
            if text is None:
                return _FakeResult(hit=False)
            box = Rect(roi[0], roi[1], 92, 40)  # type: ignore[index]
            return _FakeResult(
                best_result=OCRResult(box=box, score=0.9, text=text), hit=True
            )
        if entry == "编入队伍":
            return _FakeResult(best_result=Rect(0, 0, 1, 1), hit=True)
        return _FakeResult(hit=False)


ROLE_DICT = {
    "露西亚·深红囚影": {
        "template": ["人物索引/露西亚/深红囚影/深红囚影.png"],
        "metadata": {},
    }
}


class TestPickBestPower:
    @pytest.mark.parametrize(
        "samples, expected",
        [
            # 线上真实序列：同一张卡多个命中位置，前两个读到 7408，最后读不到
            ([7, 7408, None, 58, 740], 7408),
            ([6538, 6538, None, None, None], 6538),
            ([5897, 6, 6538, None], 6538),
            # 读不到不参与比较
            ([None, None], None),
            ([], None),
            ([0, 0], None),
            ([5], 5),
        ],
    )
    def test_takes_max(self, samples, expected):
        assert pick_best_power(samples) == expected


class TestMergeRolePower:
    def test_only_bigger_overwrites(self):
        assert merge_role_power(6538, 5897) == 6538
        assert merge_role_power(5897, 6538) == 6538

    def test_unknown_does_not_overwrite_known(self):
        assert merge_role_power(6538, None) == 6538
        assert merge_role_power(6538, 0) == 6538

    def test_known_fills_unknown(self):
        assert merge_role_power(None, 5897) == 5897
        assert merge_role_power(0, 5897) == 5897


class TestRecognizeRolePowerAggregation:
    def test_failed_last_hit_does_not_zero_the_power(self):
        """真实序列：box=(104,196) 与 (110,202) 读到 6538，(84,200) 读不到。"""
        context = _ScriptedContext(
            boxes=[
                Rect(104, 196, 92, 91),
                Rect(110, 202, 82, 82),
                Rect(84, 200, 82, 82),
            ],
            power_text_by_box={
                (104, 196, 92, 91): "战力 6538",
                (110, 202, 82, 82): "战力 6538",
                (84, 200, 82, 82): None,
            },
        )
        selection = RoleSelection()
        role_actions = {
            "露西亚·深红囚影": {
                "template": ["人物索引/露西亚/深红囚影/深红囚影.png"],
                "metadata": {},
            }
        }

        role = selection.recognize_role(context, role_actions)

        assert role["露西亚·深红囚影"]["power"] == 6538

    def test_trial_and_owned_keep_their_own_power(self):
        context = _ScriptedContext(
            boxes=[
                Rect(104, 196, 92, 91),  # 本体
                Rect(104, 77, 92, 91),  # 试用
                Rect(145, 520, 93, 91),  # 半张卡，读不到
            ],
            power_text_by_box={
                (104, 196, 92, 91): "战力 6538",
                (104, 77, 92, 91): "战力 5589",
                (145, 520, 93, 91): None,
            },
            trial_boxes={(104, 77, 92, 91)},
        )
        selection = RoleSelection()
        role_actions = {
            "露西亚·深红囚影": {
                "template": ["人物索引/露西亚/深红囚影/深红囚影.png"],
                "metadata": {},
            }
        }

        role = selection.recognize_role(context, role_actions)

        assert role["露西亚·深红囚影"]["power"] == 6538
        assert role["露西亚·深红囚影[试用]"]["power"] == 5589


class TestChooseRoleBox:
    """同页本体+试用两张同头像卡时，必须按角标点到正确那张。

    v3.12.13 用「找到角色」(And + box_index=1) 取框，实测那个框属于另一张卡：
    11-27 11:41 权重选了本体 [104,196]，点下去却是 [104,77] 那张试用卡。
    """

    OWNED = Rect(104, 196, 92, 91)
    TRIAL = Rect(104, 77, 92, 91)

    def _context(self) -> _ScriptedContext:
        return _ScriptedContext(
            boxes=[self.OWNED, self.TRIAL],
            power_text_by_box={},
            trial_boxes={(104, 77, 92, 91)},
        )

    def test_owned_target_picks_owned_box(self):
        selection = RoleSelection()
        box = selection._choose_role_box(
            self._context(), b"img", _template_hits(self.OWNED, self.TRIAL), trial=False
        )
        assert box == (104, 196, 92, 91)

    def test_trial_target_picks_trial_box(self):
        selection = RoleSelection()
        box = selection._choose_role_box(
            self._context(), b"img", _template_hits(self.OWNED, self.TRIAL), trial=True
        )
        assert box == (104, 77, 92, 91)

    def test_falls_back_to_best_hit_when_badge_probe_never_matches(self):
        selection = RoleSelection()
        context = _ScriptedContext(
            boxes=[self.OWNED],
            power_text_by_box={},
            trial_boxes=set(),  # 没有任何角标命中
        )
        box = selection._choose_role_box(
            context, b"img", _template_hits(self.OWNED), trial=True
        )
        assert box == (104, 196, 92, 91)


def _template_hits(*boxes: Rect) -> list:
    """按分数降序构造模板命中（与资源 order_by=Score 一致）。"""
    from maa.define import TemplateMatchResult

    return [
        TemplateMatchResult(box=box, score=0.9 - index * 0.01)
        for index, box in enumerate(boxes)
    ]


class TestFindRoleClicksChosenCard:
    def _context(self) -> _ScriptedContext:
        return _ScriptedContext(
            boxes=[Rect(104, 196, 92, 91), Rect(104, 77, 92, 91)],
            power_text_by_box={},
            trial_boxes={(104, 77, 92, 91)},
        )

    def test_owned_search_clicks_owned_card(self):
        """本体查询必须点在 (104,196) 那张上 → click = (138, 236)。"""
        selection = RoleSelection()
        context = self._context()

        assert selection.find_role(context, ROLE_DICT, "露西亚·深红囚影", max_try=1)
        assert context.tasker.controller.clicks == [(138, 236)]

    def test_owned_search_never_clicks_trial_copy(self):
        """本体查询时，试用卡永远不该是点击目标（回归 v3.12.13 的 138,117）。"""
        selection = RoleSelection()
        context = self._context()

        selection.find_role(context, ROLE_DICT, "露西亚·深红囚影", max_try=1)
        assert (138, 117) not in context.tasker.controller.clicks


class _ExclusiveContext(_ScriptedContext):
    """排他模式用的 Context：记下 run_task 调用，识别结果按脚本给。"""

    MESSAGE_NODE_PREFIX = "发送消息_"

    def __init__(self, box: Rect = Rect(94, 304, 93, 91)) -> None:
        super().__init__(boxes=[box], power_text_by_box={}, trial_boxes=set())
        self.tasks: list[str] = []

    def run_task(
        self,
        entry: str,
        pipeline_override: dict[str, Any] | None = None,
        *args: Any,
        **kwargs: Any,
    ) -> Any:
        self.tasks.append(entry)
        return None

    def steps(self) -> list[str]:
        """除「发送消息」节点外的 run_task 序列。"""
        return [
            entry
            for entry in self.tasks
            if not entry.startswith(self.MESSAGE_NODE_PREFIX)
        ]

    def roster_attach(self) -> dict[str, str]:
        patch = self.node_data.get("战斗队伍色位") or {}
        return patch.get("attach") or {}


SUPPORT_A = "布偶熊·骇影"
SUPPORT_B = "莉莉丝·谬影"
ATTACKER_A = "露西亚·逆冕"
ATTACKER_B = "里·超刻"
TANK_A = "七实·芒星之迹"


class TestExclusivePickTeam:
    """排他模式：同一角色不能同时占两个色位。

    现场（v3.12.x）：pick=['布偶熊·骇影']（Support 型）→ 先按类型落到支援位，
    再用 names[0] 回填主C，配队结果写成"支援=主C=布偶熊·骇影"，随后还去蓝位
    空找了 40 秒（max_try=16）才报未找到。
    """

    def test_single_support_pick_lands_in_attacker_slot_only(self):
        team = RoleSelection()._team_from_exclusive_pick([SUPPORT_A], True)

        assert team == {"attacker": SUPPORT_A, "tank": None, "support": None}

    def test_single_tank_pick_lands_in_attacker_slot_only(self):
        team = RoleSelection()._team_from_exclusive_pick([TANK_A], True)

        assert team == {"attacker": TANK_A, "tank": None, "support": None}

    @pytest.mark.parametrize(
        "pick, expected",
        [
            ([SUPPORT_A, SUPPORT_B], {"attacker": SUPPORT_A, "tank": None, "support": SUPPORT_B}),
            ([SUPPORT_A, TANK_A], {"attacker": SUPPORT_A, "tank": TANK_A, "support": None}),
            # 多出来的进攻型没有空位，只编入首个主C
            ([ATTACKER_A, ATTACKER_B], {"attacker": ATTACKER_A, "tank": None, "support": None}),
            # 重复名单（含 [试用] 后缀）只算一个角色
            ([SUPPORT_A, SUPPORT_A], {"attacker": SUPPORT_A, "tank": None, "support": None}),
            (
                [SUPPORT_A, SUPPORT_A + "[试用]"],
                {"attacker": SUPPORT_A, "tank": None, "support": None},
            ),
            ([], {"attacker": None, "tank": None, "support": None}),
        ],
    )
    def test_no_role_occupies_two_slots(self, pick, expected):
        team = RoleSelection()._team_from_exclusive_pick(pick, True)

        assert team == expected
        placed = [name for name in team.values() if name]
        assert len(placed) == len(set(placed))

    def test_need_multi_false_keeps_only_attacker(self):
        team = RoleSelection()._team_from_exclusive_pick(
            [ATTACKER_A, SUPPORT_A], False
        )

        assert team == {"attacker": ATTACKER_A, "tank": None, "support": None}


class TestRunExclusivePick:
    """跑一遍 _run_exclusive_pick：只能编入一次，色位快照不能出现同一人两次。"""

    def _run(self, pick: list[str]) -> _ExclusiveContext:
        selection = RoleSelection()
        context = _ExclusiveContext()
        selection._run_exclusive_pick(
            context,
            pick=pick,
            need_multi=True,
            cage=False,
            roguelike_equivalent=None,
            update_frequency="weekly",
        )
        return context

    def test_single_support_pick_is_enrolled_once(self):
        context = self._run([SUPPORT_A])

        # 只点了一次卡，也只确认编入一次；不再打开黄/蓝位重复找同一角色
        assert context.tasker.controller.clicks == [(128, 344)]
        assert context.steps() == ["打开冰属性", "编入队伍"]
        attach = context.roster_attach()
        assert attach == {"R": "Spectre", "B": "", "Y": ""}
        assert list(attach.values()).count("Spectre") == 1

    def test_two_picks_fill_support_slot_once(self):
        context = self._run([SUPPORT_A, SUPPORT_B])

        assert context.steps().count("编入队伍") == 2
        assert context.steps().count("打开蓝色位置") == 1
        attach = context.roster_attach()
        assert attach == {"R": "Spectre", "B": "Daemonissa", "Y": ""}
