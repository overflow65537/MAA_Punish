"""厄愿潮声招募页：选羁绊时跳过已经招募过的卡。

2026-12-14 14:18：两次招募机会，第一次招了左边卡列尼娜，第二次按紫色羁绊又选中她；
她下面只有「已招募」，「点击招募 / 点击升星」都认不到，20 秒超时回主菜单、整局被终止。
现在「选择羁绊_XN」的 all_of 里多一项「羁绊卡N可招募_厄愿潮声」（第 N 张卡下面的按钮
整段是「招募」/「升星」），已招募的卡直接不命中，按原来的金 → 紫 → 蓝顺序选下一张。
"""

from __future__ import annotations

import re

from test_support.r2_pipeline import r2_nodes

COLORS = ("金色", "紫色", "蓝色")


def _hit(expected: list[str], text: str) -> bool:
    return any(re.search(p, text) for p in expected)


def test_every_bond_pick_requires_its_card_recruitable():
    nodes = r2_nodes()
    for c in COLORS:
        for i in (1, 2, 3):
            all_of = nodes[f"选择羁绊_{c}{i}"]["recognition"]["param"]["all_of"]
            assert all_of[-1] == f"羁绊卡{i}可招募_厄愿潮声", (c, i)


def test_recruitable_check_rejects_already_recruited():
    nodes = r2_nodes()
    for i in (1, 2, 3):
        expected = nodes[f"羁绊卡{i}可招募_厄愿潮声"]["recognition"]["param"]["expected"]
        assert _hit(expected, "招募") and _hit(expected, "升星")
        # 已招募的卡：整段读出来是「已招募」，小框里还会拆成「已招」「募」
        for text in ("已招募", "已招", "募"):
            assert not _hit(expected, text), (i, text)


def test_no_bond_fallback_skips_already_recruited():
    expected = r2_nodes()["没有羁绊"]["recognition"]["param"]["expected"]
    assert _hit(expected, "招募") and not _hit(expected, "已招募")
