"""UID 模块的接入方式：入口不改，只在入口节点的 next 首位挂 ``[JumpBack]检查UID``。

范围写死在这里：只有真正消费 box_cache 的任务才接；多加一个就多一次开个人主页。

接线放在 pipeline 的入口节点上（不放在任务的 ``pipeline_override``）：``next`` 是
替换语义，任务里重写一遍就要把整个 next 列表抄一遍，抄漏一个节点整条任务链就断了。
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
PIPELINE_ROOT = REPO_ROOT / "resource" / "base" / "pipeline"
TASKS_DIR = REPO_ROOT / "tasks"

UID_ENTRY = "[JumpBack]检查UID"

# 消费 box_cache 的任务：entry 保持原任务入口，入口节点的 next 首位挂 UID 模块。
CACHE_TASKS = {
    "幻痛囚笼": ("Phantom_Pain_Cage.jsonc", "幻痛囚笼"),
    "纷争战区": ("War_Zone.jsonc", "纷争战区"),
    "历战映射": ("HighRankMapping.jsonc", "历战映射"),
    "自动主线": ("Auto_Main_Story/Main.json", "自动主线"),
    "手动更新角色缓存": ("Role_Selection.jsonc", "缓存角色"),
}

# 明确不接的：跟 UID / 缓存无关。
NO_UID_TASKS = ("拟真围剿", "诺曼复兴战", "刷A级碎片", "进入游戏")


def _strip_jsonc(text: str) -> str:
    """复用仓库自带的 JSONC 去注释实现。"""
    path = REPO_ROOT / "tools" / "gen_select_role_i18n.py"
    spec = importlib.util.spec_from_file_location("gen_select_role_i18n", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.strip_jsonc(text)


def _nodes(relative: str) -> dict:
    return json.loads(
        _strip_jsonc((PIPELINE_ROOT / relative).read_text(encoding="utf-8"))
    )


def _tasks() -> dict[str, dict]:
    out: dict[str, dict] = {}
    for path in sorted(TASKS_DIR.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        for task in data.get("task", []):
            out[task["name"]] = task
    return out


class TestTaskScope:
    def test_cache_tasks_keep_their_own_entry(self):
        tasks = _tasks()
        for name, (_file, node) in CACHE_TASKS.items():
            assert name in tasks, f"任务不存在: {name}"
            assert tasks[name].get("entry") == node, (
                f"{name} 的 entry 应是 {node}，实际是 {tasks[name].get('entry')}"
            )

    def test_uid_hangs_off_entry_next_first(self):
        for name, (relative, node) in CACHE_TASKS.items():
            nodes = _nodes(relative)
            assert node in nodes, f"{relative} 里没有节点 {node}"
            next_list = nodes[node].get("next") or []
            assert next_list[:1] == [UID_ENTRY], (
                f"{name} 的 {node}.next 首位应是 {UID_ENTRY}，实际是 {next_list[:1]}"
            )

    def test_nobody_overrides_check_uid(self):
        """检查UID 的分发在 pipeline 里，任务 override 它会整条覆盖掉。"""
        tasks = _tasks()
        for name, task in tasks.items():
            override = task.get("pipeline_override") or {}
            assert "检查UID" not in override, f"{name} 不该 override 检查UID"
            assert task.get("entry") != "检查UID", f"{name} 不该以检查UID为 entry"

    def test_unrelated_tasks_stay_untouched(self):
        tasks = _tasks()
        for name in NO_UID_TASKS:
            assert name in tasks, f"任务不存在: {name}"
            assert tasks[name].get("entry") != "检查UID"

    def test_check_uid_falls_back_to_main_menu(self):
        """不在主界面时先 [JumpBack]返回主菜单，回来重扫找入口。"""
        nodes = _nodes("UID.jsonc")
        next_list = nodes["检查UID"]["next"]

        assert next_list[0] == "个人主页_找入口"
        assert "[JumpBack]返回主菜单" in next_list
