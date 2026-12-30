"""Fake Maa Framework objects for agent unit tests."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class FakeBestResult:
    box: tuple[int, int, int, int]
    text: str = ""
    score: float = 0.0
    cls_index: int = -1


@dataclass
class FakeRecognitionResult:
    hit: bool = False
    best_result: FakeBestResult | None = None
    filtered_results: list[FakeBestResult] = field(default_factory=list)
    # 框架会把「低于阈值但仍 ≥0.5」的候选也挂进 all_results，测试用它复现误认。
    all_results: list[FakeBestResult] = field(default_factory=list)


@dataclass
class FakeJob:
    image: bytes = b"fake"

    def wait(self) -> FakeJob:
        return self

    def get(self) -> bytes:
        return self.image


@dataclass
class FakeActionDetail:
    success: bool = True


@dataclass
class FakeController:
    clicks: list[tuple[int, int]] = field(default_factory=list)
    swipes: list[tuple[int, int, int, int, int]] = field(default_factory=list)
    image: bytes = b"fake"
    image_seq: list = field(default_factory=list)
    screencap_count: int = 0
    # 控制器标识：UID 模块按 info["type"] 分支取硬件码
    info: dict[str, Any] = field(default_factory=lambda: {"type": "adb", "adb_serial": "test-serial"})
    uuid: str = "fake-uuid"

    def post_screencap(self) -> FakeJob:
        self.screencap_count += 1
        if self.image_seq:
            return FakeJob(image=self.image_seq.pop(0))
        return FakeJob(image=self.image)

    def post_click(self, x: int, y: int) -> FakeJob:
        self.clicks.append((x, y))
        return FakeJob()

    def post_swipe(
        self, x1: int, y1: int, x2: int, y2: int, duration: int
    ) -> FakeJob:
        self.swipes.append((x1, y1, x2, y2, duration))
        return FakeJob()


def _merge_nodes(node_data: dict[str, dict[str, Any]], patch: dict[str, Any]) -> None:
    """按真框架的语义把 patch 合进节点表：字段替换、attach 按 key merge。"""
    for node_name, node_patch in patch.items():
        current = node_data.setdefault(node_name, {})
        if not isinstance(node_patch, dict):
            continue
        # 真框架对 attach 是「按 key merge」，缺键不会清空旧值（见
        # action/basics/selection/roster.py 的说明）；这里要一模一样，
        # 否则「只写 attach 里的单个键」的用例会被假象坑掉。
        attach = node_patch.get("attach")
        old_attach = current.get("attach")
        if isinstance(attach, dict) and isinstance(old_attach, dict):
            merged = dict(node_patch)
            merged["attach"] = {**old_attach, **attach}
            current.update(merged)
            continue
        current.update(node_patch)


@dataclass
class FakeResource:
    """resource 级 override：和 context 级写到同一份节点表（真框架也是这样）。"""

    node_data: dict[str, dict[str, Any]] = field(default_factory=dict)
    overrides: list[dict[str, Any]] = field(default_factory=list)

    def override_pipeline(self, patch: dict[str, Any]) -> bool:
        self.overrides.append(patch)
        _merge_nodes(self.node_data, patch)
        return True


@dataclass
class FakeTasker:
    controller: FakeController = field(default_factory=FakeController)
    resource: FakeResource = field(default_factory=FakeResource)
    stopping: bool = False


@dataclass
class FakeContext:
    """Minimal Maa Context stand-in for unit tests."""

    recognition_map: dict[str, FakeRecognitionResult] = field(default_factory=dict)
    check_role_results: list[FakeRecognitionResult | None] = field(default_factory=list)
    check_role_calls: list[dict[str, Any]] = field(default_factory=list)
    # 同一个节点接连被调多次时，用队列按次给结果（例如三张卡各读一次名字）
    result_seq: dict[str, list[FakeRecognitionResult | None]] = field(
        default_factory=dict
    )
    recognition_calls: list[dict[str, Any]] = field(default_factory=list)
    node_data: dict[str, dict[str, Any]] = field(default_factory=dict)
    pipeline_overrides: list[dict[str, Any]] = field(default_factory=list)
    actions: list[str] = field(default_factory=list)
    tasks: list[str] = field(default_factory=list)
    tasker: FakeTasker = field(default_factory=FakeTasker)
    # 缓存前缀现在由 UID 模块写进「UID信息」节点（resource 级）。默认给一份，
    # 模拟"已识别"；测"前缀缺失"的行为时显式传空串。
    uid_prefix: str = "main"

    def __post_init__(self) -> None:
        # resource 级覆盖和 context 级覆盖在真框架里都落到同一份节点表上，
        # 这里让 FakeResource 直接写 context 的 node_data，读起来才和真框架一致。
        self.tasker.resource.node_data = self.node_data
        if self.uid_prefix:
            node = self.node_data.setdefault("UID信息", {})
            attach = node.setdefault("attach", {})
            attach.setdefault("cache_prefix", self.uid_prefix)

    def run_recognition(
        self,
        entry: str,
        image: Any = None,
        pipeline_override: dict[str, Any] | None = None,
    ) -> FakeRecognitionResult | None:
        self.recognition_calls.append(
            {"entry": entry, "image": image, "pipeline_override": pipeline_override}
        )
        if entry == "检查角色":
            self.check_role_calls.append(
                {
                    "entry": entry,
                    "image": image,
                    "pipeline_override": pipeline_override,
                }
            )
            if self.check_role_results:
                return self.check_role_results.pop(0)
            return FakeRecognitionResult(hit=False)

        queued = self.result_seq.get(entry)
        if queued:
            return queued.pop(0)

        if entry in self.recognition_map:
            return self.recognition_map[entry]

        return FakeRecognitionResult(hit=False)

    def get_node_data(self, name: str) -> dict[str, Any] | None:
        return self.node_data.get(name)

    def override_pipeline(self, patch: dict[str, Any]) -> bool:
        self.pipeline_overrides.append(patch)
        _merge_nodes(self.node_data, patch)
        # 真框架返回 bool（MaaContextOverridePipeline）；调用方用它判成败，别给 None。
        return True

    def run_action(
        self,
        entry: str,
        pipeline_override: dict[str, Any] | None = None,
    ) -> FakeActionDetail:
        self.actions.append(entry)
        return FakeActionDetail()

    def run_task(
        self,
        entry: str,
        pipeline_override: dict[str, Any] | None = None,
    ) -> None:
        self.tasks.append(entry)


def make_hit(
    box: tuple[int, int, int, int] = (100, 200, 40, 40),
    *,
    score: float = 0.9,
) -> FakeRecognitionResult:
    best = FakeBestResult(box=box, score=score)
    return FakeRecognitionResult(hit=True, best_result=best, filtered_results=[best])


def make_qte_hit(
    *detections: tuple[int, tuple[int, int, int, int]],
) -> FakeRecognitionResult:
    matches = [
        FakeBestResult(box=box, score=0.9, cls_index=index)
        for index, box in detections
    ]
    return FakeRecognitionResult(
        hit=True, best_result=matches[0], filtered_results=matches, all_results=matches
    )


def make_miss() -> FakeRecognitionResult:
    return FakeRecognitionResult(hit=False)
