"""Scoring engine (MT §3, §5.2, §6; Phase 3). Deterministic: no LLM, every rule read from config.

score_case(rows, intake, cp2, case, cfg) -> dict written to scores.json

Per indicator (codebook.yaml scoring_method):
  anchored     median level of the accepted rows of the highest-precedence class present (D-02, R6 F > T > E > C)
  share_band   bands evaluated on counts: SO3 posting codes, SO4/CA3 review-theme shares (D-02, R4)
  categorical  DI1 modal category, tie resolved at CP2 (D-11)
  structured   EC1 from unit_exists + integration_link (D-08)
Then: R2 claim ceiling, R5 Insufficient (never 1), confidence ladder with R1 independence, R3 recency, R6 cap,
context modifiers (modifiers.yaml), construct means and construct confidence (D-04).
Every step leaves a plain-language trace line for the Show Evidence view.
"""
from __future__ import annotations

import statistics
from collections import Counter

from engine import checkpoints as cp
from engine.common import months_between, to_date
from engine.expr import MISSING, evaluate

GRADES = ["High", "Medium", "Low", "Insufficient"]          # best to worst (evidence_rules.yaml confidence.grades)


def _worse(a: str, b: str) -> str:
    return a if GRADES.index(a) >= GRADES.index(b) else b


def _down(g: str, steps: int = 1) -> str:
    return GRADES[min(GRADES.index(g) + steps, len(GRADES) - 1)]


def _cap(g: str, cap: str) -> str:
    return _worse(g, cap)


def band_label(score, cfg) -> str | None:
    if score is None:
        return None
    for b in cfg["codebook"]["score_bands"]:
        if "max_inclusive" in b and score <= b["max_inclusive"]:
            return b["label"]
        if "max_exclusive" in b and score < b["max_exclusive"]:
            return b["label"]
        if "min_inclusive" in b and score >= b["min_inclusive"]:
            return b["label"]
    return None


def effective_context(intake: dict, cp2: dict) -> tuple[dict, list[str]]:
    """Form A context with CP2 modifier answers applied (MT Table 11)."""
    ctx = dict(intake["context"])
    notes = []
    for it in cp2.get("items", []):
        if it["type"] == "modifier":
            key = it["id"].removeprefix("MOD_")
            if it["answer"] != ctx.get(key):
                notes.append(f"CP2: analyst changed {key} from '{ctx.get(key)}' to '{it['answer']}'.")
            ctx[key] = it["answer"]
    return ctx, notes


# ------------------------------------------------------------------ helpers
def _publisher_key(row: dict, register: dict, cfg: dict) -> str:
    src = register.get(row["source_id"], {})
    st = cfg["source_checklist"]["source_types"].get(src.get("source_type"), {})
    rule = cfg["evidence_rules"]["rules"]["R1_triangulation"]
    if rule.get("company_publisher_is_one") and st.get("company_published"):
        return "__company__"
    if rule.get("independence") == "distinct_source":
        return row["source_id"]
    return (src.get("publisher") or row["source_id"]).strip().lower()


def _confidence(rows: list[dict], register: dict, cfg: dict, as_of, contradiction: bool, trace: list[str]) -> str:
    """Indicator confidence: ladder (D-03) then recency (R3) and contradiction (R6) adjustments."""
    if not rows:
        return "Insufficient"
    er = cfg["evidence_rules"]
    strong_classes = set(er["rules"]["R1_triangulation"]["strong_classes"])
    pubs = {_publisher_key(r, register, cfg) for r in rows}
    strong = {r["source_id"] for r in rows if cp.final_class(r) in strong_classes}
    ind_n, strong_n = len(pubs), len(strong)
    if ind_n >= 2 and strong_n >= 1 and not contradiction:
        g = "High"
    elif ind_n >= 2 or strong_n >= 1:
        g = "Medium"
    else:
        g = "Low"
    trace.append(f"Confidence ladder: {ind_n} independent publisher(s), {strong_n} source(s) of class F/T"
                 f"{', contradiction' if contradiction else ''} → {g} (R1, D-03).")
    limit = er["rules"]["R3_recency"]["downgrade_after_months"]
    dates = [to_date(register.get(r["source_id"], {}).get("date") or r.get("source_date")) for r in rows]
    dates = [d for d in dates if d]
    if dates and as_of and months_between(max(dates), as_of) > limit:
        g2 = _down(g)
        trace.append(f"Recency: newest supporting source is older than {limit} months → {g} downgraded to {g2} (R3).")
        g = g2
    if contradiction:
        cap = er["rules"]["R6_contradiction"]["confidence_cap"]
        if GRADES.index(g) < GRADES.index(cap):
            trace.append(f"Contradiction: confidence capped at {cap} (R6).")
        g = _cap(g, cap)
    return g


