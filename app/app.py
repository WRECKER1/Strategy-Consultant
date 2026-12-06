"""OrgFit Tool: analyst app (Phase 3). Run with:  streamlit run app/app.py

Screens: Run (start or open a run) · AI tasks (copy-paste with claude.ai) · CP1 evidence · CP2 judgement calls ·
CP3 options · Report · Dashboard (all finished runs).
The app only edits the checkpoint files the analyst owns. Scores, rules and options stay in code and config.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import jsonschema  # noqa: E402
import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402
import yaml  # noqa: E402

from engine import checkpoints as cp  # noqa: E402
from engine import orchestrator  # noqa: E402
from engine.common import CASES_DIR, read_json, write_json  # noqa: E402
from engine.intake import load_case  # noqa: E402

st.set_page_config(page_title="OrgFit Tool", page_icon="🧭", layout="wide")

STATUS_TEXT = {
    "awaiting_paste": "AI tasks are waiting. Open **AI tasks**.",
    "awaiting_CP1": "Checkpoint 1: approve the evidence. Open **CP1 Evidence**.",
    "awaiting_CP2": "Checkpoint 2: judgement calls. Open **CP2 Judgement**.",
    "awaiting_CP3": "Checkpoint 3: choose options. Open **CP3 Options**.",
    "done": "Run complete. Open **Report**.",
    "intake_failed": "Intake found problems in the case files (see the run log below).",
    "error": "The run stopped with an error (see the message below).",
}


# ------------------------------------------------------------------ helpers
def runs_dir() -> Path:
    return orchestrator.RUNS_DIR


def all_runs() -> list[Path]:
    if not runs_dir().exists():
        return []
    return sorted((p.parent for p in runs_dir().glob("*/*/state.json")), key=lambda p: p.name, reverse=True)


def label(p: Path) -> str:
    s = read_json(p / "state.json")
    return f"{s['case_id']} / {s['run_id']}  ·  {s['status']}"


def drive(run_dir: Path) -> None:
    run = orchestrator.Run(run_dir)
    if st.session_state.get("analyst"):
        run.state["analyst"] = st.session_state["analyst"]
    msg = run.drive()
    st.session_state["last_message"] = msg
    go_to(run_dir)


def pending_tasks(run_dir: Path) -> list[dict]:
    out = []
    for t in sorted((run_dir / "paste").glob("*.task.json")):
        cid = t.name.removesuffix(".task.json")
        if not (run_dir / "paste" / f"{cid}.reply.json").exists():
            out.append({"call_id": cid, **read_json(t)})
    return out


def need_analyst() -> bool:
    if not st.session_state.get("analyst"):
        st.warning("Enter your name in the sidebar first. Every checkpoint decision is logged with the analyst's name.")
        return True
    return False


NEXT_SCREEN = {"awaiting_paste": "AI tasks", "awaiting_CP1": "CP1 Evidence", "awaiting_CP2": "CP2 Judgement",
               "awaiting_CP3": "CP3 Options", "done": "Report"}


def go_to(run_dir: Path) -> None:
    """Select a run and open the screen its status needs (applied before the widgets are drawn)."""
    st.session_state["_select_run"] = str(run_dir)
    status = read_json(run_dir / "state.json")["status"]
    st.session_state["_select_page"] = NEXT_SCREEN.get(status, "Run")


if "_select_run" in st.session_state:
    st.session_state["run_choice"] = st.session_state.pop("_select_run")
if "_select_page" in st.session_state:
    st.session_state["page"] = st.session_state.pop("_select_page")

# ------------------------------------------------------------------ sidebar
with st.sidebar:
    st.title("OrgFit Tool")
    st.caption("Digital Transformation Organization-Fit diagnostic")
    st.text_input("Analyst name", key="analyst", placeholder="e.g. M7 Priya")
    runs = all_runs()
    choice = st.selectbox("Open run", ["(none)"] + [str(p) for p in runs], key="run_choice",
                          format_func=lambda x: x if x == "(none)" else label(Path(x)))
    run_dir = None if choice == "(none)" else Path(choice)
    page = st.radio("Screen", ["Run", "AI tasks", "CP1 Evidence", "CP2 Judgement", "CP3 Options", "Report", "Dashboard"],
                    key="page")

state = read_json(run_dir / "state.json") if run_dir else None
if state:
    st.info(f"**{state['case_id']} / {state['run_id']}**: stage {state['stage']}, status **{state['status']}**. "
            + STATUS_TEXT.get(state["status"], ""))
if st.session_state.get("last_message"):
    with st.expander("Last message from the tool", expanded=False):
        st.code(st.session_state["last_message"], language=None)


# --------------------------------------------------------------------- Run
if page == "Run":
    st.header("Start a run")
    cases = sorted(d.name for d in CASES_DIR.iterdir() if (d / "case.yaml").exists())
    c1, c2 = st.columns(2)
    case_id = c1.selectbox("Case", cases)
    mode = c2.selectbox("How the AI steps run", ["paste", "replay", "desktop"],
                        help="paste: you copy each prompt into claude.ai and paste the reply here. "
                             "replay: re-use saved answers, no AI (demo backup). desktop: the Claude desktop app connector.")
    case, reg = load_case(CASES_DIR / case_id)
    if case.get("synthetic"):
        st.warning("SYNTHETIC test case: fictional firm and constructed evidence.")
    st.dataframe(pd.DataFrame([{"source": k, **{f: v.get(f) for f in ("title", "publisher", "date", "source_type")}}
                               for k, v in sorted(reg.items())]), hide_index=True, use_container_width=True)
    excl = st.multiselect("Leave out sources (stress test)", sorted(reg))
    base = st.selectbox("Build on an earlier run (keeps its evidence decisions; optional)",
                        ["(no)"] + [str(p) for p in runs if read_json(p / "state.json")["case_id"] == case_id],
                        format_func=lambda x: x if x == "(no)" else label(Path(x)))
    if st.button("Start run", type="primary"):
        run = orchestrator.new_run(CASES_DIR / case_id, mode, excl, None if base == "(no)" else base)
        st.session_state["last_message"] = run.drive()
        go_to(run.dir)
        st.rerun()
    if run_dir:
        st.divider()
        st.subheader("Selected run")
        if st.button("Resume selected run"):
            drive(run_dir)
            st.rerun()
        log = (run_dir / "run_log.jsonl").read_text(encoding="utf-8").splitlines()[-25:]
        st.dataframe(pd.DataFrame([{k: e.get(k) for k in ("timestamp", "stage", "actor", "action", "detail")}
                                   for e in map(json.loads, log)]), hide_index=True, use_container_width=True)


# ---------------------------------------------------------------- AI tasks
elif page == "AI tasks":
    st.header("AI tasks (copy and paste with claude.ai)")
    if not run_dir:
        st.write("Open a run in the sidebar, or start one on the **Run** screen.")
        st.stop()
    tasks = pending_tasks(run_dir)
    if not tasks:
        st.success("No AI tasks are waiting for this run.")
        st.stop()
    st.markdown("For each task: **1.** copy the prompt (copy icon, top right of the box) **2.** paste it into a **new chat** "
                "on claude.ai **3.** copy Claude's whole reply **4.** paste it below and press *Save reply*. "
                "When the last task is saved, the run continues by itself.")
    for t in tasks:
        prompt_file = run_dir / "paste" / f"{t['call_id']}.prompt.md"
        prompt = prompt_file.read_text(encoding="utf-8").split("---\n", 1)[-1]
        with st.expander(f"{t['call_id']} · {t['agent']} · {len(t['user'].split()):,} words of input", expanded=True):
            st.download_button("Download prompt as a file (attach it in claude.ai)", prompt, file_name=prompt_file.name,
                               key=f"dl_{t['call_id']}")
            st.code(prompt, language="markdown", height=200)
            reply = st.text_area("Paste Claude's reply here", key=f"reply_{t['call_id']}", height=160)
            if st.button("Save reply", key=f"save_{t['call_id']}"):
                import re
                m = re.search(r"\{.*\}", reply, re.S)
                try:
                    data = json.loads(m.group(0)) if m else None
                    if data is None:
                        raise ValueError("No JSON object found in the reply.")
                    jsonschema.validate(data, t["schema"])
                except (ValueError, jsonschema.ValidationError) as exc:
                    st.error(f"Not saved: {getattr(exc, 'message', exc)}. If the reply was cut off, ask Claude in the same chat "
                             "'Continue the JSON exactly where you stopped' and paste both parts together.")
                else:
                    write_json(run_dir / "paste" / f"{t['call_id']}.reply.json", data)
                    st.success("Saved.")
                    if not pending_tasks(run_dir):
                        drive(run_dir)
                    st.rerun()


# ---------------------------------------------------------------------- CP1
elif page == "CP1 Evidence":
    st.header("Checkpoint 1: approve the evidence")
    if not run_dir or state["stage"] != "CP1":
        st.write("This run is not at Checkpoint 1.")
        st.stop()
    run = orchestrator.Run(run_dir)
    rows = run.rows
    auto = [r for r in rows if r["analyst_decision"] == "auto_rejected"]
    live = [r for r in rows if r["analyst_decision"] != "auto_rejected"]
    st.caption("accepted = supports that indicator at that level · rejected = wrong or irrelevant · edited = right evidence, "
               "change the level, category or class. Rows the quote checker rejected cannot be accepted.")
    df = pd.DataFrame([{
        "evidence_id": r["evidence_id"], "source": r["source_id"], "loc": r.get("location"), "indicator": r["indicator"],
        "excerpt": r["excerpt"], "class": r.get("evidence_class"), "level": r.get("proposed_level"),
        "category": r.get("proposed_category") or ";".join(f"{k}={v}" for k, v in (r.get("structured_fields") or {}).items() if v is not None),
        "flags": ";".join(r.get("flags") or []), "decision": r["analyst_decision"],
        "new_level": r.get("analyst_level"), "new_class": r.get("analyst_class"), "note": r.get("analyst_note") or ""}
        for r in live])
    if st.button("Accept every verified row without flags"):
        cp.bulk_accept_verified(rows)
        run.save_rows(rows)
        st.rerun()
    edited = st.data_editor(df, hide_index=True, use_container_width=True, height=520,
                            disabled=["evidence_id", "source", "loc", "indicator", "excerpt", "class", "level", "category", "flags"],
                            column_config={
                                "decision": st.column_config.SelectboxColumn(options=["pending", "accepted", "rejected", "edited"], required=True),
                                "new_level": st.column_config.NumberColumn(min_value=1, max_value=5, step=1),
                                "new_class": st.column_config.SelectboxColumn(options=["F", "C", "T", "E"]),
                                "excerpt": st.column_config.TextColumn(width="large")})
    left = int((edited["decision"] == "pending").sum())
    st.write(f"{len(edited) - left} decided, **{left} pending**, {len(auto)} rejected by the quote checker.")
    if auto:
        with st.expander("Rows rejected by the quote checker"):
            st.dataframe(pd.DataFrame([{k: r.get(k) for k in ("evidence_id", "source_id", "indicator", "excerpt", "reject_reason")}
                                       for r in auto]), hide_index=True, use_container_width=True)
    if st.button("Save decisions and continue", type="primary") and not need_analyst():
        by_id = {r["evidence_id"]: r for r in rows}
        for rec in edited.to_dict("records"):
            r = by_id[rec["evidence_id"]]
            r["analyst_decision"] = rec["decision"]
            r["analyst_note"] = rec["note"] or ""
            r["analyst_level"] = None if pd.isna(rec["new_level"]) else int(rec["new_level"])
            r["analyst_class"] = rec["new_class"] if isinstance(rec["new_class"], str) and rec["new_class"] else None
        cp.write_cp1(run_dir / "cp1_review.csv", rows)
        drive(run_dir)
        st.rerun()


# ---------------------------------------------------------------------- CP2
elif page == "CP2 Judgement":
    st.header("Checkpoint 2: judgement calls")
    if not run_dir or state["stage"] != "CP2":
        st.write("This run is not at Checkpoint 2.")
        st.stop()
    path = run_dir / "cp2_review.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not data["items"]:
        st.write("No judgement calls for this run.")
    for it in data["items"]:
        st.markdown(f"**{it['id']}**: {it['question']}")
        if it["type"] == "contradiction":
            st.dataframe(pd.DataFrame(it["evidence"]), hide_index=True, use_container_width=True)
            opts = ["default"] + [e["evidence_id"] for e in it["evidence"]]
        else:
            opts = it.get("allowed") or []
        default = it.get("answer") or it.get("default")
        it["answer"] = st.selectbox("Answer", opts, index=opts.index(default) if default in opts else 0, key=f"cp2_{it['id']}")
        if it["type"] in ("contradiction", "ownership"):
            it["reason"] = st.text_input("Reason (needed when you override the default)", it.get("reason") or "", key=f"r_{it['id']}")
        st.divider()
    if st.button("Save answers and continue", type="primary") and not need_analyst():
        data["analyst"] = st.session_state["analyst"]
        cp.write_yaml(path, data)
        drive(run_dir)
        st.rerun()


# ---------------------------------------------------------------------- CP3
elif page == "CP3 Options":
    st.header("Checkpoint 3: choose options")
    if not run_dir or state["stage"] != "CP3":
        st.write("This run is not at Checkpoint 3.")
        st.stop()
    dx = read_json(run_dir / "diagnosis.json")
    rec = read_json(run_dir / "recommendations.json")
    path = run_dir / "cp3_selection.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    st.caption("The tool lists the library options for each misfit; you choose. It never picks one (MT §6.3).")
    for t in dx["compound_tensions"]:
        st.warning(f"Compound tension {' + '.join(t['rules'])}: {t['text']} {t.get('sequencing', '')}")
    for it in data["items"]:
        f = next((x for x in dx["fired"] if x["rule_id"] == it["rule_id"]), {})
        st.subheader(f"{it['rule_id']} {f.get('name', '')} · {f.get('label', '')}")
        st.write(f.get("diagnosis", ""))
        for o in [o for o in rec["options"] if o["rule_id"] == it["rule_id"]]:
            with st.expander(f"{o['option_id']}: {o['title']}"):
                st.markdown(f"**Benefit:** {o['benefit']}  \n**Risk:** {o['risk']}  \n**Why it matters here:** "
                            f"{o.get('why_it_matters_here')} ({', '.join(o.get('evidence_ids', []))})  \n"
                            f"**What would make it fail here:** {o.get('what_would_make_it_fail_here')}  \n"
                            f"**Assumption public data cannot confirm:** {o.get('assumption_public_data_cannot_confirm')}")
        prev = it.get("chosen") or []
        it["chosen"] = st.multiselect("Your choice", it["available"] + ["none"], default=[p for p in prev if p in it["available"] + ["none"]],
                                      key=f"cp3_{it['rule_id']}")
        it["rationale"] = st.text_area("Rationale", it.get("rationale") or "", key=f"cp3r_{it['rule_id']}")
    if st.button("Save choices and build the report", type="primary") and not need_analyst():
        data["analyst"] = st.session_state["analyst"]
        cp.write_yaml(path, data)
        drive(run_dir)
        st.rerun()


# ------------------------------------------------------------------- Report
elif page == "Report":
    st.header("Report")
    if not run_dir or not (run_dir / "report.html").exists():
        st.write("The report is built after Checkpoint 3.")
        st.stop()
    html_text = (run_dir / "report.html").read_text(encoding="utf-8")
    c1, c2, c3 = st.columns(3)
    c1.download_button("Download HTML", html_text, file_name=f"{state['case_id']}_{state['run_id']}_report.html")
    c2.download_button("Download Markdown", (run_dir / "report.md").read_text(encoding="utf-8"),
                       file_name=f"{state['case_id']}_{state['run_id']}_report.md")
    c3.download_button("Download data (JSON)", (run_dir / "report.json").read_text(encoding="utf-8"),
                       file_name=f"{state['case_id']}_{state['run_id']}_report.json")
    st.components.v1.html(html_text, height=1400, scrolling=True)


# ---------------------------------------------------------------- Dashboard
elif page == "Dashboard":
    st.header("Cross-case dashboard")
    rows = []
    for p in all_runs():
        if not (p / "report.json").exists():
            continue
        r = read_json(p / "report.json")
        row = {"case": r["case_id"], "run": r["run_id"], "synthetic": r["synthetic"]}
        for c, v in r["constructs"].items():
            row[c] = None if v["score"] is None else round(v["score"], 1)
        row["fired"] = ", ".join(f"{f['rule_id']} ({f['label'][0]})" for f in r["fired"]) or "–"
        row["cannot assess"] = ", ".join(k for k, x in r["rules"].items() if x["status"] == "cannot_assess") or "–"
        row["outcome"] = (r["outcome"] or {}).get("id", "–")
        row["config"] = (r["config_fingerprint"] or "")[:12]
        rows.append(row)
    if not rows:
        st.write("No finished runs yet.")
        st.stop()
    df = pd.DataFrame(rows)
    st.dataframe(df, hide_index=True, use_container_width=True)
    st.caption("F = FINDING, H = HYPOTHESIS. Same config fingerprint on every row = the core did not change between cases "
               "(generalisability test, MT §7.3).")
    if df["config"].nunique() > 1:
        st.error("Runs used different core configurations; they are not directly comparable.")
    latest = df.drop_duplicates("case")
    chart = latest.set_index("case")[[c for c in ("DA", "SO", "DI", "CA", "EC") if c in latest]]
    st.subheader("Construct profile by case (latest run per case; blank = Insufficient)")
    st.bar_chart(chart.T, stack=False, height=320)
