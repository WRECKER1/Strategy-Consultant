"""Traceable report (MT §6.2, §8; Phase 3).

build_report(run) writes, in the run folder:
  report.json   everything below as data (for the app and the cross-case dashboard)
  report.md     plain text report
  report.html   self-contained page with "Show Evidence" panels (open in any browser, print to PDF)

Code builds every table. The report agent writes only the executive summary and the client-meeting questions;
statements without a valid evidence or rule citation are dropped by code (agents.draft_summary), and a final
trace check confirms that every evidence ID printed anywhere exists in the accepted register (non-negotiable 3).
"""
from __future__ import annotations

import html
import json
import re
from datetime import datetime

from agents import agents
from engine import checkpoints as cp
from engine.common import read_json, write_json

EXCERPT_KEYS = ("evidence_id", "indicator", "evidence_class", "excerpt", "source_id")


def _fmt(x, d=1):
    return "Insufficient" if x is None else (f"{x:.{d}f}" if isinstance(x, (int, float)) else str(x))


def _rule_line(r: dict) -> str:
    if r["status"] == "cannot_assess":
        return f"Cannot assess – evidence gap (missing: {', '.join(r['missing_inputs'])})"
    if r["fired"]:
        return f"FIRED – {r['label']} (confidence {r['confidence']})"
    return "Not fired" + (f" – {r['band_flag']['label']}" if r.get("band_flag") else "")


def collect(run) -> dict:
    d = run.dir
    scores, dx = read_json(d / "scores.json"), read_json(d / "diagnosis.json")
    rec = read_json(d / "recommendations.json") if (d / "recommendations.json").exists() else {"options": []}
    cp3 = read_json(d / "cp3_decisions.json") if (d / "cp3_decisions.json").exists() else {"items": []}
    accepted = [dict(r, evidence_class=cp.final_class(r), level=cp.final_level(r)) for r in run.rows
                if r.get("analyst_decision") in ("accepted", "edited")]
    chosen = []
    for it in cp3.get("items", []):
        ch = it["chosen"] if isinstance(it["chosen"], list) else [it["chosen"]]
        for o in ch:
            if o == "none":
                continue
            opt = next((x for x in rec["options"] if x["rule_id"] == it["rule_id"] and x["option_id"] == o), None)
            chosen.append({"rule_id": it["rule_id"], "option_id": o, "rationale": it.get("rationale"),
                           "analyst": cp3.get("analyst"), **(opt or {"title": o})})
    return {"scores": scores, "diagnosis": dx, "recommendations": rec, "cp3": cp3, "accepted": accepted, "chosen": chosen}


def summary_payload(run, c: dict) -> dict:
    s, dx = c["scores"], c["diagnosis"]
    used = {i for ind in s["indicators"].values() for i in ind["evidence_ids"]}
    return {
        "organization": s.get("display_name"), "synthetic": s.get("synthetic"), "as_of_date": s.get("as_of_date"),
        "context": s["context"],
        "constructs": {k: {"name": v["name"], "score": v["score"], "band": v["band"], "confidence": v["confidence"]}
                       for k, v in s["constructs"].items()},
        "fired_rules": [{k: f[k] for k in ("rule_id", "name", "label", "confidence", "diagnosis")} for f in dx["fired"]],
        "cannot_assess": dx["cannot_assess"], "outcome": dx["outcome"], "compound_tensions": dx["compound_tensions"],
        "analyst_chosen_options": [{k: o.get(k) for k in ("rule_id", "option_id", "title", "rationale")} for o in c["chosen"]],
        "unconfirmed_assumptions": [o.get("assumption_public_data_cannot_confirm") for o in c["recommendations"]["options"]],
        "additional_evidence_needed": s["missing_evidence"],
        "evidence": [{k: r[k] for k in EXCERPT_KEYS} for r in c["accepted"] if r["evidence_id"] in used],
    }