def _top_class_rows(rows: list[dict], cfg: dict) -> tuple[str | None, list[dict]]:
    for c in cfg["evidence_rules"]["precedence"]:
        sel = [r for r in rows if cp.final_class(r) == c]
        if sel:
            return c, sel
    return None, []


def _contradiction_rows(rows: list[dict], cfg: dict) -> bool:
    gap = cfg["evidence_rules"]["rules"]["R6_contradiction"]["min_level_gap"]
    lv = [cp.final_level(r) for r in rows if cp.final_level(r) is not None]
    return bool(lv) and max(lv) - min(lv) >= gap


# ------------------------------------------------------------- per method
def _anchored(ind: str, spec: dict, rows: list[dict], cp2_items: dict, cfg: dict, trace: list[str]):
    rated = [r for r in rows if cp.final_level(r) is not None]
    if not rated:
        return None, [], False
    contradiction = _contradiction_rows(rated, cfg)
    item = cp2_items.get(f"CONTRA_{ind}")
    if item and item.get("answer") not in (None, "", "default"):
        chosen = [r for r in rated if r["evidence_id"] == item["answer"]]
        trace.append(f"CP2: analyst gave precedence to {item['answer']} ({item.get('reason')}).")
        score = float(cp.final_level(chosen[0]))
        return score, chosen, contradiction
    cls, sel = _top_class_rows(rated, cfg)
    lv = sorted(cp.final_level(r) for r in sel)
    score = float(statistics.median(lv))
    others = sorted({cp.final_class(r) for r in rated} - {cls})
    trace.append(f"Anchored: median of class-{cls} levels {lv} = {score:g}"
                 + (f"; lower-precedence classes {others} reported but not decisive (R6 precedence)." if others else "."))
    if not spec.get("claim_ceiling_exempt"):
        ceiling = cfg["evidence_rules"]["rules"]["R2_claim_ceiling"]["ceiling"]
        if all(cp.final_class(r) == "C" for r in rated) and score > ceiling:
            trace.append(f"Claim ceiling: only company claims (C) → score capped from {score:g} to {ceiling} (R2).")
            score = float(ceiling)
    return score, rated, contradiction


def _bands(spec: dict, variables: dict) -> tuple[int, str]:
    for b in spec["bands"]:
        if b["rule"].strip() == "otherwise" or evaluate(b["rule"], variables) is True:
            return b["score"], b["anchor"]
    raise ValueError(f"no band matched for {variables}")


def _sf(r: dict, k: str):
    return (r.get("structured_fields") or {}).get(k)


