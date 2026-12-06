"""Diagnosis engine (MT §6.1 Table 7, §4.2 Table 5, §9). Deterministic: rules.yaml conditions, evaluated by engine/expr.py.

diagnose(scores, cfg) -> dict written to diagnosis.json

For each misfit rule M1–M5:
  * thresholds after context modifiers (regulation, uncertainty: additive shifts, D-07), per rule
  * Cannot assess when an input is Insufficient (rule_firing.min_input_confidence); inside mean() one rated input is enough
  * FINDING when every input is at least Medium, else HYPOTHESIS (D-17)
  * regulated-design band flag (REG_CONSTRAINT) with the unadjusted result shown
Then FIT / GAP outcomes, compound tensions and a threshold sensitivity check (±0.5, MT §9).
"""
from __future__ import annotations

import re

from engine.expr import evaluate, names_in

GRADES = ["High", "Medium", "Low", "Insufficient"]


def _variables(scores: dict) -> tuple[dict, dict]:
    """Expression variables and the confidence of each name."""
    v, conf = {}, {}
    for c, d in scores["constructs"].items():
        v[c], conf[c] = d["score"], d["confidence"]
    for i, d in scores["indicators"].items():
        if d["method"] == "categorical":
            v[i] = d["category"]
        elif i not in v:
            v[i] = d["score"]
        conf[i] = d["confidence"]
        for k, val in (d.get("fields") or {}).items():
            v[f"{i}_{k}"], conf[f"{i}_{k}"] = val, d["confidence"]
    return v, conf


def rule_thresholds(rule_id: str, cfg: dict, ctx: dict, shift: dict | None = None) -> tuple[dict, list[dict]]:
    base = {k: t["value"] for k, t in cfg["rules"]["thresholds"].items()}
    t = dict(base)
    shifts = []
    for mod, mspec in cfg["modifiers"]["modifiers"].items():
        for eff in (mspec.get("effects") or {}).get(ctx.get(mod)) or []:
            if eff["type"] == "threshold_shift" and rule_id in eff.get("applies_to_rules", []):
                t[eff["threshold"]] += eff["delta"]
                shifts.append({"modifier": mod, "value": ctx.get(mod), "threshold": eff["threshold"], "delta": eff["delta"],
                               "band_flag": eff.get("band_flag")})
    for k, d in (shift or {}).items():
        t[k] += d
    return t, shifts


def _mean_groups(cond: str) -> list[set[str]]:
    return [set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", g)) for g in re.findall(r"mean\(([^)]*)\)", cond)]


def _assess(rule_id: str, rule: dict, cond: str, v: dict, conf: dict, cfg: dict, ctx: dict, shift=None) -> dict:
    t, shifts = rule_thresholds(rule_id, cfg, ctx, shift)
    names = {n for n in names_in(cond) if n not in ("t", "mean", "abs", "min", "max", "and", "or", "not")}
    groups = _mean_groups(cond)
    in_group = set().union(*groups) if groups else set()
    min_conf = cfg["evidence_rules"]["rule_firing"]["min_input_confidence"]
    missing = [n for n in names - in_group if GRADES.index(conf.get(n, "Insufficient")) > GRADES.index(min_conf)]
    for g in groups:
        if all(GRADES.index(conf.get(n, "Insufficient")) > GRADES.index(min_conf) for n in g):
            missing.extend(sorted(g))
    used = [n for n in names if GRADES.index(conf.get(n, "Insufficient")) <= GRADES.index(min_conf)]
    input_conf = {n: conf.get(n, "Insufficient") for n in sorted(names)}
    if missing:
        return {"status": "cannot_assess", "fired": False, "missing_inputs": sorted(set(missing)), "thresholds": t,
                "threshold_shifts": shifts, "inputs": {n: v.get(n) for n in sorted(names)}, "input_confidence": input_conf}
    fired = evaluate(cond, v, t) is True
    worst = max((conf.get(n, "Insufficient") for n in used), key=GRADES.index, default="High")
    finding = cfg["evidence_rules"]["rule_firing"]["finding_requires"]
    label = ("FINDING" if worst in finding else cfg["evidence_rules"]["rule_firing"]["hypothesis_label"]) if fired else None
    return {"status": "fired" if fired else "not_fired", "fired": fired, "label": label, "confidence": worst,
            "thresholds": t, "threshold_shifts": shifts, "inputs": {n: v.get(n) for n in sorted(names)},
            "input_confidence": input_conf}


