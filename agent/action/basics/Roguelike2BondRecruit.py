"""
厄愿潮声：按主角色的羁绊挑人招募。

主羁绊（= 主角色的属性羁绊，例如「矩阵-火」/「战刃」）**不在这里读**，由流水线负责：
选人时详情弹窗打开后，「读取属性_厄愿潮声」把 5 个「主属性_X_厄愿潮声」挂成 next，命中的
那个用 PPOverride 把秘藏品「本属性」档的 3 个文字节点改成本属性。本动作只做招募打分，
主羁绊从流水线覆盖里反查（「藏品文字_本属性_左」的 expected → 属性 → 羁绊）。

招募（custom_action_param 的 "mode"，缺省即 "pick"）：
买来的邀约 / 战斗、事件后的领人，在招募页（标题「…之邀约LVx」，事件给的「神秘邀约LVx」）调用。
  1. 剩余招募次数为 0：什么都不做；
  2. 逐个点开三个候选人的蓝色「招募」，读弹窗里的羁绊名，点弹窗外空白处关掉；
  3. 按羁绊打分（见 score）：和主角色同属性的刻命羁绊（战刃 / 矩阵-X）最优先，「矩阵-暗」
     对需要「矩阵-火」的主角色不算；其次通用羁绊（阵线链接 / 异色结系）越多越好；「升变」要
     多人同时上阵，单人出战时不算。
  4. 有「符合条件」的人（和主角色同属性的刻命羁绊，见 matches_main）就招分最高的；
  5. 没有：有刷新次数就先刷新再看；刷新用完了，招分最高且 > 0 的；
  6. 都是 0 分：按作者原来的羁绊颜色规则（金 > 紫 > 蓝，从左到右）招，颜色也没有
     就招最左边能招的。**不会放弃整局。**

流水线覆盖是「本任务内」的：局中途重启了 MPA 就清空，所以这里把看到的主羁绊记到
debug/roguelike2_main_bonds.json，之后再招人时按它把「本属性」档补设回去（apply_relic_priority）。

坐标按 1280×720（2026-12-10 用户截图标定，见 MPA改动记录/厄愿潮声截图）。
"""

from __future__ import annotations

import json
import os
import re
import time
from typing import Any

from maa.context import Context
from maa.custom_action import CustomAction

from action.basics.selection.logging_util import get_logger

OCR_NODE = "羁绊招募_OCR_厄愿潮声"  # 流水线里的通用 OCR 节点，roi / expected 每次覆盖

HEX_XY = ((314, 387), (639, 387), (965, 387))  # 三个候选人头顶的蓝色「招募」
HEX_ROI = ((254, 365, 120, 45), (579, 365, 120, 45), (905, 365, 120, 45))
POPUP_TITLE_ROI = (465, 220, 140, 35)  # 「当前羁绊」
POPUP_NAME_ROI = (545, 78, 120, 40)  # 角色名（薇拉 / 渡边 …）
BOND_ROI = (525, 250, 88, 180)  # 左列羁绊名
POPUP_BUTTON_ROI = (554, 575, 173, 70)  # 弹窗底部「招募 / 升星」
REFRESH_ROI = (1090, 88, 160, 45)  # 「刷新 2」
REMAIN_ROI = (1040, 575, 230, 45)  # 「剩余招募次数：1」
BLANK_XY = (1250, 400)  # 弹窗外空白处（用户确认点空白可关弹窗）

COLOR_NODES = [f"选择羁绊_{c}{i}_颜色" for c in ("金色", "紫色", "蓝色") for i in (1, 2, 3)]

OPEN_WAIT_S = 1.2
CLOSE_WAIT_S = 0.8
AFTER_RECRUIT_S = 2.0
AFTER_REFRESH_S = 2.0
SLOT_SETTLE_TRIES = 12  # 等三个位置都认出来：最多 12 × 0.5 秒
SLOT_SETTLE_STEP_S = 0.5
MAX_REFRESH = 5

MATRIX_DASH_RE = re.compile(r"^矩阵[一—－–-]?([火雷暗冰])$")
BOND_NAME_RE = re.compile(r"^[一-龥]{2,}(?:-[一-龥])?$")
STATE_FILE = os.path.join("debug", "roguelike2_main_bonds.json")

