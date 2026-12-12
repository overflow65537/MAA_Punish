"""自动主线资格：在主界面上，且等级 > 80 或已转生（读到勋阶）。

替换 ``你够资格吗`` 原来那套「OCR 等级 + 颜色匹配」的识别：等级和勋阶在 UID 模块
进个人主页那一次就读好写进了 ``UID信息``，这里直接取，不再依赖主界面那串数字的
字号和颜色。

判定顺序：
1. **必须在主界面**：后面的「打开主线 / 打开战斗」都在主界面上做；不在主界面就
   不命中，让链上的 ``[JumpBack]返回主菜单`` 先把界面带回来，回来再重扫；
2. ``level`` 是 int 且 > 80 → 命中；
3. ``rank``（勋阶）非空 → 命中——勋阶是 120 级后转生才有的，读到就说明早过了 80；
4. 两个都拿不到 → 不命中，让 ``也许不够`` 去播报"等级需要大于80"。
"""

from __future__ import annotations

from typing import Any

from action.basics.selection.logging_util import get_logger
from action.basics.uid_module import LEVEL_FIELD, RANK_FIELD, read_attach
from maa.context import Context
from maa.custom_recognition import CustomRecognition

# 主线开放的等级门槛：必须**大于** 80，80 本身不开放（与旧 OCR 文案一致）
QUALIFY_LEVEL = 80
# 主界面判定：复用现成节点，不新造
SCENE_NODE = "主界面_战斗节点"


def _log():
    """惰性取文件 logger（模块导入时不建文件，单测里退化成普通 logger）。"""
    return get_logger(__name__)


class MainStoryQualified(CustomRecognition):
    """命中 = 在主界面上，且够资格开自动主线。"""

    def analyze(self, context: Context, argv: CustomRecognition.AnalyzeArg) -> Any:
        scene = context.run_recognition(SCENE_NODE, argv.image)
        if scene is None or not scene.hit:
            return None

        attach = read_attach(context)
        level = attach.get(LEVEL_FIELD)
        rank = str(attach.get(RANK_FIELD) or "").strip()

        level_ok = (
            isinstance(level, int)
            and not isinstance(level, bool)
            and level > QUALIFY_LEVEL
        )
        rank_ok = bool(rank)

        if not (level_ok or rank_ok):
            _log().info(
                "自动主线资格: 等级=%r 勋阶=%r，不满足（需要 >80 或已转生）", level, rank
            )
            return None

        _log().info("自动主线资格: 等级=%r 勋阶=%r，通过", level, rank)
        return CustomRecognition.AnalyzeResult(
            box=(0, 0, 100, 100),
            detail={"level": level, "rank": rank},
        )
