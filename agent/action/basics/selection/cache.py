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
from typing import Any

from action.basics.role_cache_policy import normalize_cache_prefix
from action.basics.selection.types import ELEMENTS, Card, base_name
from action.basics.uid_cache import CachePrefixMissing

logger = logging.getLogger(__name__)

CACHE_VERSION = 4  # v4：去掉 id（改用 power）；v2/v3 旧文件按缺字段读
DEFAULT_CAGE = 3


def cache_path(prefix: str | None = None, allow_default: bool = False) -> Path:
    """缓存文件路径：仓库根目录，多账号加前缀。

    **前缀必填**：多账号隔离改由 UID 自动派生前缀后，取不到前缀就意味着
    "当前是哪个账号还没搞清楚"——此时读写公共的 ``box_cache.json`` 会静默串号，
    所以直接抛 ``CachePrefixMissing``，不再回退默认文件。

    默认文件只留给迁移 / 诊断工具显式访问（``allow_default=True``）。
    """
    base_dir = Path(__file__).resolve().parents[4]
    norm = normalize_cache_prefix(prefix) if prefix else ""
    if not norm and not allow_default:
        raise CachePrefixMissing(
            "缓存前缀为空：当前账号未知，不能读写公共缓存 box_cache.json"
        )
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
                    {"name": card.name, "cage": card.cage, "power": card.power}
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
                seen: set[str] = set()
                cards: list[Card] = []
                for raw in raw_cards:
                    card = _card_from_dict(raw)
                    if card is None or card.name in seen:
                        continue
                    seen.add(card.name)
                    cards.append(card)
                if cards:
                    # 列表按战力降序，缓存也按这个顺序存，读出来就是"从强到弱"
                    cards.sort(key=lambda c: (-(c.power or 0), c.name))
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