def trace_check(rep: dict, accepted_ids: set[str]) -> dict:
    audit = ("evidence_appendix", "dropped_statements", "trace_check")       # audit records of what was removed
    shown = {k: v for k, v in rep.items() if k not in audit}
    for key in ("options", "chosen_options"):
        shown[key] = [{f: x for f, x in o.items() if f != "citation_defects"} for o in shown.get(key, [])]
    text = json.dumps(shown, default=str)
    cited = set(re.findall(r"\bE\d{3,}\b", text))
    bad = sorted(cited - accepted_ids)
    return {"cited_evidence_ids": len(cited), "unknown_or_unaccepted": bad, "pass": not bad}


def build_report(run) -> dict:
    c = collect(run)
    s, dx = c["scores"], c["diagnosis"]
    accepted_ids = {r["evidence_id"] for r in c["accepted"]}
    summary = agents.draft_summary(run.gw, summary_payload(run, c), accepted_ids, set(dx["rules"]))
    bias = run.cfg["evidence_rules"]["rules"]["R4_employee_review_discipline"]["bias_disclosure"]
    for st in summary["executive_summary"]:
        if st["type"] == "employee_voice":
            st["text"] += f" [Caveat: {bias}]"
    register = run.register
    rep = {
        "title": f"Organization-Fit Diagnostic: {s.get('display_name')}",
        "synthetic": s.get("synthetic"), "case_id": s.get("case_id"), "run_id": run.state["run_id"],
        "as_of_date": s.get("as_of_date"), "generated": datetime.now().isoformat(timespec="seconds"),
        "config_fingerprint": run.state.get("config_fingerprint"), "analyst": run.state.get("analyst"),
        "context": s["context"], "context_notes": s.get("context_notes", []),
        "executive_summary": summary["executive_summary"], "dropped_statements": summary["dropped_statements"],
        "client_meeting_questions": summary["client_meeting_questions"],
        "constructs": s["constructs"], "indicators": s["indicators"],
        "rules": dx["rules"], "fired": dx["fired"], "outcome": dx["outcome"],
        "compound_tensions": dx["compound_tensions"], "sensitivity": dx.get("sensitivity"),
        "options": c["recommendations"]["options"], "analyst_suggested": c["recommendations"].get("analyst_suggested", []),
        "chosen_options": c["chosen"], "missing_evidence": s["missing_evidence"],
        "modifiers_applied": s["modifiers_applied"], "excluded_from_mean": s.get("excluded_from_mean", {}),
        "limitations": [bias, "A misfit is a risk indicator, not proof that the transformation will fail (MT §8.1).",
                        "Public documents only; internal practice may differ from what is disclosed (MT §8.1)."],
        "sources": [{"source_id": k, **{f: v.get(f) for f in ("title", "publisher", "date", "source_type", "access_type")}}
                    for k, v in sorted(register.items())],
        "evidence_appendix": [{k: r.get(k) for k in ("evidence_id", "source_id", "indicator", "location", "excerpt",
                                                       "evidence_class", "level", "proposed_category", "similarity",
                                                       "verification_status", "flags", "decided_by", "analyst_note")}
                              for r in c["accepted"]],
    }
    rep["trace_check"] = trace_check(rep, accepted_ids)
    write_json(run.dir / "report.json", rep)
    (run.dir / "report.md").write_text(to_markdown(rep), encoding="utf-8")
    (run.dir / "report.html").write_text(to_html(rep), encoding="utf-8")
    run.log.event("report", "orchestrator", "report_built", detail={"trace_check": rep["trace_check"],
                  "dropped_statements": len(summary["dropped_statements"])})
    return rep


