"""意识重启请求的「重启」：点前等待，没关上只补点一次（秘血不够时按钮点不动，不能无限重试）。"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _r4_nodes() -> dict:
    text = (ROOT / "resource/base/pipeline/Roguelike_4/Roguelike_4.jsonc").read_text(encoding="utf-8")
    return json.loads(re.sub(r"^\s*//.*$", "", text, flags=re.M))


def test_restart_waits_then_retries_once():
    # 2026-12-14 12:29:45 厄愿潮声 BOSS 战：弹窗动画中点「重启」没生效，战斗框架在弹窗上空转
    nodes = _r4_nodes()
    first = nodes["重启_寒境曙光"]
    assert first["pre_delay"] >= 1000
    assert first["next"] == ["重启_再点一次_寒境曙光", "空任务"]
    again = nodes["重启_再点一次_寒境曙光"]
    assert again["recognition"]["param"]["all_of"] == ["重启_寒境曙光"]  # 语言包覆盖跟着走
    assert again["pre_delay"] >= 1000
    assert "next" not in again  # 只补一次，交回调用方的战斗失败 / 放弃节点
