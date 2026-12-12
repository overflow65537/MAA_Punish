"""Tests for 厄愿潮声「按主角色羁绊招募」(action/basics/Roguelike2BondRecruit.py)."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest

from action.basics import Roguelike2BondRecruit as B
from action.basics.Roguelike2BondRecruit import Roguelike2BondRecruit

from test_support.fakes import FakeContext, FakeController, FakeTasker

MAIN = ["矩阵-火", "叠时共振", "清算"]  # 里·超刻


class _Item:
    def __init__(self, text: str, box: tuple[int, int, int, int]) -> None:
        self.text = text
        self.box = box


class _Hit:
    hit = True

    def __init__(self, items: list[_Item]) -> None:
        self.filtered_results = items
        self.all_results = items


_MISS = SimpleNamespace(hit=False)


class _Controller(FakeController):
    def __init__(self, page: _Page) -> None:
        super().__init__()
        self.page = page

    def post_click(self, x: int, y: int):
        self.page.click(x, y)
        return super().post_click(x, y)


class _Page(FakeContext):
    """招募页：候选人 [(名字, [羁绊], 颜色或 None)]；刷新换下一批。

    ``element`` 模拟流水线已经覆盖好的「本属性」档（选人时 读取属性 → 主属性_X），
    不传就是没覆盖过（默认 expected 是 ^本属性未设置$）。
    """

    def __init__(self, batches, *, remain: int = 1, refresh: int = 2, recruited=(),
                 element: str = "") -> None:
        super().__init__()
        self.tasker = FakeTasker(controller=_Controller(self))
        self.batches = list(batches)
        self.cands = self.batches.pop(0) if self.batches else []
        self.remain = remain
        self.refresh = refresh
        self.recruited = set(recruited)
        self.popup: int | None = None
        self.used: str | None = None
        self.steps: list[str] = []
        self.node_data: dict[str, Any] = {}
        if element:
            self.set_element(element)

    def set_element(self, element: str) -> None:
        """模拟「主属性_X」用 PPOverride 把本属性档改成 element。"""
        self.node_data[B.ELEMENT_NODE] = {
            "recognition": {"param": {"expected": list(B.RELIC_ELEMENT_EXPECTED[element])}}
        }

    def get_node_data(self, name: str):
        return self.node_data.get(name)

    def click(self, x: int, y: int) -> None:
        for i, xy in enumerate(B.HEX_XY):
            if (x, y) == xy and i not in self.recruited:
                self.popup = i
                self.steps.append(f"开{i + 1}")
                return
        if self.popup is not None and 554 <= x <= 727 and 575 <= y <= 645:
            self.used = self.cands[self.popup][0]
            self.recruited.add(self.popup)
            self.remain -= 1
            self.steps.append(f"招{self.popup + 1}")
            self.popup = None
            return
        if (x, y) == B.BLANK_XY:
            self.popup = None
            self.steps.append("关")
            return
        if 1090 <= x <= 1250 and 88 <= y <= 133 and self.refresh > 0 and self.batches:
            self.refresh -= 1
            self.cands = self.batches.pop(0)
            self.recruited = set()
            self.steps.append("刷新")

    def run_recognition(self, entry: str, image: Any = None, pipeline_override: Any = None):
        if entry in B.COLOR_NODES:
            i = int(entry[-4]) - 1
            color = entry.split("_")[1][:2]
            ok = self.popup is None and self.cands[i][2] == color
            return _Hit([_Item("c", (0, 0, 1, 1))]) if ok else _MISS
        roi = tuple(pipeline_override[entry]["recognition"]["param"]["roi"])
        if roi == B.POPUP_TITLE_ROI:
            return _Hit([_Item("当前羁绊", (466, 220, 85, 17))]) if self.popup is not None else _MISS
        if roi == B.BOND_ROI:
            if self.popup is None:
                return _MISS
            items = [_Item(b, (530, 255 + 80 * k, 70, 25)) for k, b in enumerate(self.cands[self.popup][1])]
            return _Hit(items + [_Item("★+0", (530, 280, 40, 20))])
        if roi == B.POPUP_NAME_ROI:
            return _Hit([_Item(self.cands[self.popup][0], (557, 81, 57, 33))]) if self.popup is not None else _MISS
        if roi == B.POPUP_BUTTON_ROI:
            return _Hit([_Item("招募", (612, 592, 54, 32))]) if self.popup is not None else _MISS
        if roi == B.REMAIN_ROI:
            return _Hit([_Item("剩余招募次数：", (1068, 582, 120, 19)), _Item(str(self.remain), (1199, 583, 7, 17))])
        if roi == B.REFRESH_ROI:
            return _Hit([_Item("刷新", (1101, 92, 44, 31)), _Item(str(self.refresh), (1204, 92, 19, 33))])
        if roi in B.HEX_ROI:
            i = B.HEX_ROI.index(roi)
            return _Hit([_Item("已招" if i in self.recruited else "招募", (roi[0] + 30, 370, 49, 31))])
        return _MISS


@pytest.fixture(autouse=True)
def _isolate(monkeypatch, tmp_path):
    monkeypatch.setattr(B, "_sleep", lambda context, seconds: None)
    monkeypatch.setattr(B, "STATE_FILE", str(tmp_path / "debug" / "roguelike2_main_bonds.json"))
    monkeypatch.setattr(B, "_main_bonds", [])


def _run(page: _Page, mode: str = "pick") -> _Page:
    arg = SimpleNamespace(custom_action_param=json.dumps({"mode": mode}))
    assert Roguelike2BondRecruit().run(page, arg).success
    return page


# ---------- 纯函数 ----------


def test_bond_names_filters_numbers_and_noise():
    texts = ["心", "矩阵-暗", "★+2", "★+0", "地狱守卫", "*+0", "矩阵—火", "矩阵-暗"]
    assert B.bond_names(texts) == ["矩阵-暗", "地狱守卫", "矩阵-火"]  # 去数字、单字、重复，统一破折号


def test_bond_names_fixes_matrix_dash_read_as_yi():
    # 实测 OCR 把「矩阵-雷」的短横读成汉字「一」
    assert B.bond_names(["矩阵一雷", "矩阵一暗", "离群"]) == ["矩阵-雷", "矩阵-暗", "离群"]
    assert B.score(B.bond_names(["矩阵一暗", "离群"]), ["战刃", "最终审判", "狂岚"]) == 2


def test_join_rows_merges_split_matrix():
    """2026-12-10 14:27 诺克提：OCR 把「矩阵-雷」拆成「矩阵-」+「雷」两块。"""
    items = [
        ("矩阵-", (533, 261, 55, 20)),
        ("地狱守卫", (533, 338, 78, 23)),
        ("★+0", (536, 284, 38, 17)),
        ("★+0", (536, 363, 38, 17)),
        ("雷", (580, 262, 22, 19)),
    ]
    assert B.bond_names(B.join_rows(items)) == ["矩阵-雷", "地狱守卫"]


def test_join_rows_keeps_separate_rows():
    items = [("战刃", (534, 260, 39, 21)), ("★+0", (536, 284, 38, 17)), ("幻绘崩奏", (530, 336, 81, 25))]
    assert B.join_rows(items) == ["战刃", "★+0", "幻绘崩奏"]


def test_bond_names_drops_truncated_matrix():
    # 实测只读出「矩阵」两个字（属性没读到），不能当通用羁绊加分
    assert B.bond_names(["矩阵", "离群"]) == ["离群"]
    assert B.score(B.bond_names(["矩阵", "离群"]), ["矩阵-火", "叠时共振", "清算"]) == 2


@pytest.mark.parametrize(
    ("bonds", "expected"),
    [
        (["矩阵-火", "升变"], 100),  # 同属性刻命
        (["清算", "圣裁"], 7),  # 通用，清算主角色已有 +3
        (["超频"], 2),
        (["升变"], 0),  # 需要多人同时上阵
        (["矩阵-暗", "狂岚"], 2),  # 别属性刻命不算，狂岚通用
        (["战刃"], 0),
    ],
)
def test_score(bonds, expected):
    assert B.score(bonds, MAIN) == expected


def test_score_team_bond_counts_more():
    assert B.score(["往时鹭影"], MAIN, ["往时鹭影", "纯净恩礼"]) == 5
    assert B.score(["小孩子同"], MAIN, ["往时鹭影"]) == 2


def test_pick_prefers_bond_already_in_team_and_records_it():
    """2026-12-10 14:59：刷新用完，七实（小孩子同）/ 神威（抗争之翼）/ 邦比娜塔（往时鹭影）都 2 分，
    选了最左边。队伍里已有抗争之翼、往时鹭影时应选右边两个之一；招到后记进队伍羁绊。"""
    B.save_main_bonds(["矩阵-雷", "剑御雷鸣", "升变"], "露西亚")
    B.add_team_bonds(["矩阵-雷", "纯净恩礼", "往时鹭影"])
    B.add_team_bonds(["矩阵-冰", "抗争之翼"])
    page = _run(_Page([[("七实", ["战刃", "小孩子同"], None), ("神威", ["战刃", "抗争之翼"], None),
                        ("邦比娜塔", ["矩阵-冰", "往时鹭影"], None)]], refresh=0))
    assert page.used == "神威"
    assert "抗争之翼" in B.load_team_bonds() and "战刃" in B.load_team_bonds()


def test_bond_stars_count_recruits():
    B.save_main_bonds(["矩阵-雷", "剑御雷鸣"], "露西亚")
    B.add_team_bonds(["矩阵-雷", "离群"])
    B.add_team_bonds(["矩阵-雷", "离群"])  # 升星也算一次
    assert B.load_bond_stars() == {"矩阵-雷": 3, "剑御雷鸣": 1, "离群": 2}


def test_full_element_not_preferred_any_more():
    """2026-12-10：矩阵-雷 ★10 已满（用户：矩阵满 10），后面不需要这个羁绊了。"""
    main = ["矩阵-雷", "剑御雷鸣", "升变"]
    full = B.full_bonds(main, {"矩阵-雷": 10})
    assert full == {"矩阵-雷"}
    assert B.full_bonds(main, {"矩阵-雷": 9}) == frozenset()
    assert B.score(["矩阵-雷"], main, [], full) == 0
    assert not B.matches_main(["矩阵-雷", "九龙商会"], main, ["往时鹭影"], full)
    assert B.matches_main(["矩阵-冰", "往时鹭影"], main, ["往时鹭影"], full)


def test_pick_after_element_full_prefers_stackable_bond():
    B.save_main_bonds(["矩阵-雷", "剑御雷鸣", "升变"], "露西亚")
    for _ in range(9):
        B.add_team_bonds(["矩阵-雷", "往时鹭影"])
    page = _run(_Page([[("诺安", ["矩阵-雷", "九龙商会"], None), ("A", ["战刃"], None),
                        ("邦比娜塔", ["矩阵-冰", "往时鹭影"], None)]]))
    assert "刷新" not in page.steps
    assert page.used == "邦比娜塔"


def test_record_resets_team_bonds():
    B.save_main_bonds(MAIN, "里")
    B.add_team_bonds(["离群"])
    B.save_main_bonds(MAIN, "里")
    assert B.load_team_bonds() == []


# ---------- record ----------


# ---------- 主羁绊来源：流水线覆盖 ----------


def test_main_bonds_come_from_pipeline_override():
    """选人时 读取属性 → 主属性_火 已经用 PPOverride 设好「火属性」，招募这边反查就行。"""
    page = _run(_Page([[("A", ["狂岚"], None), ("B", ["矩阵-火", "清算"], None), ("C", [], None)]],
                      element="火", refresh=0))
    assert page.used == "B"
    assert B.load_main_bonds() == ["矩阵-火"]  # 记下来，重启后补设用


def test_pipeline_override_wins_over_stale_cache():
    B.save_main_bonds(["矩阵-雷"], "露西亚")
    page = _run(_Page([[("A", ["矩阵-火"], None), ("B", ["狂岚"], None), ("C", [], None)]],
                      element="火", refresh=0))
    assert page.used == "A"
    assert B.load_main_bonds() == ["矩阵-火"]


def test_new_main_bond_clears_team_bonds():
    B.save_main_bonds(["矩阵-雷"], "露西亚")
    B.add_team_bonds(["往时鹭影", "离群"])
    _run(_Page([[("A", [], None), ("B", [], None), ("C", [], None)]], element="火", refresh=0))
    assert B.load_team_bonds() == []


def test_pipeline_element_maps_every_attribute():
    for element, bond in B.BOND_OF_ELEMENT.items():
        page = _Page([], element=element)
        assert B.pipeline_element(page) == element
        assert B.main_bonds(page) == [bond]


def test_pipeline_element_empty_when_not_overridden():
    assert B.pipeline_element(_Page([])) == ""
    default = {"recognition": {"param": {"expected": ["^本属性未设置$"]}}}
    page = _Page([])
    page.node_data[B.ELEMENT_NODE] = default
    assert B.pipeline_element(page) == ""


# ---------- pick ----------


def _with_main():
    B.save_main_bonds(MAIN, "里")


def test_pick_element_bond_beats_general():
    _with_main()
    page = _run(_Page([[("A", ["狂岚", "地狱守卫"], "金色"), ("B", ["矩阵-火", "清算"], None), ("C", ["叠时共振"], None)]]))
    assert page.used == "B"
    assert page.steps[-2:] == ["开2", "招2"]


def test_pick_other_element_matrix_not_counted():
    _with_main()
    page = _run(_Page([[("渡边", ["矩阵-暗"], None), ("薇拉", ["矩阵-暗", "地狱守卫"], None), ("丽芙", ["矩阵-冰"], None)]], refresh=0))
    assert page.used == "薇拉"


def test_pick_refreshes_when_only_general_bonds():
    """2026-12-10 13:56 实测：三人只有通用羁绊（4 / 2 / 4 分）、还有 2 次刷新，应先刷新而不是招第 1 位。"""
    _with_main()
    page = _run(_Page([
        [("露西亚", ["矩阵-冰", "凝视境界", "狂岚"], None), ("万事", ["矩阵-冰", "抗争之翼"], None),
         ("丽芙", ["矩阵-雷", "纯净恩礼", "往时鹭影"], None)],
        [("诺安", ["矩阵-雷", "离群"], None), ("罗兰", ["矩阵-火", "离群"], None), ("C", [], None)],
    ]))
    assert page.steps.count("刷新") == 1
    assert page.used == "罗兰"


def test_pick_highest_general_after_refresh_used_up():
    _with_main()
    page = _run(_Page([
        [("A", ["矩阵-冰"], None), ("B", ["狂岚"], None), ("C", [], None)],
        [("D", ["矩阵-雷", "离群"], None), ("E", ["凝视境界", "狂岚"], None), ("F", [], None)],
    ], refresh=1))
    assert page.steps.count("刷新") == 1
    assert page.used == "E"


def test_pick_same_name_general_bond_still_refreshes():
    """用户 2026-12-10：和主角色同名的通用羁绊（清算）也不算符合，先刷新找同属性矩阵。"""
    _with_main()
    page = _run(_Page([
        [("A", ["矩阵-冰", "狂岚", "超频"], None), ("B", ["清算"], None), ("C", [], None)],
        [("D", [], None), ("E", [], None), ("F", ["矩阵-火"], None)],
    ]))
    assert page.steps.count("刷新") == 1
    assert page.used == "F"


class _FlipPage(_Page):
    """刷新后翻牌动画：前 flip_reads 次读位置时第 1、2 位显示 GRAY RAVEN / 「招幕」；
    动画中点开候选人没反应。"""

    def __init__(self, *a, flip_reads: int = 4, **kw) -> None:
        super().__init__(*a, **kw)
        self.flip_reads = flip_reads
        self.flipping = 0

    def click(self, x: int, y: int) -> None:
        if self.flipping and (x, y) in B.HEX_XY:
            self.steps.append("点了没反应")
            return
        before = self.steps.count("刷新")
        super().click(x, y)
        if self.steps.count("刷新") > before:
            self.flipping = self.flip_reads

    def run_recognition(self, entry: str, image: Any = None, pipeline_override: Any = None):
        if pipeline_override and entry not in B.COLOR_NODES:
            roi = tuple(pipeline_override[entry]["recognition"]["param"]["roi"])
            if roi in B.HEX_ROI and self.flipping:
                i = B.HEX_ROI.index(roi)
                if i == 2:
                    self.flipping -= 1
                text = {0: "招幕", 1: "GRAY RAVEN", 2: "招募"}[i]
                return _Hit([_Item(text, (roi[0] + 30, 370, 49, 31))])
        return super().run_recognition(entry, image, pipeline_override)


def test_pick_waits_for_flip_after_refresh():
    """2026-12-10 14:08 实测：刷新后只认出第 3 位、点开没弹窗就当 0 分又刷新。应等翻牌完再逐个看。"""
    _with_main()
    page = _run(_FlipPage([
        [("薇拉", ["矩阵-暗", "地狱守卫"], None), ("露西亚", ["矩阵-雷"], None), ("诺克提", ["矩阵-雷"], None)],
        [("A", ["狂岚"], None), ("B", ["矩阵-火"], None), ("C", [], None)],
    ]))
    assert page.steps.count("刷新") == 1
    assert "点了没反应" not in page.steps
    assert page.used == "B"


def test_read_candidate_retries_and_unread_is_not_zero(monkeypatch):
    """点开没弹窗：再点一次；还读不到的那一位不当 0 分，先重看一遍，不直接刷新。"""
    _with_main()
    page = _FlipPage([
        [("A", ["狂岚"], None), ("B", ["矩阵-火"], None), ("C", [], None)],
        [("D", ["矩阵-火"], None), ("E", [], None), ("F", [], None)],
    ], flip_reads=0)
    real_click = page.click
    misses = {"B": 2}

    def click(x, y):
        if (x, y) == B.HEX_XY[1] and misses["B"]:
            misses["B"] -= 1
            page.steps.append("点了没反应")
            return
        real_click(x, y)

    page.click = click
    _run(page)
    assert "刷新" not in page.steps
    assert page.used == "B"


def test_pick_last_round_never_refreshes(monkeypatch):
    monkeypatch.setattr(B, "MAX_REFRESH", 1)
    _with_main()
    page = _run(_Page([
        [("A", ["狂岚"], None), ("B", [], None), ("C", [], None)],
        [("D", ["离群"], None), ("E", [], None), ("F", [], None)],
        [("G", ["矩阵-火"], None), ("H", [], None), ("I", [], None)],
    ], refresh=2))
    assert page.steps.count("刷新") == 1
    assert page.used == "D"


def test_pick_refreshes_when_nothing_useful():
    _with_main()
    page = _run(_Page([
        [("G", ["矩阵-暗", "升变"], None), ("H", ["战刃"], None), ("I", ["升变"], None)],
        [("J", [], None), ("K", ["矩阵-火"], None), ("L", [], None)],
    ]))
    assert "刷新" in page.steps
    assert page.used == "K"


def test_pick_falls_back_to_colour_rule_without_refresh():
    _with_main()
    page = _run(_Page([[("A", ["升变"], None), ("B", ["战刃"], "蓝色"), ("C", ["矩阵-暗"], "紫色")]], refresh=0))
    assert page.used == "C"  # 紫 > 蓝


def test_pick_leftmost_when_no_colour():
    _with_main()
    page = _run(_Page([[("A", ["升变"], None), ("B", ["战刃"], None), ("C", [], None)]], refresh=0, recruited={0}))
    assert page.used == "B"


def test_pick_does_nothing_when_no_recruits_left():
    _with_main()
    page = _run(_Page([[("A", ["矩阵-火"], None), ("B", [], None), ("C", [], None)]], remain=0))
    assert page.used is None
    assert page.steps == []


def test_pick_without_main_bonds_uses_colour_rule_directly():
    page = _run(_Page([[("A", ["矩阵-火"], None), ("B", [], "金色"), ("C", [], None)]]))
    assert page.used == "B"
    assert page.steps == ["开2", "招2"]  # 不逐个点开读羁绊


# ---------- 秘藏品：本属性伤害优先 ----------


@pytest.mark.parametrize(
    ("bonds", "element"),
    [
        (["矩阵-火", "叠时共振", "清算"], "火"),
        (["战刃", "最终审判", "狂岚"], "物理"),
        (["矩阵-暗", "狂岚"], "暗"),
        (["狂岚"], ""),
    ],
)
def test_main_element(bonds, element):
    assert B.main_element(bonds) == element


from pathlib import Path

_R2_DIR = Path(__file__).resolve().parents[2] / "resource" / "base" / "pipeline" / "Roguelike_2"


def _r2_nodes() -> dict:
    nodes: dict = {}
    for name in ("Roguelike_2.jsonc", "Roguelike_2_Collectible.jsonc"):
        nodes.update(json.loads((_R2_DIR / name).read_text(encoding="utf-8")))
    return nodes


def test_relic_override_sets_only_the_three_element_text_nodes():
    assert B.relic_override("火") == {
        node: {"recognition": {"param": {"expected": ["火属性"]}}} for node in B.RELIC_ELEMENT_NODES
    }
    # 物理秘藏品写「物理额外伤害加成」，没有「属性」二字
    assert B.relic_override("物理")[B.RELIC_ELEMENT_NODES[0]]["recognition"]["param"]["expected"] == ["物理(属性|额外)"]


def test_pipeline_main_element_nodes_match_python_fallback():
    # 流水线「主属性_X」的 PPOverride 参数和 Python 中途重启补设的内容必须一致
    nodes = _r2_nodes()
    element_next = nodes["读取属性_厄愿潮声"]["next"]
    assert element_next[-1] == "关闭编队窗口_厄愿潮声"
    for element in ("火", "雷", "冰", "暗", "物理"):
        name = f"主属性_{element}_厄愿潮声"
        assert name in element_next[:-1]
        assert nodes[name]["action"]["param"]["custom_action_param"] == B.relic_override(element)
        assert nodes[name]["next"] == ["关闭编队窗口_厄愿潮声"]
    for node in B.RELIC_ELEMENT_NODES:
        assert node in nodes  # 共用文字节点存在（默认不命中）


def test_element_read_hangs_off_team_window():
    """属性判定挂在进战斗前的「队长技设置」编队窗口：读编队 → 读取属性 → 主属性_X → 关窗。"""
    nodes = _r2_nodes()
    read = nodes["读取编队_厄愿潮声"]
    assert read["recognition"]["param"]["expected"] == ["队长技设置"]
    assert read["action"]["param"]["custom_action"] == "ReadTeamRoster"
    assert read["next"] == ["读取属性_厄愿潮声", "关闭编队窗口_厄愿潮声"]

    gate = nodes["读取属性_厄愿潮声"]
    assert "action" not in gate
    assert "max_hit" not in gate  # max_hit 按任务累计，一次任务会打好几局，不能用
    assert gate["recognition"]["type"] == "DirectHit"
    assert gate["next"][-1] == "关闭编队窗口_厄愿潮声"
    for element in ("物理", "火", "雷", "冰", "暗"):
        assert f"主属性_{element}_厄愿潮声" in gate["next"]


def test_team_window_always_reads_roster_first():
    """所有「关闭编队窗口」的入口都要先经过「读取编队」，否则属性拿不到名单。"""
    nodes = dict(_r2_nodes())
    nodes.update(json.loads((_R2_DIR / "Roguelike_2_Event.jsonc").read_text(encoding="utf-8")))
    allowed = {"读取编队_厄愿潮声", "读取属性_厄愿潮声"} | {
        f"主属性_{element}_厄愿潮声" for element in ("物理", "火", "雷", "冰", "暗")
    }
    for name, node in nodes.items():
        nxt = [str(x).replace("[JumpBack]", "") for x in node.get("next") or []]
        if "关闭编队窗口_厄愿潮声" in nxt:
            assert name in allowed, name
    # 战斗卡 / 未知事件这两条链从「读编队」进，而不是直接关窗
    for name in ("战斗事件_厄愿潮声", "困难战斗事件_厄愿潮声", "未知事件_厄愿潮声"):
        if name not in nodes:
            continue
        nxt = [str(x).replace("[JumpBack]", "") for x in nodes[name].get("next") or []]
        assert "读取编队_厄愿潮声" in nxt, name


def test_element_nodes_read_names_on_team_window():
    """主属性_X 直接 OCR 编队窗口里的角色名（ROI 是三条名字 ROI 的并集），名单来自 ROLE_ACTIONS。"""
    from action.basics.selection.types import element_of
    from action.combat.config.LoadSetting import ROLE_ACTIONS

    nodes = _r2_nodes()
    cn_to_en = {"物理": "physical", "火": "fire", "冰": "ice", "雷": "lightning", "暗": "dark"}
    for chinese, element in cn_to_en.items():
        param = nodes[f"主属性_{chinese}_厄愿潮声"]["recognition"]["param"]
        assert nodes[f"主属性_{chinese}_厄愿潮声"]["recognition"]["type"] == "OCR"
        # 并集覆盖 pos1 200..480 / pos2 510..780 / pos3 815..1075，纵向 288..330
        assert param["roi"] == [200, 288, 875, 42]
        want: set[str] = set()
        for key, info in ROLE_ACTIONS.items():
            if element_of(info) != element:
                continue
            want.add(key)
            short = str(info.get("name") or "").strip()
            if short:
                want.add(short)
        assert set(param["expected"]) == want, chinese


def test_element_names_only_cover_five_elements():
    """nihil（终焉等）没有对应的秘藏品文字，不能混进任何一个属性名单。"""
    from action.basics.selection.types import element_of
    from action.combat.config.LoadSetting import ROLE_ACTIONS

    nodes = _r2_nodes()
    names: set[str] = set()
    for chinese in ("物理", "火", "冰", "雷", "暗"):
        names |= set(nodes[f"主属性_{chinese}_厄愿潮声"]["recognition"]["param"]["expected"])
    nihil = {
        n
        for key, info in ROLE_ACTIONS.items()
        if element_of(info) == "nihil"
        for n in (key, str(info.get("name") or "").strip())
        if n
    }
    assert nihil and not (nihil & names)


def test_no_custom_action_left_for_recording():
    """record 模式已经删掉：这个动作只做招募，不再读弹窗写文件。"""
    assert not hasattr(Roguelike2BondRecruit, "_record")
    page = _Page([[("里", MAIN, None), ("B", [], None), ("C", [], None)]])
    page.popup = 0
    _run(page)
    assert B.load_main_bonds() == []  # 没有流水线覆盖也没有缓存时不乱写文件


@pytest.fixture
def _reset_relic(monkeypatch):
    monkeypatch.setattr(B, "_relic_element", "")


def test_pick_does_not_touch_relic_when_pipeline_already_did(_reset_relic):
    """属性由流水线 主属性_X 设置；这里只在流水线没有覆盖（中途重启）时才补设。"""
    page = _Page([[("A", ["狂岚"], None), ("B", [], None), ("C", [], None)]], element="火", refresh=0)
    _run(page)
    assert page.pipeline_overrides == []  # 已经设过，不重复覆盖
    assert B._relic_element == ""


def test_pick_reapplies_relic_priority_from_saved_bonds(_reset_relic):
    B.save_main_bonds(["战刃", "最终审判", "狂岚"], "比安卡")
    page = _run(_Page([[("A", ["狂岚"], None), ("B", [], None), ("C", [], None)]]))
    assert page.pipeline_overrides[0] == B.relic_override("物理")


def test_no_override_without_element(_reset_relic):
    page = _run(_Page([[("A", ["狂岚"], "金色"), ("B", [], None), ("C", [], None)]]))
    assert page.pipeline_overrides == []
