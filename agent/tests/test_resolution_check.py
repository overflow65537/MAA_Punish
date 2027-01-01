import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from logger_component import LoggerComponent
from maa.event_sink import NotificationType
from sink import resolution_check


@pytest.fixture
def run_check(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PI_CLIENT_LANGUAGE", "zh_cn")

    def run(size, entry="矩阵循生", event=NotificationType.Starting):
        controller = SimpleNamespace(cached_image=object(), resolution=size)
        # 在 post_stop 调用时读取宿主输出，验证停止前已经播报。
        messages = []
        tasker = SimpleNamespace(
            controller=controller,
            post_stop=lambda: messages.append(capsys.readouterr().out),
        )
        detail = SimpleNamespace(entry=entry, task_id=1)
        component = LoggerComponent("test_resolution_check")
        monkeypatch.setattr(resolution_check, "logger", component.logger)
        try:
            resolution_check.AspectRatioChecker().on_tasker_task(tasker, event, detail)
        finally:
            component.close()
        assert capsys.readouterr() == ("", "")
        return messages

    return run


@pytest.mark.parametrize(
    "language,window,invalid",
    [
        ("zh_cn", "游戏窗口", "无法获取"),
        ("zh-TW", "遊戲視窗", "無法取得"),
        ("en_us", "game window", "Could not read"),
        ("ja_jp", "ゲームウィンドウ", "取得できません"),
    ],
)
def test_reports_before_stop(
    run_check, monkeypatch, tmp_path, language, window, invalid
):
    monkeypatch.setenv("PI_CLIENT_LANGUAGE", language)
    [message] = run_check((2048, 1280))
    assert len(message.splitlines()) == 1
    assert window in message and "2048x1280" in message and "16:9" in message
    log = next((tmp_path / "debug").glob("custom_*.log")).read_text(encoding="utf-8")
    assert f"ERROR - {message}" in log
    [message] = run_check((0, 0), entry="雾夜镇魂曲")
    assert invalid in message and "16:9" in message


@pytest.mark.parametrize("size", [(0, 720), (1280, -1), (None, 720), None])
def test_unavailable_size_is_reported(run_check, size):
    [message] = run_check(size)
    assert "无法获取" in message and "16:9" in message


def test_missing_translation_still_reports_and_stops(run_check, monkeypatch, tmp_path):
    monkeypatch.setattr(
        resolution_check, "__file__", str(tmp_path / "agent/sink/check.py")
    )
    [message] = run_check((2048, 1280))
    assert "2048x1280" in message and "16:9" in message


@pytest.mark.parametrize("size", [(1920, 1080), (720, 1280), (1366, 768)])
def test_valid_size_is_silent(run_check, size):
    assert run_check(size) == []


def test_skipped_events_do_not_capture_or_report(run_check, monkeypatch):
    read = Mock()
    monkeypatch.setattr(
        resolution_check.AspectRatioChecker, "get_controller_resolution", read
    )
    assert run_check(None, entry="MaaTaskerPostStop") == []
    assert run_check(None, event=NotificationType.Cancelled) == []
    monkeypatch.setattr(sys, "getandroidapilevel", lambda: 30, raising=False)
    assert run_check(None) == []
    read.assert_not_called()
