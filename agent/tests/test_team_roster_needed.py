"""TeamRosterNeeded：战前名单还空着才命中（= 该去读一次编队）。

契约（与 ``provider.detect_team`` 的降级判据对齐，两边判反了就会出现
「一直在读编队」或「该读的时候不读」）：

- 名单节点缺失 / R 位为空 → 命中（谁上场都不知道，只能读）；
- R 位是通用占位且没有角色名 → 命中（占位等于没读到人）；
- R 位有专属 cls → 不命中（专属战斗逻辑已经能用）；
- R 位是通用占位但有角色名 → 不命中（人已经认出来了，再读一次结果也一样）。
"""

from __future__ import annotations

from action.combat.core.team import GENERIC_CLS_NAME, TEAM_ROSTER_NODE
from recognition.exclusives.TeamRosterNeeded import TeamRosterNeeded, roster_missing
from test_support.fakes import FakeContext


def _context(attach: dict | None) -> FakeContext:
    context = FakeContext()
    if attach is not None:
        context.node_data[TEAM_ROSTER_NODE] = {"attach": attach}
    return context


def _analyze(context: FakeContext):
    return TeamRosterNeeded().analyze(context, None)


class TestRosterMissing:
    def test_missing_node_needs_roster(self):
        assert roster_missing(_context(None)) is True

    def test_empty_roster_needs_roster(self):
        assert roster_missing(_context({"R": "", "B": "", "Y": ""})) is True

    def test_placeholder_without_name_needs_roster(self):
        attach = {
            "R": GENERIC_CLS_NAME,
            "B": "",
            "Y": "",
            "names": {"R": "", "B": "", "Y": ""},
            "source": "preset",
        }
        assert roster_missing(_context(attach)) is True

    def test_dedicated_cls_does_not_need_roster(self):
        attach = {"R": "InverseCrown", "B": "", "Y": ""}
        assert roster_missing(_context(attach)) is False

    def test_placeholder_with_name_does_not_need_roster(self):
        """认出了人、只是这个角色没有专属逻辑：再读一遍也是一样的结果。"""
        attach = {
            "R": GENERIC_CLS_NAME,
            "B": "",
            "Y": "",
            "names": {"R": "21号·森息", "B": "", "Y": ""},
        }
        assert roster_missing(_context(attach)) is False

    def test_blue_only_still_needs_roster(self):
        """红位才是进战站在场上的人：只填了蓝位等于还不知道开局是谁。"""
        attach = {"R": "", "B": "Spectre", "Y": ""}
        assert roster_missing(_context(attach)) is True


class TestAnalyzeResult:
    def test_text_hit_returns_box(self):
        result = _analyze(_context(None))

        assert result.box == (0, 0, 100, 100)
        assert result.detail["status"] == "need roster"

    def test_miss_returns_none_box(self):
        result = _analyze(_context({"R": "InverseCrown"}))

        assert result.box is None
        assert result.detail["status"] == "roster ready"