# ---------------------------------------------------------------- markdown
def to_markdown(r: dict) -> str:
    L = [f"# {r['title']}", ""]
    if r["synthetic"]:
        L += ["> **SYNTHETIC TEST CASE. Fictional firm and constructed evidence. Not a statement about any real company.**", ""]
    L += [f"Run `{r['run_id']}` · as of {r['as_of_date']} · analyst {r['analyst']} · config `{(r['config_fingerprint'] or '')[:12]}`", ""]
    L += ["## Executive summary", ""] + [f"- {st['text']} ({', '.join(st['evidence_ids'] + st['rule_ids'])})"
                                          for st in r["executive_summary"]] + [""]
    L += ["## Construct profile", "", "| Construct | Score | Band | Confidence |", "|---|---|---|---|"]
    L += [f"| {k} {v['name']} | {_fmt(v['score'])} | {v['band'] or '–'} | {v['confidence']} |" for k, v in r["constructs"].items()]
    L += ["", "## Misfit matrix", "", "| Rule | Result | Inputs | Thresholds used |", "|---|---|---|---|"]
    for k, x in r["rules"].items():
        ins = ", ".join(f"{n} {_fmt(v) if not isinstance(v, str) else v}" for n, v in x["inputs"].items())
        th = ", ".join(f"{s['threshold']} {s['delta']:+g} ({s['modifier']})" for s in x["threshold_shifts"]) or "base"
        L.append(f"| {k} {x['name']} | {_rule_line(x)} | {ins} | {th} |")
    if r["outcome"]:
        L += ["", f"**Outcome:** {r['outcome']['id']} – {r['outcome'].get('diagnosis') or r['outcome'].get('text')}"]
    for t in r["compound_tensions"]:
        L += ["", f"**Compound tension {' + '.join(t['rules'])}** ({t['source']}): {t['text']} {t.get('sequencing', '')}"]
    L += ["", "## Options (analyst chooses; the tool never picks)", ""]
    for o in r["options"]:
        mark = " **← chosen by analyst**" if any(c["rule_id"] == o["rule_id"] and c["option_id"] == o["option_id"] for c in r["chosen_options"]) else ""
        L += [f"### {o['rule_id']} → {o['option_id']}: {o['title']}{mark}", f"- Benefit: {o['benefit']}", f"- Risk: {o['risk']}",
              f"- Why it matters here: {o.get('why_it_matters_here')} ({', '.join(o.get('evidence_ids', []))})",
              f"- What would make it fail here: {o.get('what_would_make_it_fail_here')}",
              f"- Assumption public data cannot confirm: {o.get('assumption_public_data_cannot_confirm')}", ""]
    for c in r["chosen_options"]:
        L.append(f"- Analyst rationale for {c['rule_id']} → {c['option_id']}: {c['rationale']}")
    L += ["", "## Key questions for the first client meeting", ""] + [f"- {q}" for q in r["client_meeting_questions"]]
    L += ["", "## Additional evidence needed", ""] + [f"- {m['indicator']}: {'; '.join(m['prompts'] or ['(see codebook)'])}" for m in r["missing_evidence"]]
    sens = r.get("sensitivity") or {}
    L += ["", "## Sensitivity (thresholds ±0.5)", "",
          f"Fragile rules: {', '.join(sens.get('fragile_rules') or []) or 'none'}. Robust fired rules: {', '.join(sens.get('robust_fired_rules') or []) or 'none'}."]
    L += ["", "## Limitations", ""] + [f"- {x}" for x in r["limitations"]]
    L += ["", "## Evidence appendix (Show Evidence)", "", "| ID | Source | Loc. | Ind. | Class | Level | Excerpt |", "|---|---|---|---|---|---|---|"]
    L += [f"| {e['evidence_id']} | {e['source_id']} | {e['location']} | {e['indicator']} | {e['evidence_class']} | "
          f"{e['level'] if e['level'] is not None else (e['proposed_category'] or '–')} | {e['excerpt'].replace('|', '/')} |" for e in r["evidence_appendix"]]
    L += ["", "## Sources", ""] + [f"- {s['source_id']}: {s['title']}, {s['publisher']}, {s['date']} ({s['access_type']})" for s in r["sources"]]
    tc = r["trace_check"]
    L += ["", f"Trace check: {'PASS' if tc['pass'] else 'FAIL'}: {tc['cited_evidence_ids']} evidence IDs cited, unknown: {tc['unknown_or_unaccepted'] or 'none'}."]
    return "\n".join(L) + "\n"