def diagnose(scores: dict, cfg: dict, shift: dict | None = None, sensitivity: bool = True) -> dict:
    rules_cfg = cfg["rules"]
    ctx = scores["context"]
    v, conf = _variables(scores)
    subs = {s["rule"]: s for s in scores.get("rule_substitutions", [])}
    results, fired = {}, []
    for rid, rule in rules_cfg["rules"].items():
        cond = rule["condition"]
        note = None
        if rid in subs:
            cond = cond.replace(subs[rid]["replace"], subs[rid]["with"])
            note = f"Transformation stage modifier: '{subs[rid]['replace']}' replaced by '{subs[rid]['with']}' (D-15)."
        res = _assess(rid, rule, cond, v, conf, cfg, ctx, shift)
        res.update({"rule_id": rid, "name": rule["name"], "condition": cond, "diagnosis": rule["diagnosis"],
                    "theory": rule["theory"], "substitution_note": note})
        # regulated-design band: fires without the regulation shift but not with it (MT Table 5 row 1, T4)
        for s in res["threshold_shifts"]:
            bf = s.get("band_flag")
            if bf and not res["fired"] and res["status"] != "cannot_assess":
                t0 = dict(res["thresholds"]); t0[s["threshold"]] -= s["delta"]
                if evaluate(cond, v, t0) is True:
                    res["band_flag"] = {"id": bf["id"], "label": bf["label"], "text": bf["text"],
                                        "unadjusted_result": "would fire without the regulation adjustment"}
        options = list(rule["options"])
        for eff in (cfg["modifiers"]["modifiers"]["size"]["effects"].get(ctx.get("size")) or []):
            if eff["type"] == "option_order" and eff["rule"] == rid:
                options = [o for o in eff["order"] if o in options] + [o for o in options if o not in eff["order"]]
                res["option_order_note"] = eff["note"]
        res["options"] = options
        if rid in subs and res.get("fired"):
            pass
        results[rid] = res
        if res["fired"]:
            fired.append({"rule_id": rid, "name": rule["name"], "label": res["label"], "confidence": res["confidence"],
                          "diagnosis": rule["diagnosis"], "theory": rule["theory"], "options": options,
                          "inputs": res["inputs"]})

    # ---------------------------------------------------------- outcomes
    outcome = None
    if not fired:
        cannot = [r for r, x in results.items() if x["status"] == "cannot_assess"]
        need = ["DA", "SO", "CA", "EC"]
        if any(v.get(c) is None for c in need):
            outcome = {"id": "CANNOT_ASSESS", "text": rules_cfg["outcomes"]["CANNOT_ASSESS"]["text"],
                       "missing": [c for c in need if v.get(c) is None]}
        else:
            t = {k: x["value"] for k, x in rules_cfg["thresholds"].items()}
            for k, d in (shift or {}).items():
                t[k] += d
            vv = dict(v, no_misfit_fired=True)
            for oid in ("FIT", "GAP"):
                o = rules_cfg["outcomes"][oid]
                if evaluate(o["condition"], vv, t) is True:
                    gap = v["DA"] - (v["SO"] + v["CA"] + v["EC"]) / 3
                    outcome = {"id": oid, "diagnosis": o["diagnosis"], "theory": o["theory"], "gap": round(gap, 2),
                               "added": bool(o.get("added"))}
        if outcome and cannot:
            outcome["caveat"] = f"Rules {cannot} could not be assessed; the outcome holds only for the rules that could."

    # --------------------------------------------------- compound tensions
    ids = {f["rule_id"] for f in fired}
    tensions = [dict(p, rules=p["pair"]) for p in rules_cfg["compound_tensions"]["pairs"] if set(p["pair"]) <= ids]
    if len(ids) >= 2 and not tensions:
        tensions = [{"rules": sorted(ids), "text": rules_cfg["compound_tensions"]["generic_text"], "source": "generic"}]

    out = {"case_id": scores.get("case_id"), "synthetic": scores.get("synthetic"), "context": ctx,
           "rules": results, "fired": fired, "outcome": outcome, "compound_tensions": tensions,
           "cannot_assess": [r for r, x in results.items() if x["status"] == "cannot_assess"],
           "hypotheses": [f["rule_id"] for f in fired if f["label"] != "FINDING"]}
    if sensitivity:
        out["sensitivity"] = sensitivity_check(scores, cfg, ids)
    return out


def sensitivity_check(scores: dict, cfg: dict, base_fired: set[str]) -> dict:
    """Shift each shiftable threshold by ±0.5 one at a time (MT §9); a rule is robust if its result never changes."""
    sens = cfg["rules"]["sensitivity"]
    changes = []
    for th in sens["shiftable"]:
        for d in sens["shift_values"]:
            if d == 0:
                continue
            got = {f["rule_id"] for f in diagnose(scores, cfg, {th: d}, sensitivity=False)["fired"]}
            if got != base_fired:
                changes.append({"threshold": th, "shift": d, "fired": sorted(got),
                                "gained": sorted(got - base_fired), "lost": sorted(base_fired - got)})
    flipping = sorted({r for c in changes for r in c["gained"] + c["lost"]})
    return {"tested": [{"threshold": th, "shifts": [d for d in sens["shift_values"] if d]} for th in sens["shiftable"]],
            "changes": changes, "fragile_rules": flipping,
            "robust_fired_rules": sorted(base_fired - set(flipping))}
