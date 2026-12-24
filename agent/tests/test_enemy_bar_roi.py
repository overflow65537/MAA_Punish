"""守卫敌方血条 ROI：右缘不能伸进囚笼结算页白字区。

满血基线（1280x720 原生画面）约 2806 个白色像素；囚笼结算页
「保存分数」等白字落在 x811..879 / y49..65，共 314 个纯白像素，正好落在
血条轨道右段。2026-12-15 曾把「检查敌方血条」ROI 宽度从 491 收到 400
（右缘 789）避开它，12-19 改避让布局偏移时又扩回 491，导致结算页被当成
血条、界面轴丢失也不退战。这里直接报错，防止 ROI 再越界。
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PIPELINE = (
    ROOT / "resource" / "base" / "pipeline" / "Auto_Battle" / "Auto_Battle.jsonc"
)
ENEMY_BAR_NODE = "检查敌方血条"
# 囚笼结算页白字 bbox x811..879 / y49..65（issue 附件 1280x720 截图实测）。
SETTLEMENT_TEXT_X = 811
# 上一版修复宽 400：389 + 400 = 789，离白字左缘还留 21px 余量。
SAFE_RIGHT_EDGE = 790


def _pipeline_nodes() -> dict[str, dict]:
    """读 Auto_Battle.jsonc 的节点表（复用仓库自带的 JSONC 去注释实现）。"""
    path = ROOT / "tools" / "gen_select_role_i18n.py"
    spec = importlib.util.spec_from_file_location("gen_select_role_i18n", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    raw = PIPELINE.read_text(encoding="utf-8")
    return json.loads(module.strip_jsonc(raw))


def test_enemy_bar_roi_stays_out_of_settlement_text():
    """血条 ROI 右缘越过安全界就直接报错，别让结算白字再次混进血量像素。"""
    node = _pipeline_nodes()[ENEMY_BAR_NODE]
    roi = node["recognition"]["param"]["roi"]
    x, _, width, _ = (int(v) for v in roi)
    right = x + width
    if right > SAFE_RIGHT_EDGE:
        raise AssertionError(
            f"{ENEMY_BAR_NODE} 的 ROI 越界: {roi} 右缘 {right} > 安全界 "
            f"{SAFE_RIGHT_EDGE}；x>={SETTLEMENT_TEXT_X} 是囚笼结算页白字区，"
            "会再次把白字误认成敌方血条"
        )
