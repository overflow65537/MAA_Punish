"""UID 检查的任务范围：只有真正消费 box_cache 的任务才挂「检查UID」。

范围写死在这里，防止以后有人给无关任务也挂上——每挂一个就多一次开个人主页。
"""

from __future__ import annotations

import json
from pathlib import Path

TASKS_DIR = Path(__file__).resolve().parents[2] / "tasks"

# 消费 box_cache 的任务：入口必须是「检查UID」。
CACHE_TASKS = {
    "幻痛囚笼": "幻痛囚笼",
    "纷争战区": "纷争战区",
    "历战映射": "历战映射",
    "自动主线": "自动主线",
    "手动更新角色缓存": "缓存角色",
}

# 明确不挂的：跟 UID / 缓存无关。
NO_UID_TASKS = ("拟真围剿", "诺曼复兴战", "刷A级碎片", "进入游戏")


def _tasks() -> dict[str, dict]:
    out: dict[str, dict] = {}
    for path in sorted(TASKS_DIR.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        for task in data.get("task", []):
            out[task["name"]] = task
    return out


def _entry_of(task: dict) -> str:
    return str(task.get("entry") or "")


class TestTaskScope:
    def test_cache_tasks_use_check_uid_entry(self):
        tasks = _tasks()
        for name in CACHE_TASKS:
            assert name in tasks, f"任务不存在: {name}"
            assert _entry_of(tasks[name]) == "检查UID", (
                f"{name} 的 entry 应是「检查UID」，实际是 {_entry_of(tasks[name])}"
            )

    def test_check_uid_next_points_to_original_entry(self):
        tasks = _tasks()
        for name, original in CACHE_TASKS.items():
            override = tasks[name].get("pipeline_override") or {}
            assert "检查UID" in override, f"{name} 缺 pipeline_override.检查UID"
            assert override["检查UID"].get("next") == [original], (
                f"{name} 的 检查UID.next 应指向 {original}"
            )

    def test_other_tasks_do_not_use_check_uid_entry(self):
        tasks = _tasks()
        for name in NO_UID_TASKS:
            assert name in tasks, f"任务不存在: {name}"
            assert _entry_of(tasks[name]) != "检查UID", (
                f"{name} 不该以「检查UID」为 entry"
            )

    def test_startup_warms_up_instead_of_entry(self):
        """「进入游戏」不改 entry，只在 检查主界面2.next 里插预热。"""
        tasks = _tasks()
        startup = tasks["进入游戏"]
        assert _entry_of(startup) == "启动"

        override = startup.get("pipeline_override") or {}
        next_list = (override.get("检查主界面2") or {}).get("next") or []
        assert "预热UID" in next_list
        assert next_list.index("预热UID") == 0

    def test_only_expected_tasks_use_check_uid(self):
        """全局扫描：挂「检查UID」的只有白名单里那几个。"""
        tasks = _tasks()
        actual = {name for name, task in tasks.items() if _entry_of(task) == "检查UID"}
        assert actual == set(CACHE_TASKS), f"多余的 / 缺少的任务: {actual ^ set(CACHE_TASKS)}"