_main_bonds: list[str] = []


def _log():
    return get_logger(__name__)


def _stopping(context: Context) -> bool:
    return bool(getattr(getattr(context, "tasker", None), "stopping", False))


def _sleep(context: Context, seconds: float) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end and not _stopping(context):
        time.sleep(min(0.05, max(0.0, end - time.monotonic())))


def _screencap(context: Context) -> Any:
    return context.tasker.controller.post_screencap().wait().get()


def _click(context: Context, x: int, y: int) -> None:
    context.tasker.controller.post_click(int(x), int(y)).wait()


def _ocr(context: Context, image: Any, roi, expected: str = ".+") -> list[tuple[str, tuple]]:
    """在 roi 里 OCR，返回 [(文字, box)]（按从上到下、从左到右）。"""
    override = {OCR_NODE: {"recognition": {"param": {"roi": list(roi), "expected": [expected]}}}}
    try:
        detail = context.run_recognition(OCR_NODE, image, override)
    except Exception:  # noqa: BLE001
        _log().exception("羁绊招募: OCR 出错")
        return []
    if detail is None or not getattr(detail, "hit", False):
        return []
    items = getattr(detail, "filtered_results", None) or getattr(detail, "all_results", None) or []
    out = []
    for it in items:
        text = str(getattr(it, "text", "") or "").strip()
        box = tuple(int(v) for v in getattr(it, "box", (0, 0, 0, 0)))
        if text:
            out.append((text, box))
    out.sort(key=lambda tb: (tb[1][1], tb[1][0]))
    return out


def _first_int(texts: list[str]) -> int | None:
    for t in texts:
        m = re.search(r"\d+", t)
        if m:
            return int(m.group())
    return None


def _read_state() -> dict:
    """读状态文件；坏文件 / 不存在都当空。"""
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_state(data: dict) -> None:
    global _main_bonds
    if isinstance(data.get("bonds"), list):
        _main_bonds = [str(b) for b in data["bonds"]]
    try:
        os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    except OSError:
        _log().debug("羁绊招募: 状态写文件失败", exc_info=True)


def load_main_bonds() -> list[str]:
    global _main_bonds
    if _main_bonds:
        return list(_main_bonds)
    bonds = [str(b) for b in _read_state().get("bonds", []) if str(b)]
    _main_bonds = bonds
    return list(_main_bonds)


def save_main_bonds(bonds: list[str], name: str = "") -> None:
    """直接指定主羁绊（测试 / 手动补）：等同于「新的一局」，队伍羁绊和星数一起清空。"""
    _write_state({"name": name, "bonds": list(bonds), "team": [], "stars": {b: 1 for b in bonds},
                  "time": time.strftime("%Y-%m-%d %H:%M:%S")})


def remember_main_bonds(bonds: list[str], name: str = "") -> None:
    """记下这一局的主羁绊（供中途重启 MPA 后补设）；和上次不同 = 新的一局，队伍羁绊、星数清空。"""
    data = _read_state()
    if [str(b) for b in data.get("bonds", [])] != list(bonds):
        data["team"] = []
        data["stars"] = {b: 1 for b in bonds}
    data["bonds"] = list(bonds)
    if name:
        data["name"] = name
    data.setdefault("time", time.strftime("%Y-%m-%d %H:%M:%S"))
    _write_state(data)


def load_team_bonds() -> list[str]:
    """这一局已经招进队伍的人带来的羁绊（开局记录主羁绊时清空）。"""
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            data = json.load(f)
        return [str(b) for b in data.get("team", []) if str(b)]
    except (OSError, ValueError, AttributeError):
        return []


def add_team_bonds(bonds: list[str]) -> None:
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return
    except (OSError, ValueError):
        return
    team = [str(b) for b in data.get("team", []) if str(b)]
    team += [b for b in bonds if b not in team]
    data["team"] = team
    stars = data.get("stars") if isinstance(data.get("stars"), dict) else {}
    for b in bonds:  # 每招一次（新招 / 升星）这个人带的羁绊各 +1 星
        stars[b] = int(stars.get(b, 0)) + 1
    data["stars"] = stars
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    except OSError:
        _log().debug("羁绊招募: 队伍羁绊写文件失败", exc_info=True)


