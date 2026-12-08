"""P3 卡面层：一页拆成一张张卡，含掉到阈值以下的试用卡。"""

from __future__ import annotations

from action.basics.selection.page_cards import (
    MAX_PAGE_TRIAL_PROBES,
    RawHit,
    RoleProbe,
    overlap_ratio,
    probe_roles,
    resolve_cards,
    same_card,
)
from test_support.fakes import FakeBestResult, FakeRecognitionResult

OWNED = (100, 200, 60, 80)
TRIAL = (100, 100, 60, 80)
OTHER = (100, 400, 60, 80)

ROLES = {
    "里·超刻": {"name": "超刻", "template": ["t/超刻.png"]},
    "露西亚·逆冕": {"name": "逆冕", "template": ["t/逆冕.png"]},
}


class _Context:
    """按模板路径给结果；试用角标按 ROI 查表。"""

    def __init__(self, per_template, trials=()):
        self.per_template = per_template
        self.trials = {tuple(box) for box in trials}
        self.badge_calls: list[tuple] = []

    def run_recognition(self, entry, image=None, pipeline_override=None):
        if entry == "识别角色":
            templates = tuple(
                pipeline_override["识别角色"]["recognition"]["param"]["template"]
            )
            hits, all_items = self.per_template.get(templates, ([], []))
            best = hits[0] if hits else None
            return FakeRecognitionResult(
                hit=bool(hits),
                best_result=best,
                filtered_results=list(hits),
                all_results=list(all_items),
            )
        roi = tuple(pipeline_override["识别试用角色"]["recognition"]["param"]["roi"])
        self.badge_calls.append(roi)
        hit = roi in self.trials
        return FakeRecognitionResult(
            hit=hit, best_result=FakeBestResult(box=roi) if hit else None
        )


def _probe(role, hits=(), loose=()):
    return RoleProbe(role, tuple(RawHit(*hit) for hit in hits), tuple(RawHit(*hit) for hit in loose))


class TestGeometry:
    def test_same_card_tolerates_a_few_pixels(self):
        assert same_card((100, 200, 60, 80), (104, 203, 62, 80)) is True
        assert same_card((100, 200, 60, 80), (160, 200, 60, 80)) is False
        assert same_card((100, 200, 60, 80), (100, 330, 60, 80)) is False

    def test_overlap_ratio(self):
        assert overlap_ratio(OWNED, OWNED) == 1.0
        assert overlap_ratio(OWNED, TRIAL) == 0.0
        assert overlap_ratio((100, 200, 60, 80), (130, 200, 60, 80)) == 0.5


class TestProbeRoles:
    def test_splits_hits_from_below_threshold_candidates(self):
        context = _Context(
            {
                ("t/超刻.png",): (
                    [FakeBestResult(box=OWNED, score=0.93)],
                    [
                        FakeBestResult(box=OWNED, score=0.93),
                        FakeBestResult(box=TRIAL, score=0.62),
                        FakeBestResult(box=OTHER, score=0.45),
                    ],
                )
            }
        )

        probes = probe_roles(context, {"里·超刻": ROLES["里·超刻"]}, None)

        assert len(probes) == 1
        assert [hit.box for hit in probes[0].hits] == [OWNED]
        # 0.45 连框架收集线都没过，不算候选
        assert [hit.box for hit in probes[0].loose] == [OWNED, TRIAL]

    def test_roles_without_templates_are_skipped(self):
        context = _Context({})

        assert probe_roles(context, {"里·超刻": {"name": "超刻"}}, None) == []
        assert (
            probe_roles(context, {"里·超刻": ROLES["里·超刻"]}, None, matrix=True) == []
        )

    def test_hits_from_the_same_card_keep_the_best_score(self):
        context = _Context(
            {
                ("t/超刻.png",): (
                    [
                        FakeBestResult(box=OWNED, score=0.72),
                        FakeBestResult(box=(103, 202, 61, 80), score=0.94),
                    ],
                    [],
                )
            }
        )

        probes = probe_roles(context, {"里·超刻": ROLES["里·超刻"]}, None)

        assert [(hit.score, hit.box) for hit in probes[0].hits] == [
            (0.94, (103, 202, 61, 80))
        ]


