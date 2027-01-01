"""兑换码的选择和消耗记录，使用临时工作目录隔离真实记录。"""

import json
from types import SimpleNamespace

from action.basics.RedmeeCode import CheckRedeemCode, RedeemCode, load_redeemed_codes
from test_support.fakes import FakeContext


def _check(context, codes):
    argv = SimpleNamespace(custom_recognition_param=json.dumps({"code": codes}))
    return CheckRedeemCode().analyze(context, argv)


def test_check_only_selects_and_mark_only_consumes_one_code(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    context = FakeContext()
    codes = ["FIRST", "FIRST", "SECOND"]
    mark = RedeemCode()

    assert _check(context, codes).detail["code"] == "FIRST"
    assert not (tmp_path / "inv_code.json").exists()
    assert mark.run(context, None).success
    assert mark.run(context, None).success
    assert load_redeemed_codes() == ["FIRST"]

    assert _check(context, codes).detail["code"] == "SECOND"
    assert mark.run(context, None).success
    assert load_redeemed_codes() == ["FIRST", "SECOND"]
    assert _check(FakeContext(), codes) is None
    assert context.tasks == []


def test_empty_list_and_missing_input_leave_record_untouched(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    context = FakeContext()
    assert _check(context, []) is None
    assert not RedeemCode().run(context, None).success
    assert not (tmp_path / "inv_code.json").exists()


def test_mark_fails_if_record_becomes_unreadable(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    context = FakeContext()
    path = tmp_path / "inv_code.json"
    path.write_text('{"inv_code": ["OLD"]}', encoding="utf-8")
    assert _check(context, ["OLD", "NEW"]).detail["code"] == "NEW"

    path.write_text("{", encoding="utf-8")
    assert not RedeemCode().run(context, None).success
    assert _check(context, ["OLD", "NEW"]) is None
    assert path.read_text(encoding="utf-8") == "{"