def load_bond_stars() -> dict[str, int]:
    """这一局各羁绊的星数（估算：主角色 1 星 + 每次招到带这个羁绊的人 +1）。"""
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            data = json.load(f)
        stars = data.get("stars", {})
        return {str(k): int(v) for k, v in stars.items()} if isinstance(stars, dict) else {}
    except (OSError, ValueError, AttributeError, TypeError):
        return {}


ROW_TOL = 10  # 纵向中心相差不超过这么多像素算同一行


def join_rows(items: list[tuple[str, tuple]]) -> list[str]:
    """把同一行的 OCR 块从左到右拼起来。OCR 有时把「矩阵-雷」拆成「矩阵-」和「雷」两块
    （2026-12-10 14:27 诺克提），单独看「矩阵-」判断不了属性，会被丢掉。"""
    rows: list[list[tuple[str, tuple]]] = []
    for text, box in sorted(items, key=lambda tb: tb[1][1] + tb[1][3] / 2):
        cy = box[1] + box[3] / 2
        if rows and abs(cy - (rows[-1][0][1][1] + rows[-1][0][1][3] / 2)) <= ROW_TOL:
            rows[-1].append((text, box))
        else:
            rows.append([(text, box)])
    return ["".join(t for t, _ in sorted(r, key=lambda tb: tb[1][0])) for r in rows]


def bond_names(texts: list[str]) -> list[str]:
    """从左列 OCR 结果里挑出羁绊名（去掉 ★+2 这类数字、单字噪声），保持顺序去重。"""
    seen: list[str] = []
    for t in texts:
        t = t.replace("—", "-").replace("－", "-").replace("–", "-")
        t = MATRIX_DASH_RE.sub(r"矩阵-\1", t)  # OCR 常把短横读成「一」：矩阵一雷 → 矩阵-雷
        if t.startswith("矩阵") and t not in ELEMENT_BONDS:
            continue  # 只读出「矩阵」（属性没读到）：判断不了是哪个属性，不算分
        if BOND_NAME_RE.match(t) and t not in seen:
            seen.append(t)
    return seen


# 羁绊三大类（游戏「追忆之绊」页，2026-12-10 用户截图）：
# - 刻命之势：属性加成，只有和主角色同属性的那一个有用（里·超刻 只认「矩阵-火」）；
# - 阵线链接（14）、异色结系（9：超频、升变、终焉、清算、圣裁、坚壁、骤雨、狂岚、离群）：通用羁绊，
#   谁带来都有用；但「升变」要「至少 2 名成员同时上阵」，作者的肉鸽单人出战，目前算没用。
ELEMENT_BONDS = frozenset({"战刃", "矩阵-火", "矩阵-雷", "矩阵-暗", "矩阵-冰"})
MULTI_BONDS = frozenset({"升变"})  # 需要多人同时上阵的羁绊（单人出战时无效）

ELEMENT_WEIGHT = 100  # 同属性刻命羁绊压过任何数量的通用羁绊
GENERAL_WEIGHT = 2  # 通用羁绊
TEAM_WEIGHT = 3  # 通用羁绊队伍里已经有了（主角色或已招的人带来的）：能往上叠层，再加分
ELEMENT_MAX_STARS = 10  # 刻命之势满档（用户 2026-12-10：「矩阵满10」），满了再招没用


def full_bonds(main: list[str], stars: dict[str, int]) -> frozenset[str]:
    """已经满档、再招没用的同属性刻命羁绊。"""
    return frozenset(b for b in main if b in ELEMENT_BONDS and stars.get(b, 0) >= ELEMENT_MAX_STARS)




def score(candidate: list[str], main: list[str], team: list[str] = (), full: frozenset = frozenset()) -> int:
    """候选人的羁绊对这一局有多大用：同属性刻命 ≫ 通用（队伍里已有的更高，2026-12-10 用户：
    没有矩阵时应选能叠上已激活羁绊的人）；
    其他属性的刻命、需要多人上阵的（升变）不算分。"""
    total = 0
    for b in candidate:
        if b in ELEMENT_BONDS:
            if b in main and b not in full:  # 满档的同属性刻命不再加分
                total += ELEMENT_WEIGHT
        elif b in MULTI_BONDS:
            continue
        else:
            total += GENERAL_WEIGHT + (TEAM_WEIGHT if b in main or b in team else 0)
    return total


