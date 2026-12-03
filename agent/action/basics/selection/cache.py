"""box 缓存：按元素分组，每玩家一份（R10）。

新文件 ``box_cache.json``（多账号带前缀）只服务新选人；旧 ``role_cache.json`` 已无
读取方（手动入口改成了"清空重扫"，见 ``ClearBoxCache``）。

缓存里**只记身份、元素序号和囚笼次数**，不记战力（D1）。
"""

from __future__ import annotations

import datetime
import json
import logging
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from action.basics.role_cache_policy import normalize_cache_prefix
from action.basics.selection.types import Card, ELEMENTS, base_name

logger = logging.getLogger(__name__)

CACHE_VERSION = 3  # v3：Card 增加 power（战力），旧文件按 None 读
DEFAULT_CAGE = 3


def cache_path(prefix: str | None = None) -> Path:
    """缓存文件路径：仓库根目录，多账号加前缀。"""
    base_dir = Path(__file__).resolve().parents[4]
    norm = normalize_cache_prefix(prefix) if prefix else ""
    name = f"{norm}_box_cache.json" if norm else "box_cache.json"
    return base_dir / name


@dataclass
class BoxCache:
    """玩家 box 的结构化快照。"""

    elements: dict[str, list[Card]] = field(default_factory=dict)
    scanned_at: str = ""
    cache_prefix: str = ""
    version: int = CACHE_VERSION

    # -- 查询 ---------------------------------------------------------

    def cards(self, element: str) -> list[Card]:
        return list(self.elements.get(element, ()))

    def all_cards(self) -> list[Card]:
        return [card for cards in self.elements.values() for card in cards]

    def find(self, name: str, element: str | None = None) -> Card | None:
        """按角色名查卡；``element`` 给了就只在该元素里找。"""
        target = base_name(name)
        if not target:
            return None
        pools = [element] if element else list(self.elements)
        for el in pools:
            for card in self.elements.get(el, ()):
                if card.base_name == target:
                    return card
        return None

    def set_cage(self, name: str, value: int) -> bool:
        """把某角色的剩余次数写成 ``value``，本体和试用两条都改（R9）。"""
        target = base_name(name)
        hit = False
        for el, cards in self.elements.items():
            for index, card in enumerate(cards):
                if card.base_name == target:
                    cards[index] = replace(card, cage=value)
                    hit = True
        return hit

    def set_power(self, name: str, value: int | None) -> bool:
        """更新某角色的战力（扫描/选人时读到的新值）。"""
        target = base_name(name)
        hit = False
        for el, cards in self.elements.items():
            for index, card in enumerate(cards):
                if card.base_name == target:
                    cards[index] = replace(card, power=value)
                    hit = True
        return hit

    @property
    def is_empty(self) -> bool:
        return not any(self.elements.values())

    # -- 序列化 -------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "scanned_at": self.scanned_at,
            "cache_prefix": self.cache_prefix,
            "elements": {
                element: [
                    {
                        "name": card.name,
                        "id": card.id,
                        "cage": card.cage,
                        "power": card.power,
                    }
                    for card in cards
                ]
                for element, cards in self.elements.items()
            },
        }

    @classmethod
    def from_dict(cls, data: Any) -> BoxCache:
        """容错解析：坏数据跳过，不抛异常（缓存坏了最多重扫）。"""
        if not isinstance(data, dict):
            return cls()
        raw_elements = data.get("elements")
        elements: dict[str, list[Card]] = {}
        if isinstance(raw_elements, dict):
            for element, raw_cards in raw_elements.items():
                if element not in ELEMENTS or not isinstance(raw_cards, list):
                    continue
                seen_ids: set[int] = set()
                cards: list[Card] = []
                for raw in raw_cards:
                    card = _card_from_dict(raw)
                    if card is None or card.id in seen_ids:
                        continue
                    seen_ids.add(card.id)
                    cards.append(card)
                if cards:
                    cards.sort(key=lambda c: c.id)
                    elements[element] = cards
        return cls(
            elements=elements,
            scanned_at=str(data.get("scanned_at") or ""),
            cache_prefix=normalize_cache_prefix(data.get("cache_prefix")) or "",
            version=int(data.get("version") or CACHE_VERSION),
        )


def _card_from_dict(raw: Any) -> Card | None:
    if not isinstance(raw, dict):
        return None
    try:
        power = raw.get("power")
        return Card(
            name=str(raw.get("name") or ""),
            id=int(raw.get("id") or 0),
            cage=int(raw.get("cage", DEFAULT_CAGE)),
            power=int(power) if isinstance(power, (int, float)) and power > 0 else None,
        )
    except (TypeError, ValueError):
        return None


# -- 读写 -------------------------------------------------------------


def load(path: Path) -> BoxCache:
    """读缓存；文件不存在或损坏都返回空缓存。"""
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return BoxCache()
    except OSError as exc:  # 权限 / 占用
        logger.warning("读取 box 缓存失败 %s: %s", path, exc)
        return BoxCache()
    try:
        return BoxCache.from_dict(json.loads(raw))
    except json.JSONDecodeError:
        logger.warning("box 缓存不是合法 JSON，按空缓存处理: %s", path)
        return BoxCache()


def save(path: Path, cache: BoxCache) -> None:
    """写缓存（先建目录，UTF-8 不转义）。"""
    cache.scanned_at = cache.scanned_at or datetime.datetime.now().isoformat(
        timespec="seconds"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(cache.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


# -- 旧缓存迁移 -------------------------------------------------------


def load_legacy_focus(path: Path) -> dict[str, Any]:
    """从旧 ``role_cache.json`` 里取出 focus 字典（保持插入顺序）。"""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    focus = data.get("focus") if isinstance(data, dict) else None
    return focus if isinstance(focus, dict) else {}


def from_legacy_focus(
    focus: Mapping[str, Any],
    element_of: Callable[[str], str],
    *,
    cache_prefix: str = "",
) -> BoxCache:
    """把旧缓存的 ``{角色: {...}}`` 转成按元素分组的新结构。

    旧字典的插入顺序就是扫描顺序，所以按元素累加就能得到 ``id``。
    ``element_of`` 返回空串表示这个角色不在角色表里（跳过）。
    """
    counters: dict[str, int] = {}
    elements: dict[str, list[Card]] = {}
    skipped = 0
    for name, info in focus.items():
        if not isinstance(name, str) or not base_name(name):
            continue
        element = (element_of(name) or "").strip()
        if element not in ELEMENTS:
            skipped += 1
            continue
        counters[element] = counters.get(element, 0) + 1
        raw_cage = info.get("cage", DEFAULT_CAGE) if isinstance(info, dict) else DEFAULT_CAGE
        try:
            cage = int(raw_cage)
        except (TypeError, ValueError):
            cage = DEFAULT_CAGE
        elements.setdefault(element, []).append(
            Card(name=name, id=counters[element], cage=max(0, cage))
        )
    if skipped:
        logger.info("旧缓存中有 %d 个角色不在角色表，已跳过", skipped)
    return BoxCache(elements=elements, cache_prefix=cache_prefix)
