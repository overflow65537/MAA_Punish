"""厄愿潮声两个结局页的播报。

「潮噬」（失败结局）和「告别」（通关后的结算页）各挂一条播报：识别到结局页就提醒一次。
文案走 i18n 的 `focus.<节点名>`，四种语言都要有 —— 潮噬是红色（这一局到此为止），
告别用默认颜色（打通关了，按普通提示显示）。
"""

from __future__ import annotations

import json
from pathlib import Path

from test_support.r2_pipeline import r2_nodes

ROOT = Path(__file__).resolve().parents[2]
I18N = ("zh_cn", "zh_tw", "en_us", "ja_jp")

DEVOUR = "结局_潮噬_厄愿潮声"
FAREWELL = "结局_告别_厄愿潮声"


def _notice(lang: str, node: str) -> str:
    data = json.loads((ROOT / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))
    return str(data.get(f"focus.{node}", ""))


def test_both_ending_pages_announce_themselves():
    nodes = r2_nodes()
    for node in (DEVOUR, FAREWELL):
        assert nodes[node]["focus"] == {"Node.Recognition.Succeeded": f"$focus.{node}"}, node


def test_devour_notice_is_red():
    for lang in I18N:
        text = _notice(lang, DEVOUR)
        assert text.strip(), (lang, DEVOUR)
        assert 'style="color:red"' in text, (lang, text)


def test_farewell_notice_keeps_the_default_color():
    for lang in I18N:
        text = _notice(lang, FAREWELL)
        assert text.strip(), (lang, FAREWELL)
        assert "<span" not in text, (lang, text)
