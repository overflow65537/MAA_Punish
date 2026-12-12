"""TeamRosterNeeded：战前名单还空着才算命中（= 这段流程该去读一次编队）。

为什么需要它：战斗框架进战只认 ``战斗队伍色位`` 这份战前名单（``provider.detect_team``），
名单空着就直接退回通用作战。战区/囚笼/拟战场域/拟真围剿/速通这几条链都是
「门节点 → 点击更换 → 确认更换界面 → 读取编队 → 关闭编队窗口」，读一遍就写进名单；
历战映射却常常**从关卡信息页直接开打**（``开始挑战`` 先命中，整条读编队链都轮不到），
于是整场 R=通用作战（2026-12-12 14:49 实测三场，Boss 血条 45 秒没动过）。

本识别只回答一个问题：**这轮还需要去读编队吗**。

命中语义（返回 box = 命中 = 需要读）：

- 名单节点缺失 / R 位为空 / R 位是通用占位且没有角色名 → 命中；
- R 位是专属 cls → 不命中（专属战斗逻辑已经能用，不必再绕一圈）；
- R 位是通用占位但**有角色名** → 不命中：人已经认出来了，只是这个角色没有专属逻辑，
  再读一次结果也一样；重复读只会白绕一圈界面。

Pipeline 用法（见 ``HighRankMapping.jsonc`` 的 ``历战_战前读编队``）::

    "recognition": {"type": "Custom", "param": {"custom_recognition": "TeamRosterNeeded"}}

放进 ``[JumpBack]`` 之前挂 ``max_hit``：读失败时防止「读编队 → 回关卡信息页 → 又去读」的
来回绕圈，次数用尽就老老实实开打（最坏结果就是这局通用作战）。
"""

from __future__ import annotations

from maa.custom_recognition import CustomRecognition

from action.combat.core.team import (
    is_placeholder_cls,
    load_team_names_from_context,
    load_team_roster_from_context,
)

# 命中框只表示「命中」，没有实际语义；给一个固定小框便于日志里看到命中位置。
HIT_BOX = (0, 0, 100, 100)


def roster_missing(context) -> bool:
    """战前名单是否还需要读一次（与 ``detect_team`` 的降级判据保持一致）。"""
    roster = load_team_roster_from_context(context) or {}
    red_cls = str(roster.get("R", "") or "").strip()
    if not red_cls:
        return True
    if not is_placeholder_cls(red_cls):
        return False
    return not load_team_names_from_context(context).get("R")


class TeamRosterNeeded(CustomRecognition):
    """名单还空着 → 命中；名单已经能开专属逻辑 → 不命中。"""

    def analyze(
        self,
        context,
        argv: CustomRecognition.AnalyzeArg,
    ) -> CustomRecognition.AnalyzeResult:
        needed = roster_missing(context)
        return CustomRecognition.AnalyzeResult(
            box=HIT_BOX if needed else None,
            detail={
                "status": "need roster" if needed else "roster ready",
            },
        )