# -------------------------------------------------------------------- html
CSS = """
:root{--bg:#fbfaf7;--fg:#1d1d1b;--mut:#6b6a66;--line:#e3e0d8;--card:#fff;--acc:#1f5f8b;--red:#a4372a;--amb:#9a6b00;--grn:#2f6b3a}
@media (prefers-color-scheme:dark){:root{--bg:#161615;--fg:#ecebe6;--mut:#a3a19a;--line:#33322f;--card:#1f1f1d;--acc:#7db4dc;--red:#e08070;--amb:#e0b050;--grn:#7cc08a}}
body{background:var(--bg);color:var(--fg);font:15px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif;margin:0;padding:24px 16px}
main{max-width:980px;margin:auto}h1{font-size:26px;margin:0 0 4px}h2{font-size:19px;margin:32px 0 10px;border-bottom:1px solid var(--line);padding-bottom:4px}
.meta{color:var(--mut);font-size:13px}.banner{background:var(--amb);color:#fff;padding:8px 12px;border-radius:6px;font-weight:600;margin:12px 0}
table{border-collapse:collapse;width:100%;font-size:14px;margin:6px 0}th,td{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left;vertical-align:top}
th{color:var(--mut);font-weight:600}.fired{color:var(--red);font-weight:600}.gap{color:var(--amb)}.ok{color:var(--grn)}
.card{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:12px 14px;margin:10px 0}
details{margin:4px 0}summary{cursor:pointer;color:var(--acc)}code,.id{font-family:ui-monospace,Consolas,monospace;font-size:13px}
blockquote{margin:6px 0;padding:4px 10px;border-left:3px solid var(--line);color:var(--fg)}.tag{display:inline-block;border:1px solid var(--line);border-radius:4px;padding:0 5px;font-size:12px;margin-right:4px}
@media print{details{display:block}details>*{display:block}summary{display:none}}
"""