class TestResolveCards:
    def test_same_box_keeps_the_better_role(self):
        context = _Context({}, trials=[OWNED])
        probes = [
            _probe("里·超刻", hits=[(0.88, OWNED)]),
            _probe("露西亚·逆冕", hits=[(0.60, OWNED)]),
        ]

        cards = resolve_cards(context, probes, None)

        assert [(card.name, card.trial) for card in cards] == [("里·超刻[试用]", True)]

    def test_below_threshold_trial_card_is_recovered(self):
        context = _Context({}, trials=[TRIAL])
        probes = [_probe("里·超刻", hits=[(0.93, OWNED)], loose=[(0.62, TRIAL)])]

        cards = resolve_cards(context, probes, None)

        assert [card.name for card in cards] == ["里·超刻[试用]", "里·超刻"]

    def test_below_threshold_box_without_badge_is_ignored(self):
        context = _Context({})  # 没有角标
        probes = [_probe("里·超刻", hits=[(0.93, OWNED)], loose=[(0.62, TRIAL)])]

        cards = resolve_cards(context, probes, None)

        assert [card.name for card in cards] == ["里·超刻"]

    def test_below_threshold_box_on_another_card_is_ignored(self):
        """候选压在别人认出的卡上：那是别人的卡，不能算成本角色的试用卡。"""
        context = _Context({}, trials=[TRIAL])
        probes = [
            _probe("里·超刻", hits=[(0.93, OWNED)], loose=[(0.62, TRIAL)]),
            _probe("露西亚·逆冕", hits=[(0.91, TRIAL)]),
        ]

        cards = resolve_cards(context, probes, None)

        assert [card.name for card in cards] == ["露西亚·逆冕[试用]", "里·超刻"]

    def test_cell_is_attributed_to_the_best_scoring_role(self):
        """一个框上的候选分属两个角色时按分数定归属，不看遍历顺序。"""
        context = _Context({}, trials=[TRIAL])
        probes = [
            # 超刻本页有本体；它的模板在逆冕的试用卡上挂着 0.62 的串味候选
            _probe("里·超刻", hits=[(0.93, OWNED)], loose=[(0.62, TRIAL)]),
            # 逆冕的试用卡自己也过不了阈值，但它在这个框上分更高
            _probe("露西亚·逆冕", loose=[(0.66, TRIAL)]),
        ]

        cards = resolve_cards(context, probes, None)

        # 归属给逆冕，而逆冕本页没有本体 → 配对判据直接挡掉，不能记成超刻[试用]
        assert [card.name for card in cards] == ["里·超刻"]

    def test_paired_role_with_better_score_gets_the_trial_card(self):
        context = _Context({}, trials=[TRIAL])
        probes = [
            _probe("里·超刻", hits=[(0.93, OWNED)], loose=[(0.62, TRIAL)]),
            _probe("露西亚·逆冕", hits=[(0.90, OTHER)], loose=[(0.66, TRIAL)]),
        ]

        cards = resolve_cards(context, probes, None)

        assert [card.name for card in cards] == [
            "露西亚·逆冕[试用]",
            "里·超刻",
            "露西亚·逆冕",
        ]

    def test_require_pair_skips_roles_without_a_body(self):
        context = _Context({}, trials=[TRIAL])
        probes = [_probe("里·超刻", loose=[(0.62, TRIAL)])]

        assert resolve_cards(context, probes, None) == []
        assert [
            card.name for card in resolve_cards(context, probes, None, require_pair=False)
        ] == ["里·超刻[试用]"]

    def test_recovery_is_bounded_per_page(self):
        context = _Context({})  # 全都没角标
        probes = [
            _probe(
                f"角色{index}",
                hits=[(0.9, (100, 100 + index * 200, 60, 80))],
                loose=[(0.66, (300, 100 + index * 200, 60, 80))],
            )
            for index in range(MAX_PAGE_TRIAL_PROBES + 4)
        ]

        resolve_cards(context, probes, None)

        # 每个角色认出本体先花一次角标识别，补试用卡那一步再受页级预算约束
        assert len(context.badge_calls) == len(probes) + MAX_PAGE_TRIAL_PROBES

    def test_higher_scoring_noise_consumes_the_budget(self):
        """已知残余限制：预算被分数更高的噪声格子吃满时，真试用卡探不到。"""
        trial = (100, 2400, 60, 80)
        context = _Context({}, trials=[trial])
        noise = [
            _probe(
                f"角色{index}",
                hits=[(0.9, (100, 100 + index * 200, 60, 80))],
                loose=[(0.68, (300, 200 + index * 200, 20, 20))],
            )
            for index in range(MAX_PAGE_TRIAL_PROBES)
        ]
        probes = [
            *noise,
            _probe("里·超刻", hits=[(0.93, (100, 3000, 60, 80))], loose=[(0.62, trial)]),
        ]

        cards = resolve_cards(context, probes, None)

        assert "里·超刻[试用]" not in [card.name for card in cards]

    def test_no_recovery_when_disabled(self):
        context = _Context({}, trials=[TRIAL])
        probes = [_probe("里·超刻", hits=[(0.93, OWNED)], loose=[(0.62, TRIAL)])]

        cards = resolve_cards(context, probes, None, recover_trial=False)

        assert [card.name for card in cards] == ["里·超刻"]

    def test_card_already_recognized_as_trial_is_not_duplicated(self):
        context = _Context({}, trials=[TRIAL])
        probes = [_probe("里·超刻", hits=[(0.93, TRIAL)], loose=[(0.62, OWNED)])]

        cards = resolve_cards(context, probes, None)

        assert [card.name for card in cards] == ["里·超刻[试用]"]
