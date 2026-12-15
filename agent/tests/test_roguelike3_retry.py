"""矩阵循生（Roguelike_3）点太快时的等待与重试：保存队伍调整、地图卡片、读名单前认弹窗、终止确认框。"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _r3_nodes() -> dict:
    text = (ROOT / "resource/base/pipeline/Roguelike_3/Roguelike_3.jsonc").read_text(encoding="utf-8")
    return json.loads(re.sub(r"^\s*//.*$", "", text, flags=re.M))


def test_save_team_adjust_waits_and_retries():
    # 16:40:10 弹窗刚开 0.3 秒就点保存没生效，next 没有自己 → 22 秒超时 → 重启游戏、终止整局
    node = _r3_nodes()["矩阵_保存队伍调整"]
    assert node["pre_delay"] >= 1000
    assert node["next"][-1] == "矩阵_保存队伍调整"
    # 原来的三个出口都还在、排在自己前面
    assert node["next"][:3] == ["开始演算", "确定编队_矩阵循生", "事件完成_矩阵循生"]


MAP_CARDS = ("进入物归新主_矩阵循生", "异度投影_矩阵循生", "对话事件_矩阵循生", "战斗事件_矩阵循生")


def _r3_all() -> dict:
    nodes = _r3_nodes()
    text = (ROOT / "resource/base/pipeline/Roguelike_3/RogueLike_3_Event.jsonc").read_text(encoding="utf-8")
    nodes.update(json.loads(re.sub(r"^\s*//.*$", "", text, flags=re.M)))
    return nodes


def test_map_cards_wait_and_retry():
    # 18:23 转场后 0.7 秒点「贴心搭档」没选中 → 20 秒超时 → 终止整局。点前等、点后等、next 末尾带自己（同厄愿潮声 #219）
    nodes = _r3_all()
    for name in (*MAP_CARDS, "商店_矩阵循生"):
        node = nodes[name]
        assert node["pre_delay"] >= 1500, name
        assert node["post_delay"] >= 1000, name
        assert node["next"][-1] == name, name
        assert node["next"].count(name) == 1, name


def test_read_roster_only_when_team_adjust_dialog_is_open():
    # 18:13 编队完成没点开弹窗，DirectHit 照读、找保存，20 秒超时丢局
    nodes = _r3_nodes()
    read = nodes["矩阵_读取队伍名单"]
    assert read["recognition"]["type"] == "OCR"
    assert "队伍调整" in read["recognition"]["param"]["expected"]
    x, y, w, h = read["recognition"]["param"]["roi"]
    assert y + h < 200  # 左上角标题，不是编队页右下角的「队伍调整」按钮
    done = nodes["编队完成_矩阵循生"]
    assert done["pre_delay"] >= 1000
    assert done["next"] == ["矩阵_读取队伍名单", "编队完成_矩阵循生"]


def test_end_run_confirm_waits_and_map_can_retry_it():
    # 20:01:27 「是否确认终止演算？」点确认没关上，流程回到地图候选认不到，20 秒超时
    nodes = _r3_all()
    confirm = nodes["确认结束购物_矩阵循生"]
    assert confirm["pre_delay"] >= 1000
    nxt = nodes["肉鸽内部"]["next"]
    assert "[JumpBack]确认结束购物_矩阵循生" in nxt
    # 排在地图卡片前面，免得点到确认框后面的卡
    assert nxt.index("[JumpBack]确认结束购物_矩阵循生") < nxt.index("[JumpBack]对话事件_矩阵循生")
