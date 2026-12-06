"""Phase 3: scoring, diagnosis, CP3 and the traceable report, on T1 with the test double (no LLM)."""
import copy

import pytest
import yaml

from engine import diagnosis as dxm
from engine import scoring
from engine.common import load_config, read_json
from tests.test_phase2_pipeline import _t1_to_cp2


@pytest.fixture
def t1_run(monkeypatch, tmp_path):
    return _t1_to_cp2(monkeypatch, tmp_path)


def test_t1_scores_and_diagnosis(t1_run):
    s = read_json(t1_run.dir / "scores.json")
    ind, con = s["indicators"], s["constructs"]
    assert ind["SO3"]["score"] == 1 and ind["SO3"]["sample"] == 16          # 11/16 postings stress procedure
    assert ind["SO4"]["score"] == 1                                          # 24/64 = 38 % > 30 %
    assert ind["CA4"]["score"] == 3                                          # only C rows: claim ceiling (R2)
    assert ind["EC2"]["score"] is None and ind["EC2"]["confidence"] == "Insufficient"   # R5: never 1
    assert ind["DI1"]["category"] == "reciprocal"
    assert con["DA"]["score"] == 5 and con["SO"]["score"] == 1
    assert con["CA"]["score"] is None                                         # fewer than 2 rated indicators (D-04)
    dx = read_json(t1_run.dir / "diagnosis.json")
    fired = {f["rule_id"] for f in dx["fired"]}
    assert fired == {"M1", "M2"}                                              # T1 expected (MT Table 9)
    assert set(dx["cannot_assess"]) == {"M3", "M4"}                           # evidence gaps, not "no misfit"
    assert any(t["rules"] == ["M1", "M2"] for t in dx["compound_tensions"])
    assert "sensitivity" in dx


def test_cp3_and_report(t1_run):
    p = t1_run.dir / "cp3_selection.yaml"
    cp3 = yaml.safe_load(p.read_text(encoding="utf-8"))
    assert {i["rule_id"] for i in cp3["items"]} == {"M1", "M2"}
    t1_run.state["analyst"] = "M7"
    assert "CP3 incomplete" in t1_run.drive()                                 # the tool never chooses
    cp3["analyst"] = "M7"
    for it in cp3["items"]:
        it["chosen"] = [it["available"][0]]
        it["rationale"] = "test"
    p.write_text(yaml.safe_dump(cp3), encoding="utf-8")
    msg = t1_run.drive()
    assert t1_run.state["status"] == "done", msg
    rep = read_json(t1_run.dir / "report.json")
    assert rep["trace_check"]["pass"]
    assert rep["synthetic"] and "SYNTHETIC" in (t1_run.dir / "report.html").read_text(encoding="utf-8")
    assert any(d["drop_reason"] == "no valid evidence citation" for d in rep["dropped_statements"])
    assert all("E999" not in o["evidence_ids"] for o in rep["options"])       # invented citations removed
    assert len(rep["chosen_options"]) == 2
    md = (t1_run.dir / "report.md").read_text(encoding="utf-8")
    assert "Misfit matrix" in md and "Evidence appendix" in md


def _scores(t1_run):
    return read_json(t1_run.dir / "scores.json")


def test_regulation_shift_and_band_flag(t1_run):
    cfg = load_config()
    s = copy.deepcopy(_scores(t1_run))
    s["constructs"]["SO"]["score"] = 2.3                 # between 2.0 (regulated) and 2.5 (base)
    s["context"]["regulatory_intensity"] = "high"
    r = dxm.diagnose(s, cfg)["rules"]["M1"]
    assert not r["fired"] and r["band_flag"]["id"] == "REG_CONSTRAINT" and r["thresholds"]["so_low"] == 2.0
    s["context"]["regulatory_intensity"] = "low"
    s["context"]["environmental_uncertainty"] = "high"   # +1.0 → so_low 3.5
    s["constructs"]["SO"]["score"] = 3.2
    assert dxm.diagnose(s, cfg)["rules"]["M1"]["fired"]


def test_fit_and_gap_outcomes(t1_run):
    cfg = load_config()
    s = copy.deepcopy(_scores(t1_run))
    for c, v in {"DA": 3.0, "SO": 3.0, "CA": 3.0, "EC": 3.0}.items():
        s["constructs"][c].update(score=v, confidence="Medium")
    s["indicators"]["DI1"]["category"] = "pooled"
    for i in ("CA2", "CA3", "CA1"):
        s["indicators"][i].update(score=3.0, confidence="Medium")
    dx = dxm.diagnose(s, cfg)
    assert not dx["fired"] and dx["outcome"]["id"] == "FIT"
    s["constructs"]["DA"]["score"] = 3.9
    assert dxm.diagnose(s, cfg)["outcome"]["id"] == "GAP"


def test_hypothesis_label_and_sensitivity(t1_run):
    cfg = load_config()
    s = copy.deepcopy(_scores(t1_run))
    s["constructs"]["SO"]["confidence"] = "Low"
    m1 = dxm.diagnose(s, cfg)["rules"]["M1"]
    assert m1["fired"] and m1["label"] == "HYPOTHESIS"
    s["constructs"]["SO"]["score"] = 2.4                 # within 0.5 of so_low 2.5 → fragile
    assert "M1" in dxm.diagnose(s, cfg)["sensitivity"]["fragile_rules"]


def test_small_firm_excludes_ec1_and_announced_stage_substitutes(t1_run, monkeypatch):
    cfg = load_config()
    rows = t1_run.rows
    intake = dict(read_json(t1_run.dir / "intake_report.json"), register=t1_run.register)
    intake["context"] = dict(intake["context"], size="small", transformation_stage="announced")
    for r in rows:                                       # make EC1 an explicit 'no unit'
        if r["indicator"] == "EC1":
            r["structured_fields"]["unit_exists"] = "no"
    s = scoring.score_case(rows, intake, {"items": []}, t1_run.case, cfg)
    assert "EC1" in s["excluded_from_mean"]
    assert s["indicators"]["EC1"]["score"] == 1