def to_html(r: dict) -> str:
    e = html.escape
    ev = {x["evidence_id"]: x for x in r["evidence_appendix"]}
    src = {s["source_id"]: s for s in r["sources"]}

    def show(ids, label="Show evidence"):
        if not ids:
            return ""
        items = []
        for i in ids:
            x = ev.get(i)
            if not x:
                continue
            s = src.get(x["source_id"], {})
            items.append(f"<blockquote><span class='id'>{e(i)}</span> <span class='tag'>{e(x['evidence_class'] or '')}</span>"
                         f"“{e(x['excerpt'])}”<br><span class='meta'>{e(x['source_id'])} · {e(s.get('title') or '')} · "
                         f"{e(s.get('publisher') or '')} · {e(str(s.get('date') or ''))} · {e(x['location'] or '')} · "
                         f"match {x['similarity'] if x['similarity'] is not None else '–'} · accepted by {e(str(x['decided_by']))}</span></blockquote>")
        return f"<details><summary>{e(label)} ({len(items)})</summary>{''.join(items)}</details>" if items else ""

    H = [f"<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
         f"<title>OrgFit Report</title><style>{CSS}</style></head><body><main>",
         f"<h1>{e(r['title'])}</h1><div class='meta'>Run <code>{e(r['run_id'])}</code> · as of {e(str(r['as_of_date']))} · analyst "
         f"{e(str(r['analyst']))} · config <code>{e((r['config_fingerprint'] or '')[:12])}</code> · generated {e(r['generated'])}</div>"]
    if r["synthetic"]:
        H.append("<div class='banner'>SYNTHETIC TEST CASE. Fictional firm and constructed evidence. Not a statement about any real company.</div>")
    H.append("<h2>Executive summary</h2><div class='card'><ul>")
    for st in r["executive_summary"]:
        H.append(f"<li>{e(st['text'])} <span class='meta'>[{e(', '.join(st['evidence_ids'] + st['rule_ids']))}]</span>{show(st['evidence_ids'])}</li>")
    H.append("</ul></div>")
    H.append("<h2>Construct profile</h2><table><tr><th>Construct</th><th>Score</th><th>Band</th><th>Confidence</th><th></th></tr>")
    for k, v in r["constructs"].items():
        inds = [i for i in r["indicators"].values() if i["construct"] == k]
        rows = "".join(f"<tr><td>{e(i['indicator'])} {e(i['name'])}</td><td>{e(_fmt(i['score']) if i['method'] != 'categorical' else str(i['category'] or 'Insufficient'))}</td>"
                       f"<td>{e(i['confidence'])}</td><td class='meta'>{e(' '.join(i['trace']))}{show(i['evidence_ids'])}</td></tr>" for i in inds)
        H.append(f"<tr><td><b>{k}</b> {e(v['name'])}</td><td>{e(_fmt(v['score']))}</td><td>{e(v['band'] or '–')}</td><td>{e(v['confidence'])}</td>"
                 f"<td><details><summary>Indicators and reasoning</summary><p class='meta'>{e(' '.join(v['trace']))}</p>"
                 f"<table><tr><th>Indicator</th><th>Score</th><th>Conf.</th><th>How it was scored</th></tr>{rows}</table></details></td></tr>")
    H.append("</table>")
    H.append("<h2>Misfit matrix</h2><table><tr><th>Rule</th><th>Result</th><th>Condition and inputs</th></tr>")
    for k, x in r["rules"].items():
        cls = "fired" if x["fired"] else ("gap" if x["status"] == "cannot_assess" else "ok")
        ids = sorted({i for n in x["inputs"] for ind in r["indicators"].values()
                      if ind["indicator"] == n.split("_")[0] or ind["construct"] == n for i in ind["evidence_ids"]})
        shifts = "; ".join(f"{s['threshold']} {s['delta']:+g} for {s['modifier']} = {s['value']}" for s in x["threshold_shifts"])
        band = f"<div class='gap'>{e(x['band_flag']['label'])}: {e(x['band_flag']['text'])}</div>" if x.get("band_flag") else ""
        H.append(f"<tr><td><b>{k}</b> {e(x['name'])}<div class='meta'>{e(x['theory'])}</div></td><td class='{cls}'>{e(_rule_line(x))}{band}</td>"
                 f"<td><code>{e(x['condition'])}</code><div class='meta'>inputs: {e(', '.join(f'{n} = {_fmt(v) if not isinstance(v, str) else v} ({x['input_confidence'].get(n)})' for n, v in x['inputs'].items()))}"
                 f"{'<br>threshold shifts: ' + e(shifts) if shifts else ''}{'<br>' + e(x['substitution_note']) if x.get('substitution_note') else ''}</div>"
                 f"{'<p>' + e(x['diagnosis']) + '</p>' if x['fired'] else ''}{show(ids, 'Show evidence behind the inputs')}</td></tr>")
    H.append("</table>")
    if r["outcome"]:
        o = r["outcome"]
        H.append(f"<div class='card'><b>Outcome: {e(o['id'])}</b> {e(o.get('diagnosis') or o.get('text') or '')} {e(o.get('caveat') or '')}</div>")
    for t in r["compound_tensions"]:
        H.append(f"<div class='card'><b>Compound tension {e(' + '.join(t['rules']))}</b> <span class='tag'>{e(t['source'])}</span> {e(t['text'])} "
                 f"<i>{e(t.get('sequencing', ''))}</i></div>")
    H.append("<h2>Options</h2><p class='meta'>Retrieved from the options library (MT Table 8). The analyst chooses at CP3; the tool never picks one.</p>")
    for o in r["options"]:
        ch = next((c for c in r["chosen_options"] if c["rule_id"] == o["rule_id"] and c["option_id"] == o["option_id"]), None)
        chosen_tag = " <span class='tag ok'>chosen by analyst</span>" if ch else ""
        H.append(f"<div class='card'><b>{e(o['rule_id'])} → {e(o['option_id'])}: {e(o['title'])}</b>"
                 f"{chosen_tag}<br>Benefit: {e(o['benefit'])}<br>Risk: {e(o['risk'])}"
                 f"<br>Why it matters here: {e(str(o.get('why_it_matters_here')))}<br>What would make it fail here: {e(str(o.get('what_would_make_it_fail_here')))}"
                 f"<br>Assumption public data cannot confirm: {e(str(o.get('assumption_public_data_cannot_confirm')))}"
                 f"{'<br><i>Analyst rationale: ' + e(str(ch['rationale'])) + '</i>' if ch else ''}{show(o.get('evidence_ids', []))}</div>")
    for s_ in r["analyst_suggested"]:
        H.append(f"<div class='card'><span class='tag'>analyst-suggested, not in library</span> {e(json.dumps(s_, ensure_ascii=False))}</div>")
    H.append("<h2>Key questions for the first client meeting</h2><ul>" + "".join(f"<li>{e(q)}</li>" for q in r["client_meeting_questions"]) + "</ul>")
    H.append("<h2>Additional evidence needed</h2><ul>" + "".join(f"<li><b>{e(m['indicator'])}</b>: {e('; '.join(m['prompts'] or []))}</li>" for m in r["missing_evidence"]) + "</ul>")
    sens = r.get("sensitivity") or {}
    H.append(f"<h2>Sensitivity</h2><p>Each threshold shifted by ±0.5 one at a time (MT §9). Fragile rules: <b>{e(', '.join(sens.get('fragile_rules') or []) or 'none')}</b>. "
             f"Robust fired rules: <b>{e(', '.join(sens.get('robust_fired_rules') or []) or 'none')}</b>.</p>")
    if sens.get("changes"):
        H.append("<table><tr><th>Threshold</th><th>Shift</th><th>Gained</th><th>Lost</th></tr>" + "".join(
            f"<tr><td>{e(c['threshold'])}</td><td>{c['shift']:+g}</td><td>{e(', '.join(c['gained']))}</td><td>{e(', '.join(c['lost']))}</td></tr>" for c in sens["changes"]) + "</table>")
    H.append("<h2>Context and modifiers</h2><table>" + "".join(f"<tr><td>{e(k)}</td><td>{e(str(v))}</td></tr>" for k, v in r["context"].items()) + "</table>")
    if r["modifiers_applied"] or r["context_notes"]:
        H.append("<ul>" + "".join(f"<li>{e(json.dumps(m, ensure_ascii=False))}</li>" for m in r["modifiers_applied"]) +
                 "".join(f"<li>{e(n)}</li>" for n in r["context_notes"]) + "</ul>")
    H.append("<h2>Limitations</h2><ul>" + "".join(f"<li>{e(x)}</li>" for x in r["limitations"]) + "</ul>")
    H.append("<h2>Sources</h2><table><tr><th>ID</th><th>Title</th><th>Publisher</th><th>Date</th><th>Access</th></tr>" + "".join(
        f"<tr><td>{e(s['source_id'])}</td><td>{e(str(s['title']))}</td><td>{e(str(s['publisher']))}</td><td>{e(str(s['date']))}</td><td>{e(str(s['access_type']))}</td></tr>"
        for s in r["sources"]) + "</table>")
    H.append("<h2>Evidence appendix</h2><table><tr><th>ID</th><th>Src</th><th>Loc.</th><th>Ind.</th><th>Class</th><th>Level</th><th>Excerpt</th></tr>" + "".join(
        f"<tr><td class='id'>{e(x['evidence_id'])}</td><td>{e(x['source_id'])}</td><td>{e(str(x['location']))}</td><td>{e(x['indicator'])}</td>"
        f"<td>{e(str(x['evidence_class']))}</td><td>{e(str(x['level'] if x['level'] is not None else (x['proposed_category'] or '–')))}</td><td>{e(x['excerpt'])}</td></tr>"
        for x in r["evidence_appendix"]) + "</table>")
    tc = r["trace_check"]
    H.append(f"<p class='meta'>Trace check: <b>{'PASS' if tc['pass'] else 'FAIL'}</b>, {tc['cited_evidence_ids']} evidence IDs cited; "
             f"unknown or unaccepted: {e(', '.join(tc['unknown_or_unaccepted']) or 'none')}.</p></main></body></html>")
    return "".join(H)
