"""自动主线章节多选框：attach 通道 + 章节识别列表收窄。

改到的东西必须三处闭合，所以除了动作本身的单测，这里还断言：

- 选项 ``章节选择_自动主线`` 的 case 名 == ``检查需要进入的关卡.next`` ==
  ``检查需要进入的关卡_章节名`` 的 expected（后者是前者的 ``\\s*`` 形式）；
- 选项挂在 ``自动主线`` 任务的 option 列表上，默认全选、至少选一章；
- ``自动主线`` 节点的 action 是 Custom ``MainStoryChapterSelect``，且在
  ``agent_file.py`` 里注册过。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from action.basics.MainStoryChapterSelect import (
    LIST_NODE,
    SOURCE_NODE,
    TARGET_NODE,
    MainStoryChapterSelect,
    chapter_key,
    chapter_pattern,
)
from test_support.fakes import FakeContext

ROOT = Path(__file__).resolve().parents[2]
TASK_PATH = ROOT / "tasks" / "自动主线.json"
MAIN_PATH = ROOT / "resource" / "base" / "pipeline" / "Auto_Main_Story" / "Main.json"
AGENT_FILE = ROOT / "agent" / "agent_file.py"

OPTION_NAME = "章节选择_自动主线"
ACTION_NAME = "MainStoryChapterSelect"

# 单测用的假章节，不必和真实章节表一致
CHAPTERS = ["09_黑星坠落", "10_永久列车", "28_络勾陈", "44_流光抛诸寰宇"]


def _strip_jsonc(text: str) -> str:
    """去掉 // 与 /* */ 注释（保留字符串里的内容）。"""
    out: list[str] = []
    index = 0
    state = 0  # 0=正常 1=字符串 2=转义
    while index < len(text):
        char = text[index]
        if state == 0:
            if char == '"':
                out.append(char)
                state = 1
                index += 1
            elif text[index : index + 2] == "//":
                while index < len(text) and text[index] != "\n":
                    index += 1
            elif text[index : index + 2] == "/*":
                index += 2
                while index + 1 < len(text) and text[index : index + 2] != "*/":
                    index += 1
                index += 2
            else:
                out.append(char)
                index += 1
        elif state == 1:
            out.append(char)
            if char == "\\":
                state = 2
            elif char == '"':
                state = 0
            index += 1
        else:
            out.append(char)
            state = 1
            index += 1
    return "".join(out)


def _load_main() -> dict:
    return json.loads(_strip_jsonc(MAIN_PATH.read_text(encoding="utf-8")))


def _load_task() -> dict:
    return json.loads(TASK_PATH.read_text(encoding="utf-8"))


def _context(enabled: list[str] | None = None) -> FakeContext:
    node_data = {
        # 真框架 get_node_data() 的 next 是 PipelineDumper 的节点对象，不是字符串列表
        LIST_NODE: {
            "next": [
                {"name": key, "jump_back": False, "anchor": False}
                for key in CHAPTERS
            ]
            + [{"name": "继续打开", "jump_back": True, "anchor": False}]
        },
        TARGET_NODE: {
            "recognition": {
                "type": "OCR",
                "param": {
                    "expected": [chapter_pattern(key) for key in CHAPTERS],
                    "replace": ["子", "孑"],
                }
            }
        },
    }
    if enabled is not None:
        node_data[SOURCE_NODE] = {"attach": dict.fromkeys(enabled, True)}
    return FakeContext(node_data=node_data)


def _run(context: FakeContext) -> bool:
    return MainStoryChapterSelect().run(context, None).success


def _expected(context: FakeContext) -> list[str]:
    param = context.get_node_data(TARGET_NODE)["recognition"]["param"]
    return list(param["expected"])