def matches_main(candidate: list[str], main: list[str], team: list[str] = (),
                 full: frozenset = frozenset()) -> bool:
    """「符合条件」：带和主角色同属性的刻命羁绊（战刃 / 矩阵-X）。
    同属性刻命已满档（full）时改为：带队伍里已有的通用羁绊（能往上叠层，升变除外）。
    不符合时先刷新；其余通用羁绊只用来在刷新用完后比高低。"""
    element = [b for b in main if b in ELEMENT_BONDS]
    if element and all(b in full for b in element):
        have = set(main) | set(team)
        return any(b in have and b not in ELEMENT_BONDS and b not in MULTI_BONDS for b in candidate)
    return any(b in ELEMENT_BONDS and b in main for b in candidate)


# ---------- 秘藏品：本属性档 ----------
# 优先级全部写在流水线「点击藏品_厄愿潮声」（Roguelike_2.jsonc / Roguelike_2_Collectible.jsonc）。
# 选人时「读取属性_厄愿潮声」认出属性后，由「主属性_X_厄愿潮声」节点用 PPOverride 把三格
# 「藏品文字_本属性_*」改成认「X属性」。这里只反查它的结果，以及局中途重启 MPA（覆盖随任务清空，
# 选人那一步又不会再走）时按缓存补设一次，写法和流水线里的 PPOverride 参数一样。
ELEMENT_OF = {"矩阵-火": "火", "矩阵-雷": "雷", "矩阵-冰": "冰", "矩阵-暗": "暗", "战刃": "物理"}
BOND_OF_ELEMENT = {v: k for k, v in ELEMENT_OF.items()}
RELIC_ELEMENT_EXPECTED = {"火": ["火属性"], "雷": ["雷属性"], "冰": ["冰属性"], "暗": ["暗属性"],
                          "物理": ["物理(属性|额外)"]}  # 物理秘藏品写「物理额外伤害加成」，没有「属性」二字
RELIC_ELEMENT_NODES = tuple(f"藏品文字_本属性_{pos}_厄愿潮声" for pos in ("左", "中", "右"))
ELEMENT_NODE = "藏品文字_本属性_左_厄愿潮声"  # 流水线覆盖的落点，反查属性就看它

_relic_element = ""


def main_element(bonds: list[str]) -> str:
    """从主羁绊推主角色属性：矩阵-火 → 火 … 战刃 → 物理；推不出返回空串。"""
    for b in bonds:
        if b in ELEMENT_OF:
            return ELEMENT_OF[b]
    return ""


def pipeline_element(context: Context) -> str:
    """反查流水线覆盖后的「本属性」档：PPOverride 把它改成 ["火属性"] 之类；
    没覆盖过时还是流水线默认的 ["^本属性未设置$"]，返回空串。"""
    node = context.get_node_data(ELEMENT_NODE) or {}
    param = ((node.get("recognition") or {}).get("param") or {}) if isinstance(node, dict) else {}
    expected = [str(p) for p in param.get("expected") or []]
    for element, patterns in RELIC_ELEMENT_EXPECTED.items():
        if expected == list(patterns):
            return element
    return ""


def main_bonds(context: Context) -> list[str]:
    """这一局的主羁绊：优先反查流水线（选人时已经按属性设好），查不到再用缓存文件（中途重启）。"""
    return _main_bonds_and_source(context)[0]


def _main_bonds_and_source(context: Context) -> tuple[list[str], bool]:
    """(主羁绊, 是否来自流水线)。来自流水线就说明「本属性」档这次已经设好，不用再覆盖。"""
    element = pipeline_element(context)
    if element:
        bonds = [BOND_OF_ELEMENT[element]]
        remember_main_bonds(bonds)  # 记下来，重启后还能补设
        return bonds, True
    return load_main_bonds(), False


def relic_override(element: str) -> dict:
    expected = RELIC_ELEMENT_EXPECTED[element]
    return {node: {"recognition": {"param": {"expected": list(expected)}}} for node in RELIC_ELEMENT_NODES}