def _share_band(ind: str, spec: dict, rows: list[dict], cfg: dict, as_of, trace: list[str]):
    req = spec.get("evidence_class_required")
    if req:
        dropped = [r["evidence_id"] for r in rows if cp.final_class(r) != req]
        rows = [r for r in rows if cp.final_class(r) == req]
        if dropped:
            trace.append(f"Rows {dropped} ignored: {ind} needs class {req}.")
    if "row_codes" in spec:                               # SO3: one row per posting
        coded = [r for r in rows if _sf(r, "posting_code") in spec["row_codes"]]
        n = len(coded)
        if n < spec["min_sample"]:
            trace.append(f"Only {n} coded posting(s); {ind} needs at least {spec['min_sample']} (MT Table 4) → Insufficient.")
            return None, [], n
        coded = coded[: spec.get("max_sample", n)]
        cnt = Counter(_sf(r, "posting_code") for r in coded)
        v = {f"{c}_share": cnt[c] / len(coded) for c in spec["row_codes"]}
        score, anchor = _bands(spec, v)
        trace.append(f"Share band over {len(coded)} postings: " + ", ".join(f"{k} {x:.0%}" for k, x in v.items())
                     + f" → {score} ('{anchor}').")
        return float(score), coded, len(coded)
    # SO4 / CA3: review-theme aggregates (R4)
    themes = spec.get("themes") or [spec["theme"]]
    max_age = cfg["evidence_rules"]["rules"]["R3_recency"]["employee_review_max_age_months"]
    usable = []
    for r in rows:
        n, cnt, end = _sf(r, "n_reviews"), _sf(r, "theme_count"), to_date(_sf(r, "period_end"))
        if _sf(r, "theme") not in themes or n is None or cnt is None:
            continue
        if end and as_of and months_between(end, as_of) > max_age:
            trace.append(f"{r['evidence_id']} excluded: review period ended more than {max_age} months before the analysis date (R3).")
            continue
        usable.append(r)
    by_src: dict[str, dict] = {}
    for r in usable:
        by_src.setdefault(r["source_id"], {})[_sf(r, "theme")] = r
    complete = {s: d for s, d in by_src.items() if set(themes) <= set(d)}
    if not complete:
        trace.append(f"No review aggregate reports counts for {themes} → Insufficient (R5"
                     + (", A-08: both theme counts needed" if len(themes) > 1 else "") + ").")
        return None, [], 0
    src, d = max(complete.items(), key=lambda kv: (max(_sf(r, "n_reviews") for r in kv[1].values()),
                                                    str(max(str(_sf(r, "period_end")) for r in kv[1].values()))))
    n = max(_sf(r, "n_reviews") for r in d.values())
    if n < spec["min_sample"]:
        trace.append(f"{src} covers {n} reviews; at least {spec['min_sample']} are needed (R4) → Insufficient.")
        return None, [], n
    v = {f"{t}_share": _sf(d[t], "theme_count") / _sf(d[t], "n_reviews") for t in themes}
    if len(themes) == 1:
        v = {"theme_share": v[f"{themes[0]}_share"]}
    score, anchor = _bands(spec, v)
    trace.append(f"Theme shares from {src} (n = {n} reviews): " + ", ".join(f"{k} {x:.0%}" for k, x in v.items())
                 + f" → {score} ('{anchor}'). " + cfg["evidence_rules"]["rules"]["R4_employee_review_discipline"]["bias_disclosure"])
    return float(score), list(d.values()), n


def _categorical(ind: str, spec: dict, rows: list[dict], cp2_items: dict, cfg: dict, trace: list[str]):
    cats = [(r, r.get("analyst_category") or r.get("proposed_category")) for r in rows]
    cats = [(r, c) for r, c in cats if c in spec["categories"]]
    if not cats:
        return None, []
    cnt = Counter(c for _, c in cats)
    top = cnt.most_common()
    if len(top) > 1 and top[0][1] == top[1][1]:
        ans = (cp2_items.get(f"TIE_{ind}") or {}).get("answer")
        if not ans:
            trace.append(f"Tie {dict(cnt)} not resolved at CP2 → Insufficient.")
            return None, []
        trace.append(f"Tie {dict(cnt)} resolved by the analyst at CP2: {ans} (D-11).")
        cat = ans
    else:
        cat = top[0][0]
        trace.append(f"Modal category of {len(cats)} row(s) {dict(cnt)} → {cat} (D-11).")
    return cat, [r for r, c in cats if c == cat]


def _structured(ind: str, spec: dict, rows: list[dict], cfg: dict, trace: list[str]):
    mapped = []
    for r in rows:
        f = {k: _sf(r, k) for k in spec["fields"]}
        for m in spec["mapping"]:
            if evaluate(m["when"], f) is True:
                mapped.append((r, m["score"], f, m["anchor"]))
                break
    if not mapped:
        trace.append(f"No row states whether an exploratory unit exists → Insufficient ({spec.get('absence_rule', 'R5')}).")
        return None, [], {}
    for c in cfg["evidence_rules"]["precedence"]:
        sel = [m for m in mapped if cp.final_class(m[0]) == c]
        if sel:
            break
    score = float(statistics.median(s for _, s, _, _ in sel))
    fields = {k: Counter(f[k] for _, _, f, _ in sel).most_common(1)[0][0] for k in spec["fields"]}
    trace.append(f"Structured: {[(m[0]['evidence_id'], m[3]) for m in sel]} → {score:g}; fields {fields} (D-08).")
    return score, [m[0] for m in sel], fields