class TestChapterSelectAction:
    def test_only_checked_chapters_stay_in_expected(self) -> None:
        context = _context(["10_永久列车", "44_流光抛诸寰宇"])

        assert _run(context) is True
        assert _expected(context) == [
            chapter_pattern("10_永久列车"),
            chapter_pattern("44_流光抛诸寰宇"),
        ]

    def test_other_recognition_fields_are_kept(self) -> None:
        context = _context(["28_络勾陈"])

        _run(context)

        recognition = context.get_node_data(TARGET_NODE)["recognition"]
        assert recognition["type"] == "OCR"
        assert recognition["param"]["replace"] == ["子", "孑"]

    def test_expected_follows_chapter_order_not_attach_order(self) -> None:
        context = _context(["44_流光抛诸寰宇", "09_黑星坠落"])

        _run(context)

        assert _expected(context) == [
            chapter_pattern("09_黑星坠落"),
            chapter_pattern("44_流光抛诸寰宇"),
        ]

    def test_all_checked_leaves_list_untouched(self) -> None:
        context = _context(CHAPTERS)

        assert _run(context) is True
        assert context.pipeline_overrides == []

    def test_missing_attach_leaves_list_untouched(self) -> None:
        context = _context()  # 没走选项：没有 attach

        assert _run(context) is True
        assert context.pipeline_overrides == []

    def test_unknown_chapters_leave_list_untouched(self) -> None:
        context = _context(["99_不存在的章节"])

        assert _run(context) is True
        assert context.pipeline_overrides == []

    def test_rerun_recomputes_from_chapter_list(self) -> None:
        """先只勾一章，再加勾一章：识别列表要能重新变长。"""
        context = _context(["09_黑星坠落"])
        _run(context)
        assert len(_expected(context)) == 1

        context.get_node_data(SOURCE_NODE)["attach"]["28_络勾陈"] = True
        assert _run(context) is True
        assert _expected(context) == [
            chapter_pattern("09_黑星坠落"),
            chapter_pattern("28_络勾陈"),
        ]

    def test_falls_back_to_expected_when_next_missing(self) -> None:
        context = _context(["28_络勾陈"])
        context.get_node_data(LIST_NODE)["next"] = []

        assert _run(context) is True
        assert _expected(context) == [chapter_pattern("28_络勾陈")]

    def test_framework_dump_next_objects_are_parsed(self) -> None:
        """真框架 dump 的 next 项是 {name, jump_back, anchor} 对象。"""
        context = _context(["10_永久列车"])

        assert MainStoryChapterSelect._chapter_order(context) == CHAPTERS
        assert _run(context) is True
        assert _expected(context) == [chapter_pattern("10_永久列车")]

    def test_plain_string_next_is_still_supported(self) -> None:
        context = _context(["10_永久列车"])
        context.get_node_data(LIST_NODE)["next"] = [*CHAPTERS, "[JumpBack]继续打开"]

        assert MainStoryChapterSelect._chapter_order(context) == CHAPTERS
        assert _run(context) is True
        assert _expected(context) == [chapter_pattern("10_永久列车")]


class TestChapterOptionWiring:
    """选项 / 任务 / 节点 / 注册 四处必须对得上。"""

    def test_option_cases_match_chapter_list(self) -> None:
        main = _load_main()
        chapters = [
            key
            for key in main[LIST_NODE]["next"]
            if not str(key).startswith("[")
        ]
        expected = main[TARGET_NODE]["recognition"]["param"]["expected"]
        cases = _load_task()["option"][OPTION_NAME]["cases"]

        assert [case["name"] for case in cases] == chapters
        assert [chapter_pattern(key) for key in chapters] == expected

    def test_every_case_writes_its_own_attach_key(self) -> None:
        cases = _load_task()["option"][OPTION_NAME]["cases"]

        for case in cases:
            attach = case["pipeline_override"][SOURCE_NODE]["attach"]
            assert attach == {case["name"]: True}

    def test_option_defaults_check_everything(self) -> None:
        option = _load_task()["option"][OPTION_NAME]

        assert option["type"] == "checkbox"
        assert option["min_count"] == 1
        assert option["default_case"] == [case["name"] for case in option["cases"]]

    def test_task_registers_option(self) -> None:
        task = _load_task()["task"][0]

        assert task["name"] == "自动主线"
        assert OPTION_NAME in task["option"]

    def test_entry_node_uses_custom_action(self) -> None:
        node = _load_main()[SOURCE_NODE]

        assert node["action"]["type"] == "Custom"
        assert node["action"]["param"]["custom_action"] == ACTION_NAME

    def test_custom_action_is_registered(self) -> None:
        assert f'@AgentServer.custom_action("{ACTION_NAME}")' in AGENT_FILE.read_text(
            encoding="utf-8"
        )


@pytest.mark.parametrize(
    ("key", "pattern"),
    [
        ("09_黑星坠落", r"09\s*黑星坠落"),
        ("ER00_游云鲸梦", r"ER00\s*游云鲸梦"),
        ("44_流光抛诸寰宇", r"44\s*流光抛诸寰宇"),
    ],
)
def test_chapter_key_pattern_roundtrip(key: str, pattern: str) -> None:
    assert chapter_pattern(key) == pattern
    assert chapter_key(pattern) == key