def apply_relic_priority(context: Context, bonds: list[str]) -> None:
    """中途重启后补设秘藏品本属性档（本任务内有效）。"""
    global _relic_element
    element = main_element(bonds)
    if not element:
        return
    try:  # 每次都设（同样的值，开销很小）：停止再开始任务时覆盖会清空，但 agent 进程里的记录还在
        context.override_pipeline(relic_override(element))
    except Exception:  # noqa: BLE001
        _log().debug("羁绊招募: 秘藏品本属性补设失败", exc_info=True)
        return
    if element != _relic_element:
        _relic_element = element
        _log().info("羁绊招募: 秘藏品本属性档补设为「%s」", element)


class Roguelike2BondRecruit(CustomAction):
    def run(self, context: Context, argv: CustomAction.RunArg) -> CustomAction.RunResult:
        try:
            self._pick(context)
        except Exception:  # noqa: BLE001 - 招募失败也不能打断这一局，交回流水线
            _log().exception("羁绊招募出错，交回流水线")
        return CustomAction.RunResult(success=True)

    # ---------- 挑人招募 ----------
    def _pick(self, context: Context) -> None:
        log = _log()
        main, from_pipeline = _main_bonds_and_source(context)
        team = load_team_bonds()
        full = full_bonds(main, load_bond_stars())
        if not from_pipeline:
            apply_relic_priority(context, main)  # 流水线这次没设（中途重启）→ 用缓存补设
        if not main:
            log.info("羁绊招募: 没有主羁绊（流水线和缓存都没有），按颜色规则招")
        elif team:
            log.info("羁绊招募: 队伍已有羁绊 %s", team)
        if full:
            log.info("羁绊招募: %s 已满 %d 星，改为优先能叠层的通用羁绊", sorted(full), ELEMENT_MAX_STARS)
        refreshes = 0
        reread = False
        while True:
            if _stopping(context):
                return
            image = self._wait_slots(context)
            remain = _first_int([t for t, _ in _ocr(context, image, REMAIN_ROI)])
            if remain == 0:
                log.info("羁绊招募: 剩余招募次数为 0，不招")
                return
            slots = self._open_slots(context, image)
            if not slots:
                log.info("羁绊招募: 没有可招的位置")
                return
            best = None
            read: dict[int, list[str]] = {}
            if main:
                scored = []
                unread = False
                for i in slots:
                    got = self._read_candidate(context, i)
                    if got is None:
                        unread = True
                        log.info("羁绊招募: 第 %d 位没点开弹窗，这一位没读到", i + 1)
                        continue
                    bonds, name = got
                    read[i] = bonds
                    s = score(bonds, main, team, full)
                    hit = matches_main(bonds, main, team, full)
                    log.info(
                        "羁绊招募: 第 %d 位「%s」羁绊 %s，得分 %d%s",
                        i + 1, name, bonds, s, "（符合）" if hit else "",
                    )
                    scored.append((hit, s, -i, i))
                scored.sort(reverse=True)
                # 有符合的（同属性刻命羁绊；满档后为能叠层的通用羁绊）直接招；没有就先刷新，刷新用完再按分数挑
                if scored and scored[0][0]:
                    best = scored[0][3]
                elif unread and not reread:  # 有人没读到：先重看一遍，别急着刷新
                    reread = True
                    continue
                elif refreshes < MAX_REFRESH and self._refresh(context):
                    refreshes += 1
                    reread = False
                    continue
                elif scored and scored[0][1] > 0:
                    best = scored[0][3]
            if best is None:
                best = self._fallback(context, slots)
            elif not self._recruit(context, best):
                return
            if best is not None and read.get(best):
                add_team_bonds(read[best])
            return

    def _slot_states(self, context: Context, image: Any) -> list[str | None]:
        """每个位置：「已」已招募、「招」可招募 / 升星、None 没认出来（刷新翻牌动画中会显示 GRAY RAVEN 标志）。
        OCR 偶尔把「招募」读成「招幕」，所以只看「招」字。"""
        states: list[str | None] = []
        for roi in HEX_ROI:
            joined = "".join(t for t, _ in _ocr(context, image, roi))
            if joined.startswith("已") or "已招" in joined:
                states.append("已")
            elif "招" in joined or "升星" in joined:
                states.append("招")
            else:
                states.append(None)
        return states

    def _wait_slots(self, context: Context) -> Any:
        """等三个位置都认出来再看（刷新后有翻牌动画，2026-12-10 14:08 只等 2 秒时第 1、2 位还没翻完）。"""
        image = _screencap(context)
        for _ in range(SLOT_SETTLE_TRIES):
            if _stopping(context) or None not in self._slot_states(context, image):
                break
            _sleep(context, SLOT_SETTLE_STEP_S)
            image = _screencap(context)
        return image

    def _open_slots(self, context: Context, image: Any) -> list[int]:
        return [i for i, s in enumerate(self._slot_states(context, image)) if s == "招"]

    def _read_candidate(self, context: Context, i: int) -> tuple[list[str], str] | None:
        """点开第 i 位读羁绊；弹窗没出来就再点一次，还不行返回 None（没读到，不能当 0 分）。"""
        for _ in range(2):
            _click(context, *HEX_XY[i])
            _sleep(context, OPEN_WAIT_S)
            image = _screencap(context)
            if _ocr(context, image, POPUP_TITLE_ROI, "当前羁绊"):
                break
        else:
            return None
        bonds = bond_names(join_rows(_ocr(context, image, BOND_ROI)))
        names = _ocr(context, image, POPUP_NAME_ROI)
        self._close_popup(context)
        return bonds, (names[0][0] if names else "")

    def _close_popup(self, context: Context) -> None:
        for _ in range(2):
            _click(context, *BLANK_XY)
            _sleep(context, CLOSE_WAIT_S)
            if not _ocr(context, _screencap(context), POPUP_TITLE_ROI, "当前羁绊"):
                return

    def _recruit(self, context: Context, i: int) -> bool:
        log = _log()
        for attempt in range(3):
            if _stopping(context):
                return False
            image = _screencap(context)
            if not _ocr(context, image, POPUP_TITLE_ROI, "当前羁绊"):
                _click(context, *HEX_XY[i])
                _sleep(context, OPEN_WAIT_S)
                image = _screencap(context)
            buttons = _ocr(context, image, POPUP_BUTTON_ROI, "招募|升星")
            if not buttons:
                # 2026-12-10 18:04：刚关掉同一位的弹窗就点「招募」，弹窗没出来，原来这里直接放弃，招募页卡住。
                # 等一下再试（下一轮会重新点开），3 次都不行才放弃。
                log.warning("羁绊招募: 第 %d 位弹窗没打开 / 没认到「招募/升星」，等一下再试（第 %d 次）", i + 1, attempt + 1)
                _sleep(context, CLOSE_WAIT_S)
                continue
            x, y, w, h = buttons[0][1]
            _click(context, x + w // 2, y + h // 2)
            _sleep(context, AFTER_RECRUIT_S)
            if not _ocr(context, _screencap(context), POPUP_TITLE_ROI, "当前羁绊"):
                log.info("羁绊招募: 已招募第 %d 位（%s）", i + 1, buttons[0][0])
                return True
            log.info("羁绊招募: 弹窗还在，再点一次（第 %d 次）", attempt + 2)
        return False

    def _refresh(self, context: Context) -> bool:
        items = _ocr(context, _screencap(context), REFRESH_ROI)
        label = [b for t, b in items if "刷新" in t]
        count = _first_int([t for t, _ in items if "刷新" not in t]) if label else None
        if not label or not count:
            return False
        x, y, w, h = label[0]
        _click(context, x + w // 2, y + h // 2)
        _log().info("羁绊招募: 没有合适的人，刷新（剩 %d 次）", count)
        _sleep(context, AFTER_REFRESH_S)
        return True

    def _fallback(self, context: Context, slots: list[int]) -> int | None:
        image = _screencap(context)
        for node in COLOR_NODES:
            i = int(node[-4]) - 1  # 选择羁绊_金色1_颜色 → 0
            if i not in slots:
                continue
            try:
                hit = context.run_recognition(node, image)
            except Exception:  # noqa: BLE001
                hit = None
            if hit is not None and getattr(hit, "hit", False):
                _log().info("羁绊招募: 没有有用的羁绊，按颜色规则招第 %d 位（%s）", i + 1, node)
                return i if self._recruit(context, i) else None
        _log().info("羁绊招募: 没有有用的羁绊也没有颜色提示，招最左边能招的第 %d 位", slots[0] + 1)
        return slots[0] if self._recruit(context, slots[0]) else None
