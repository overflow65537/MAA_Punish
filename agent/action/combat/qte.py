"""同一张战斗截图上共享 QTE.onnx 的换人和技能就绪结果。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast

from maa.define import NeuralNetworkResult

if TYPE_CHECKING:
    from maa.context import Context


COLOR_TO_SWITCH_CLASS = {"R": 0, "B": 4, "Y": 2}
COLOR_TO_SKILL_CLASS = {"R": 1, "B": 5, "Y": 3}


@dataclass(eq=False)
class QteFrame:
    image: Any
    by_class: dict[int, NeuralNetworkResult]
    all_results: list[NeuralNetworkResult]

    def switch_target(self, color: str) -> NeuralNetworkResult | None:
        return self.by_class.get(COLOR_TO_SWITCH_CLASS.get(color.upper(), -1))

    def skill_target(self, color: str) -> NeuralNetworkResult | None:
        return self.by_class.get(COLOR_TO_SKILL_CLASS.get(color.upper(), -1))

    def visible_colors(self) -> list[str]:
        """按头像中心从上到下排列，技能就绪头像不参与选人。"""
        positions = {}
        for color in COLOR_TO_SWITCH_CLASS:
            target = self.switch_target(color)
            if target is not None:
                positions[color] = target.box[1] + target.box[3] / 2
        return sorted(positions, key=positions.__getitem__)


def detect_qte(context: Context, image: Any, cached: QteFrame | None = None) -> QteFrame:
    """只复用同一截图对象的结果，包括未命中。新截图必须重新识别。"""
    if cached is not None and cached.image is image:
        return cached
    result = context.run_recognition("识别QTE", image)
    if not result or not result.hit:
        return QteFrame(image, {}, [])

    # 合并后 best_result 只代表其中一类，按框架的过滤顺序分别取每类首个结果。
    by_class: dict[int, NeuralNetworkResult] = {}
    for target in cast(list[NeuralNetworkResult], result.filtered_results):
        by_class.setdefault(target.cls_index, target)
    return QteFrame(image, by_class, cast(list[NeuralNetworkResult], result.all_results))
