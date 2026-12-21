"""Registration gates: good items pass every gate; each bad item fails for its specific rule."""
import pytest

import aegis_sdk
from aegis_sdk import GATE_ORDER, check
from tests.unit.sdk.fixtures import bad_import_item as bi
from tests.unit.sdk.fixtures import bad_items as b
from tests.unit.sdk.fixtures import good_items as g

GOOD = [g.TrailingReturn, g.TopK, g.TrendRegime, g.MeanLabelModel, g.FakePrices, b.IdentityScore, bi.ExternalImportsSocket]


@pytest.mark.parametrize("cls", GOOD, ids=lambda c: c.id)
def test_good_item_passes_every_gate(cls):
    report = check(cls)
    assert report.passed, report.format()
    assert [r.gate for r in report.results] == list(GATE_ORDER)
    assert report.result("canary").status == "skipped"  # needs the executor (Phase 2)


# (item, gate that must fail, issue code that must appear)
BAD = [
    (b.NoManifest, "static", "manifest_missing"),
    (b.BadIdAndVersion, "static", "bad_id"),
    (b.BadIdAndVersion, "static", "bad_version"),
    (b.UnboundedParams, "static", "param_unbounded"),
    (b.UnboundedParams, "static", "param_no_description"),
    (b.WeakManifest, "static", "summary_length"),
    (b.WeakManifest, "static", "explanation_short"),
    (b.WeakManifest, "static", "no_failure_modes"),
    (b.WeakManifest, "static", "no_examples"),
    (b.ReadsClock, "static", "clock_read"),
    (b.HelperReadsClock, "static", "clock_read"),
    (b.GlobalRng, "static", "global_rng"),
    (bi.ImportsSocket, "static", "forbidden_import"),
    (b.EmitsPrices, "static", "not_emittable"),
    (b.SourceWithInputs, "static", "source_inputs"),
    (b.WrongExample, "examples", "example_mismatch"),
    (b.RaisesOnNan, "contract", "raised"),
    (b.FailsAtUpperBound, "contract", "raised"),
    (b.MutatesInput, "contract", "input_mutated"),
    (b.EmitsInf, "contract", "output_invalid"),
    (b.WrongOutputs, "contract", "output_undeclared"),
    (b.HiddenState, "determinism", "nondeterministic"),
    (b.EarlySource, "contract", "available_before_date"),
    (b.RestatingSource, "leakage", "restatement"),
    (b.CoreOutsideLibrary, "trust", "core_outside_repo"),
]


@pytest.mark.parametrize("cls,gate,code", BAD, ids=lambda x: getattr(x, "id", str(x)))
def test_bad_item_fails_its_gate(cls, gate, code):
    report = check(cls)
    assert not report.passed
    result = report.result(gate)
    assert result.status == "fail", report.format()
    assert code in {i.code for i in result.issues}, report.format()


def test_every_issue_has_a_message():
    for cls, _, _ in BAD:
        for r in check(cls).results:
            for i in r.issues:
                assert i.message.strip()


def test_fatal_static_issue_skips_later_gates():
    report = check(b.NoManifest)
    assert all(r.status == "skipped" for r in report.results[1:])
    assert "manifest_missing" in report.results[1].note


def test_upper_bound_failure_names_case_and_params():
    issue = check(b.FailsAtUpperBound).result("contract").issues[0]
    assert "min_history" in issue.message and "upper-bound" in issue.message


def test_mutating_item_cannot_corrupt_manifest_data():
    before = aegis_sdk.fingerprint(b._SCORES)
    check(b.MutatesInput)
    assert aegis_sdk.fingerprint(b._SCORES) == before
    assert check(b.IdentityScore).passed


def test_external_trust_relaxes_import_rules_only():
    assert not check(bi.ImportsSocket).passed
    report = check(bi.ExternalImportsSocket)
    assert report.passed and "subprocess" in report.result("trust").note


def test_not_an_item():
    report = check(int)
    assert not report.passed and "not_an_item" in report.issue_codes()


def test_report_serializes():
    import json
    d = check(b.WeakManifest).to_dict()
    assert json.loads(json.dumps(d))["passed"] is False
