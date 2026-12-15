"""新选人链的 pipeline 结构断言（纯 JSON，不需要真机）。

这些约定只有读 pipeline 才能验证，单测抓不到：

- 全资源里 next / on_error / all_of 的节点引用都能解析（改名/删节点立刻报错）；
- 编入之后到落账之前有一次"已回到编队页"的复核（R14）；
- 账本清零点挂在清除队伍之后（R15 / N6）；
- 囚笼的 cage / element 写在选人节点和计划节点上（而不是旧节点）。

``on_error`` 的语义（MaaFramework PipelineTask）：``next`` 列表全部没命中时，回到
**当前节点**的 on_error；所以"编入_X → 写色位_X"这种结构里，失败出口写在 编入_X 上。
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
BASE_PIPELINE = REPO_ROOT / "resource" / "base" / "pipeline"


def _strip_jsonc():
    path = REPO_ROOT / "tools" / "gen_select_role_i18n.py"
    spec = importlib.util.spec_from_file_location("gen_select_role_i18n", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module.strip_jsonc


def _load_all() -> dict[str, dict]:
    strip = _strip_jsonc()
    nodes: dict[str, dict] = {}
    paths = sorted(BASE_PIPELINE.rglob("*.jsonc")) + sorted(BASE_PIPELINE.rglob("*.json"))
    for path in paths:
        data = json.loads(strip(path.read_text(encoding="utf-8")))
        assert isinstance(data, dict), f"{path} 不是节点字典"
        for name, node in data.items():
            assert name not in nodes, f"节点重复定义: {name}（{path}）"
            nodes[name] = node
    return nodes


def _refs(value) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        out: list[str] = []
        for item in value:
            out.extend(_refs(item))
        return out
    if isinstance(value, dict):
        name = value.get("name")
        return [name] if isinstance(name, str) else []
    return []


def _bare(name: str) -> str:
    for prefix in ("[JumpBack]", "[Anchor]"):
        if name.startswith(prefix):
            return name[len(prefix) :]
    return name


@pytest.fixture(scope="module")
def nodes() -> dict[str, dict]:
    return _load_all()


def _anchor_names(node: dict) -> set[str]:
    """节点声明的锚点名；三种写法：字符串 / 字符串数组 / {锚点名: 目标节点}。"""
    raw = node.get("anchor")
    if not raw:
        return set()
    if isinstance(raw, str):
        return {raw}
    if isinstance(raw, list):
        return {item for item in raw if isinstance(item, str)}
    if isinstance(raw, dict):
        return {key for key in raw}
    return set()


class TestReferences:
    def test_next_and_on_error_resolve(self, nodes):
        missing: list[str] = []
        for name, node in nodes.items():
            for key in ("next", "on_error", "interrupt"):
                for ref in _refs(node.get(key)):
                    if not ref.startswith("[Anchor]") and _bare(ref) not in nodes:
                        missing.append(f"{name}.{key} → {_bare(ref)}")

        assert missing == [], f"悬空节点引用: {missing[:20]}（共 {len(missing)}）"

    def test_anchor_refs_point_to_anchor_nodes(self, nodes):
        declared = {anchor for node in nodes.values() for anchor in _anchor_names(node)}
        dangling = [
            f"{name}.{key} → [Anchor]{_bare(ref)}"
            for name, node in nodes.items()
            for key in ("next", "on_error")
            for ref in _refs(node.get(key))
            if ref.startswith("[Anchor]") and _bare(ref) not in declared
        ]

        assert dangling == [], f"[Anchor] 指向未声明的锚点: {dangling[:20]}"

    def test_anchor_targets_exist(self, nodes):
        """对象写法 ``{"锚名": "目标节点"}`` 的目标必须是真的节点，否则解析出来是空动作。"""
        missing = [
            f"{name}.anchor[{anchor}] → {target}"
            for name, node in nodes.items()
            if isinstance(node.get("anchor"), dict)
            for anchor, target in node["anchor"].items()
            if target and target not in nodes
        ]

        assert missing == [], f"anchor 目标节点不存在: {missing[:20]}"


class TestSelectChain:
    @pytest.mark.parametrize("slot", ["R", "Y", "B"])
    def test_write_slot_only_verifies_battle_prep_page(self, nodes, slot):
        """写色位节点只做"回到编队页"的复核，不再往「战斗队伍色位」写账。"""
        node = nodes[f"写色位_{slot}"]

        assert node["recognition"]["type"] == "And"
        assert node["recognition"]["param"]["all_of"] == ["作战开始识别"]
        assert "action" not in node

    @pytest.mark.parametrize(("slot", "expected"), [("R", None), ("Y", "返回_为下一位"), ("B", "返回_收尾")])
    def test_confirm_failure_exits(self, nodes, slot, expected):
        """编入没确认时的出口：R 直接失败（继承 Default），Y 跳过，B 收场。"""
        on_error = nodes[f"编入_{slot}"].get("on_error")

        assert on_error == ([expected] if expected else None)

    @pytest.mark.parametrize("slot", ["R", "Y", "B"])
    def test_join_closes_both_popups(self, nodes, slot):
        """编入会弹两个确认框（未拥有该成员 / 战斗力），都得能点掉再复核。

        「未拥有」排在前面：它是带正文 OCR 的精确判断；「战斗力」只认左下角
        的「取消」，属于兜底，放最后，避免抢在精确判断前面误点。
        """
        nexts = nodes[f"编入_{slot}"]["next"]

        assert "[JumpBack]关闭未拥有人物提示" in nexts
        assert "[JumpBack]关闭战斗力提示" in nexts
        assert nexts.index("[JumpBack]关闭未拥有人物提示") < nexts.index(
            "[JumpBack]关闭战斗力提示"
        )

    def test_roguelike_join_closes_popups(self, nodes):
        """肉鸽 1/2/4 的编入以前只有「肉鸽_写色位」，弹窗一挡就只能超时（2026-12-04 真机）。"""
        assert nodes["肉鸽_编入"]["next"] == [
            "肉鸽_写色位",
            "[JumpBack]关闭未拥有人物提示",
            "[JumpBack]关闭战斗力提示",
            "肉鸽_编入",  # 2026-12-10：点击前等 1.5 秒，按钮还在就直接跳回自己再点一次（不用 JumpBack）
        ]

    def test_matrix_join_closes_popups(self, nodes):
        """矩阵循生两个编入节点同样会被「标记提示」挡住（它们只有自身重试，没别的出口）。

        弹窗必须排在自身重试前面：蒙版挡着的时候，重试也只是对着白屏再点一次。
        """
        for name in ("矩阵_编入_事件", "编入_矩阵循生"):
            nexts = nodes[name]["next"]

            assert "[JumpBack]关闭未拥有人物提示" in nexts, name
            assert "[JumpBack]关闭战斗力提示" in nexts, name
            assert nexts.index("[JumpBack]关闭未拥有人物提示") < nexts.index(name), name

    def test_roguelike_write_slot_requires_battle_prep_page(self, nodes):
        node = nodes["肉鸽_写色位"]

        assert node["recognition"]["type"] == "And"
        assert node["recognition"]["param"]["all_of"] == ["作战开始识别"]
        assert "action" not in node

    def test_team_roster_is_cleared_before_slots(self, nodes):
        """账本在每轮选人开头清零，否则上一轮的 Y/B 会残留（R15 / N6）。"""
        clear = nodes["清零队伍色位"]
        assert clear["action"]["param"]["custom_action"] == "Override"
        params = clear["action"]["param"]["custom_action_param"]["patch"]

        assert params["战斗队伍色位"]["attach"] == {
            "R": "",
            "Y": "",
            "B": "",
            "names": {"R": "", "Y": "", "B": ""},
            "source": "",
        }
        assert params["计划队伍"]["attach"] == {"planned": False}
        assert nodes["清除队伍"]["next"] == ["清零队伍色位"]
        assert "队伍净空_红" in nodes["清零队伍色位"]["next"]


class TestCageChannel:
    """囚笼：cage 写在选人节点上（三人位都算），element 写在计划节点上。"""

    def _cage_nodes(self, nodes):
        return {
            name: node
            for name, node in nodes.items()
            if name.startswith("查看Boss_") or name == "查看终极区Boss"
        }

    def test_every_cage_node_sets_all_three_slots(self, nodes):
        cage_nodes = self._cage_nodes(nodes)

        assert len(cage_nodes) == 9
        for name, node in cage_nodes.items():
            params = node["action"]["param"]["custom_action_param"]["patch"]
            for slot in ("R", "Y", "B"):
                assert params[f"选人_{slot}"]["attach"] == {"cage": True}, f"{name} 漏了 {slot}"

    def test_element_is_written_for_elemental_bosses(self, nodes):
        expected = {
            "查看Boss_冰队": "ice",
            "查看Boss_暗队": "dark",
            "查看Boss_火队": "fire",
            "查看Boss_物队": "physical",
            "查看Boss_雷队": "lightning",
            "查看终极区Boss": "",
        }

        for name, element in expected.items():
            params = nodes[name]["action"]["param"]["custom_action_param"]["patch"]
            assert params["计划队伍"]["attach"] == {"element": element}, name

    def test_war_zone_writes_element_to_plan_node(self, nodes):
        expected = {
            "查看地图_空区": "nihil",
            "查看地图_火区": "fire",
            "查看地图_暗区": "dark",
            "查看地图_雷区": "lightning",
            "查看地图_物理区": "physical",
            "查看地图_冰区": "ice",
            "查看地图_特性区": "",
        }

        for name, element in expected.items():
            params = nodes[name]["action"]["param"]["custom_action_param"]["patch"]
            assert params["计划队伍"]["attach"] == {"element": element}, name
            assert "选择角色程序" not in params, f"{name} 还在写旧节点"

    def test_legacy_node_has_no_cage_or_element(self, nodes):
        """旧节点只留给肉鸽 1/2/4 当 @weight 入口，不该再承载 cage/element。"""
        attach = nodes["选择角色程序"]["attach"]

        assert "cage" not in attach
        assert "need_element" not in attach

    def test_legacy_node_picks_by_weight(self, nodes):
        """肉鸽先按角色权重（代数）挑人，不是按战力最大值。"""
        assert nodes["选择角色程序"]["attach"]["pick"] == "@weight"


class TestStaminaFallback:
    """耐力不足不再整体失败，而是换下一个候选（上限 2 次）。"""

    @pytest.mark.parametrize("slot", ["R", "Y", "B"])
    def test_pick_failure_also_swaps(self, nodes, slot):
        """预检读到 0 会让选人失败，这时也要换人，而不是跳过/中止。"""
        assert nodes[f"选人_{slot}"]["on_error"] == [f"换人_{slot}"]

    @pytest.mark.parametrize("slot", ["R", "Y", "B"])
    def test_join_failure_first_tries_stamina_node(self, nodes, slot):
        assert nodes[f"编入_{slot}"]["next"][0] == f"耐力不足_{slot}"

    @pytest.mark.parametrize("slot", ["R", "Y", "B"])
    def test_stamina_node_closes_popup_and_swaps(self, nodes, slot):
        node = nodes[f"耐力不足_{slot}"]
        swap = nodes[f"换人_{slot}"]

        assert node["recognition"]["param"]["expected"] == "挑战角色耐力不足"
        assert node["action"]["type"] == "Click"
        assert node["next"] == [f"换人_{slot}"]
        assert swap["action"]["param"]["custom_action"] == "NextCandidate"
        assert swap["action"]["param"]["custom_action_param"]["slot"] == slot
        assert swap["action"]["param"]["custom_action_param"]["source"] == f"选人_{slot}"
        assert swap["action"]["param"]["custom_action_param"]["max_tries"] == 2

    @pytest.mark.parametrize(("slot", "expected"), [("Y", "返回_为下一位"), ("B", "返回_收尾")])
    def test_swap_exhausted_exits(self, nodes, slot, expected):
        assert nodes[f"换人_{slot}"]["on_error"] == [expected]

    def test_swap_returns_to_selection_page(self, nodes):
        """弹窗关掉后可能停在编队页：先尝试重开列表，已经在选人页就直接重选。"""
        assert nodes["换人_R"]["next"] == ["重开_R", "选人_R"]
        assert nodes["重开_R"]["next"] == ["选人_R", "重开_R"]
        assert nodes["换人_Y"]["next"] == ["打开黄位_选人", "选人_Y"]
        assert nodes["换人_B"]["next"] == ["打开蓝位_选人", "选人_B"]

    def test_next_candidate_is_registered(self):
        source = (REPO_ROOT / "agent" / "agent_file.py").read_text(encoding="utf-8")

        assert 'custom_action("NextCandidate")' in source


@pytest.fixture(scope="module")
def cage_nodes() -> dict[str, dict]:
    """只看囚笼文件：战区/主线也用「战斗结束」，那里没有次数。"""
    strip = _strip_jsonc()
    path = BASE_PIPELINE / "Phantom_Pain_Cage.jsonc"
    return json.loads(strip(path.read_text(encoding="utf-8")))


class TestCageCharge:
    """次数在「战斗结束/保存分数」那一屏扣（真机口径：只有打完才 -1）。"""

    def test_charge_node_sits_before_save(self, nodes):
        node = nodes["战斗结束_扣次数"]

        assert node["recognition"]["type"] == "And"
        assert node["recognition"]["param"]["all_of"] == ["战斗结束_颜色", "战斗结束_文字"]
        assert node["action"]["param"]["custom_action"] == "ConsumeCage"
        assert node["next"] == ["战斗结束"]  # 先扣、再点保存

    def test_every_cage_battle_end_goes_through_charge(self, cage_nodes):
        for name in ("执行A区", "执行B区", "执行C区", "没打满", "囚笼作战程序"):
            refs = [_bare(r) for r in _refs(cage_nodes[name].get("next"))]

            assert "战斗结束_扣次数" in refs, f"{name} 没走扣次数节点"

    def test_direct_battle_end_reference_is_gone(self, cage_nodes):
        """旧的直接跳「战斗结束」会绕过扣次数；除了扣次数节点自己，谁都不该再直连。"""
        offenders = [
            name
            for name, node in cage_nodes.items()
            if name != "战斗结束_扣次数"
            and "战斗结束" in [_bare(r) for r in _refs(node.get("next"))]
        ]

        assert offenders == [], f"这些节点绕过了扣次数: {offenders}"

    def test_round_reset_clears_charged_flag(self, nodes):
        params = nodes["清零队伍色位"]["action"]["param"]["custom_action_param"]["patch"]

        assert params["战斗结束_扣次数"]["attach"] == {"charged": False}

    def test_consume_cage_is_registered(self):
        source = (REPO_ROOT / "agent" / "agent_file.py").read_text(encoding="utf-8")

        assert 'custom_action("ConsumeCage")' in source


class TestScanAndPlan:

    def test_scan_node_defaults(self, nodes):
        attach = nodes["扫描角色"]["attach"]

        assert attach["read_cage"] is False  # 由选人节点的 cage 兜底
        assert attach["restore_top"] is False
        assert attach["max_pages"] >= 1

    def test_scan_node_reminds_once_with_localized_focus(self, nodes):
        """首次扫 / 缓存过期重扫时提醒一次：提醒只跟着扫描节点走。"""
        assert nodes["扫描角色"]["focus"] == {
            "Node.Recognition.Succeeded": "$focus.扫描角色"
        }
        # 检查节点只负责判断，提醒挂在真正扫描的节点上，免得一次重扫弹两条。
        assert "focus" not in nodes["检查box缓存"]

        missing = [
            lang
            for lang in ("zh_cn", "zh_tw", "ja_jp", "en_us")
            if not str(
                json.loads(
                    (REPO_ROOT / "i18n" / f"{lang}.json").read_text(encoding="utf-8")
                ).get("focus.扫描角色", "")
            ).strip()
        ]
        assert missing == [], f"这些语言缺 focus.扫描角色 文案: {missing}"

    def test_plan_node_defaults(self, nodes):
        attach = nodes["计划队伍"]["attach"]

        assert attach["element"] == ""
        assert attach["need_cage"] is False  # 由选人节点的 cage 兜底
        assert attach["size"] == 3
        # 缓存前缀不落在业务节点上：UID 模块写自己的数据节点，消费方来读
        assert "cache_prefix" not in attach
        assert "cache_prefix" not in nodes["扫描角色"]["attach"]