# ------------------------------------------------------------------- main
def score_case(rows: list[dict], intake: dict, cp2: dict, case: dict, cfg: dict) -> dict:
    cb, mods = cfg["codebook"], cfg["modifiers"]
    register = intake.get("register") or {}
    if not register:
        from engine.intake import load_case
        from engine.common import ROOT
        _, register = load_case(ROOT / "cases" / case["case_id"])
    as_of = to_date(case.get("as_of_date") or intake["context"].get("as_of_date"))
    ctx, ctx_notes = effective_context(intake, cp2)
    cp2_items = {it["id"]: it for it in cp2.get("items", [])}
    accepted = [r for r in rows if r.get("analyst_decision") in ("accepted", "edited")]
    applied: list[dict] = []                      # every modifier effect, for Show Evidence

    indicators: dict[str, dict] = {}
    for ind, spec in cb["indicators"].items():
        trace: list[str] = []
        rs = [r for r in accepted if r["indicator"] == ind]
        held = [r for r in rs if "e_older_24m" in (r.get("flags") or []) and spec["scoring_method"] == "anchored"]
        if held:
            rs = [r for r in rs if r not in held]
            trace.append(f"{[r['evidence_id'] for r in held]} excluded: employee reviews older than 24 months (R3).")
        # ownership: SO2 needs parent-level evidence (D-14)
        for eff in (mods["modifiers"]["ownership"]["effects"].get(ctx.get("ownership")) or []):
            if eff["type"] == "require_parent_evidence" and eff["indicator"] == ind:
                ans = (cp2_items.get("OWN_SO2") or {}).get("answer", "keep")
                if ans == "keep":
                    before = len(rs)
                    rs = [r for r in rs if r.get("level_scope") == "parent"]
                    trace.append(f"Ownership '{ctx['ownership']}': only parent-level rows count ({len(rs)} of {before}) (D-14).")
                    applied.append({"modifier": "ownership", "effect": "require_parent_evidence", "indicator": ind})
                    if not rs:
                        trace.append(eff["pending_label"])
                else:
                    trace.append(f"Ownership rule overridden at CP2: {(cp2_items['OWN_SO2']).get('reason')}.")
        method = spec["scoring_method"]
        out = {"indicator": ind, "construct": spec["construct"], "name": spec["name"], "method": method,
               "score": None, "category": None, "fields": None, "evidence_ids": [], "sample": None}
        contradiction = False
        if method == "anchored":
            score, used, contradiction = _anchored(ind, spec, rs, cp2_items, cfg, trace)
        elif method == "share_band":
            score, used, out["sample"] = _share_band(ind, spec, rs, cfg, as_of, trace)
        elif method == "categorical":
            out["category"], used = _categorical(ind, spec, rs, cp2_items, cfg, trace)
            score = None
        else:
            score, used, out["fields"] = _structured(ind, spec, rs, cfg, trace)
        out["score"] = score
        out["evidence_ids"] = [r["evidence_id"] for r in used]
        has_value = score is not None or out["category"] is not None
        out["confidence"] = _confidence(used, register, cfg, as_of, contradiction, trace) if has_value else "Insufficient"
        out["contradiction"] = contradiction
        if not has_value:
            if not rs and not trace:
                trace.append("No accepted evidence addresses this indicator → Insufficient, not 1 (R5).")
            out["missing_evidence"] = spec.get("additional_evidence_prompts") or []
        out["band"] = band_label(score, cfg)
        out["trace"] = trace
        indicators[ind] = out

    # ------------------------------------------- indicator-level modifiers
    excluded: dict[str, str] = {}
    life = mods["modifiers"]["life_cycle_stage"]["effects"].get(ctx.get("life_cycle_stage")) or []
    for eff in life:
        i = indicators[eff["indicator"]]
        if eff["type"] == "annotate" and i["score"] is not None and evaluate(eff["when"], {eff["indicator"]: i["score"]}) is True:
            i["trace"].append("Life-cycle note: " + eff["text"])
            applied.append({"modifier": "life_cycle_stage", "effect": "annotate", "indicator": eff["indicator"], "text": eff["text"]})
    substitutions = []
    for eff in mods["modifiers"]["transformation_stage"]["effects"].get(ctx.get("transformation_stage")) or []:
        i = indicators[eff["indicator"]]
        if eff["type"] == "too_early" and i["score"] is not None and evaluate(eff["when"], {eff["indicator"]: i["score"]}) is True:
            i["label"] = eff["label"]
            i["trace"].append(f"Transformation stage '{ctx['transformation_stage']}': {eff['label']} (D-15).")
            if eff.get("exclude_from_mean"):
                excluded[eff["indicator"]] = eff["label"]
            if eff.get("rule_substitution"):
                substitutions.append(eff["rule_substitution"])
            applied.append({"modifier": "transformation_stage", "effect": "too_early", "indicator": eff["indicator"]})
    for eff in mods["modifiers"]["size"]["effects"].get(ctx.get("size")) or []:
        if eff["type"] == "exclude_from_mean":
            i = indicators[eff["indicator"]]
            if i["score"] is None or i["score"] == 1:
                excluded[eff["indicator"]] = eff["note"]
                i["trace"].append(f"Small firm: excluded from the {i['construct']} mean. {eff['note']}")
                applied.append({"modifier": "size", "effect": "exclude_from_mean", "indicator": eff["indicator"]})

    # --------------------------------------------------------- constructs
    cfg_c = cfg["evidence_rules"]["confidence"]["construct"]
    constructs = {}
    for c, spec in cb["constructs"].items():
        members = [i for i in spec["mean_of"] if i not in excluded and cb["indicators"][i].get("in_construct_mean", True)]
        rated = [i for i in members if indicators[i]["score"] is not None]
        trace = []
        if len(rated) < spec["min_rated_indicators"]:
            score, conf = None, "Insufficient"
            trace.append(f"Only {len(rated)} of {len(members)} indicators rated; at least {spec['min_rated_indicators']} needed (D-04) → Insufficient.")
        else:
            score = sum(indicators[i]["score"] for i in rated) / len(rated)
            conf = "High"
            for i in rated:
                conf = _worse(conf, indicators[i]["confidence"])
            trace.append(f"Equal-weight mean of {', '.join(f'{i} {indicators[i]['score']:g}' for i in rated)} = {score:.2f}; "
                         f"confidence = lowest indicator grade ({conf}) (D-04).")
            missing = [i for i in members if indicators[i]["score"] is None]
            if missing:
                cap = cfg_c["cap_if_any_indicator_insufficient"]
                if GRADES.index(conf) < GRADES.index(cap):
                    trace.append(f"{missing} Insufficient → confidence capped at {cap} (D-04).")
                conf = _cap(conf, cap)
        if excluded and any(i in spec["mean_of"] for i in excluded):
            trace.append(f"Excluded by context modifiers: {[i for i in excluded if i in spec['mean_of']]}.")
        constructs[c] = {"construct": c, "name": spec["name"], "score": score, "confidence": conf,
                         "band": band_label(score, cfg), "rated": rated, "members": members, "trace": trace}

    missing_evidence = [{"indicator": k, "prompts": v.get("missing_evidence")} for k, v in indicators.items()
                        if v["score"] is None and v["category"] is None]
    return {"case_id": case.get("case_id"), "display_name": case.get("display_name"),
            "synthetic": bool(case.get("synthetic")), "as_of_date": str(as_of) if as_of else None,
            "context": ctx, "context_notes": ctx_notes, "indicators": indicators, "constructs": constructs,
            "excluded_from_mean": excluded, "rule_substitutions": substitutions,
            "modifiers_applied": applied, "missing_evidence": missing_evidence,
            "accepted_evidence_count": len(accepted)}
