# Copyright (c) 2024-2025 MAA_Punish
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

"""
MAA_Punish
MAA_Punish 主线最新关卡识别程序
作者:overflow65537
"""

import json
import re

from maa.custom_recognition import CustomRecognition
from maa.define import OCRResult

from logger_component import LoggerComponent


class MainStoryLatestLevel(CustomRecognition):
    """识别当前章节地图上"最新"的关卡，并把本节点的 next 覆盖为该关卡的 pipeline 节点。

    custom_recognition_param:
        prefix:        关卡编号前缀（不含 "-"），如 "9" 匹配 9-1 ~ 9-13
        target_prefix: 目标节点名前缀，如 "09_关卡_9-" 拼成 09_关卡_9-7
        max_level:     关卡编号上限，超出视为 OCR 噪声（可选）
        min_level:     关卡编号下限，默认 1；11 章隐藏关卡从 11-0 起，需传 0
        pick:          max（默认，取屏内最大关卡）| min（取屏内最小关卡，
                       配合"后继判定链"从最早可见关卡开始逐个判定到当前关）
        order:         章节真实解锁顺序（关卡编号列表）。章节内编号不单调时
                       （如 28 章 12 -> 15 -> 25 -> 16 -> …），按编号取最大
                       会选到"编号大但解锁更早"的关卡；传 order 后改为取路径
                       上最靠后的可见关卡。可省略（默认仍按 pick 取编号）。
    """

    @staticmethod
    def _order_rank(raw: object) -> dict[int, int]:
        """把 order 列表转成 {关卡编号: 路径序号}；非法项忽略，空则返回 {}。"""
        if not isinstance(raw, list) or not raw:
            return {}
        rank: dict[int, int] = {}
        for index, entry in enumerate(raw):
            try:
                rank[int(entry)] = index
            except (TypeError, ValueError):
                continue
        return rank

    def analyze(
        self,
        context,
        argv: CustomRecognition.AnalyzeArg,
    ) -> CustomRecognition.AnalyzeResult | None:
        logger = LoggerComponent(__name__).logger
        logger.info("[MainStoryLatestLevel] 开始识别最新关卡")

        try:
            param: dict = json.loads(argv.custom_recognition_param or "{}")
        except json.JSONDecodeError as exc:
            logger.error(f"[MainStoryLatestLevel] 参数解析失败: {exc}")
            return None

        prefix = str(param.get("prefix") or "")
        target_prefix = str(param.get("target_prefix") or "")
        max_level = int(param.get("max_level") or 0)
        # min_level 允许为 0（11 章隐藏关卡从 11-0 起），不能用 `or 1` 兜底
        raw_min_level = param.get("min_level")
        min_level = 1 if raw_min_level is None else int(raw_min_level)
        pick = str(param.get("pick") or "max").lower()
        if not prefix or not target_prefix:
            logger.error(
                f"[MainStoryLatestLevel] 缺少 prefix / target_prefix, param={param!r}"
            )
            return None

        # 关卡标签可能是「30-10破局」这种编号+标题的形式（30 章起），
        # 因此只锚定编号前缀，用 (?!\d) 防止 30-1 误配 30-10 ~ 30-17。
        label_pattern = re.compile(rf"^{re.escape(prefix)}-(\d+)(?!\d)")
        expected = rf"^{re.escape(prefix)}-\d+"
        ocr_node = "MainStoryLatestLevel_OCR"
        reco = context.run_recognition(
            ocr_node,
            argv.image,
            {
                ocr_node: {
                    "recognition": {
                        "type": "OCR",
                        "param": {"roi": [0, 0, 0, 0], "expected": expected},
                    }
                }
            },
        )
        if reco is None:
            logger.warning("[MainStoryLatestLevel] OCR 识别失败")
            return None

        candidates = list(reco.filtered_results) or list(reco.all_results)
        levels: list[tuple[int, OCRResult]] = []
        for item in candidates:
            if not isinstance(item, OCRResult):
                continue
            matched = label_pattern.match(item.text.strip())
            if not matched:
                continue
            level = int(matched.group(1))
            if level < min_level or (max_level and level > max_level):
                continue
            levels.append((level, item))

        if not levels:
            logger.warning(
                f"[MainStoryLatestLevel] 未找到关卡编号, OCR 结果="
                f"{[getattr(i, 'text', None) for i in candidates]!r}"
            )
            return None

        order_rank = self._order_rank(param.get("order"))
        ranked = [entry for entry in levels if entry[0] in order_rank] if order_rank else []
        if ranked:
            # 章节内编号不单调（如 28 章 12 -> 15 -> 25 -> 16 -> …），编号最大的
            # 那个可能早就打完了，只能按真实解锁顺序比大小：
            # max 取路径上最靠后的可见关卡，min 取路径上最早的那一关。
            if pick == "min":
                level, best = min(ranked, key=lambda entry: order_rank[entry[0]])
            else:
                level, best = max(ranked, key=lambda entry: order_rank[entry[0]])
        elif pick == "min":
            level, best = min(levels, key=lambda entry: entry[0])
        else:
            level, best = max(levels, key=lambda entry: entry[0])
        next_node = f"{target_prefix}{level}"
        overridden = context.override_next(argv.node_name, [next_node])
        logger.info(
            f"[MainStoryLatestLevel] 最新关卡={level}, next->{next_node}, "
            f"override={overridden}"
        )

        box = (best.box[0], best.box[1], best.box[2], best.box[3])
        return CustomRecognition.AnalyzeResult(
            box=box,
            detail={
                "level": level,
                "next": next_node,
                "overridden": overridden,
            },
        )
