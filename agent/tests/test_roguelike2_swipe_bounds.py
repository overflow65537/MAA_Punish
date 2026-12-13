"""厄愿潮声用到的滑动坐标都在 1280x720 画面内；关编队窗口没关上会重点。

2026-12-11：「反向滑动_厄愿潮声」终点 x=1280 越界，PC 端 Win32 拒绝滑动、动作失败 →
返回主菜单终止整局（选「远征队」时一天 7 次）；「关闭编队窗口_战区」点一次没关上，
3 秒后同样走返回主菜单（BOSS 战前丢局）。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from test_support.r2_pipeline import r2_files

PIPE = Path(__file__).resolve().parents[2] / "resource/base/pipeline"
FILES = (*r2_files(), "Auto_Battle/Team_Roster.jsonc")


def _load(name: str) -> dict:
    text = (PIPE / name).read_text(encoding="utf-8")
    return json.loads(re.sub(r"^\s*//.*$", "", text, flags=re.M))


def test_swipe_points_inside_screen():
    # 厄愿潮声的节点按功能分在多个文件里：目录读空了说明拆分/改名把扫描清单弄丢了
    assert r2_files(), "Roguelike_2 目录里没有 pipeline 文件"
    bad = []
    for name in FILES:
        # 文件被改名/挪走时这里必须炸，不能静默跳过——少扫一个文件等于少一张安全网
        assert (PIPE / name).is_file(), f"滑动坐标扫描清单里的文件不存在: {name}"
        for node, data in _load(name).items():
            action = data.get("action") if isinstance(data, dict) else None
            if not isinstance(action, dict) or action.get("type") != "Swipe":
                continue
            param = action.get("param", {})
            for key in ("begin", "end"):
                pt = param.get(key)
                if isinstance(pt, list) and len(pt) == 2:
                    x, y = pt
                    if not (0 <= x <= 1279 and 0 <= y <= 719):
                        bad.append((name, node, key, pt))
    assert bad == []


def test_close_team_window_retries_itself_first():
    node = _load("Auto_Battle/Team_Roster.jsonc")["关闭编队窗口_战区"]
    assert node["next"][0] == "关闭编队窗口_战区"
    assert "点击作战开始" in node["next"]
    assert node.get("pre_delay", 0) >= 500
