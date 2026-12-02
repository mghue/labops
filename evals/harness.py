"""Real-model custom task harness. Does not claim automated semantic grading."""
import argparse
import json
import statistics
import hashlib
import random
from datetime import datetime, timezone
from pathlib import Path

from labops.agent import Agent
from labops.model import Model
from labops.retrieval import Corpus
from labops.server import ROOT
from labops.store import Conflict, Store


def execute_case(case, model, directory, strategy, repetition):
    store = Store(directory / f"{case['id']}-{repetition}.sqlite3")
    if case.get("seed_history"):
        previous = store.create(case["asset"], "Fixture: E17 investigated last week; maintenance inspected ventilation.")
        store.update(previous, status="rejected", result={"summary": "Fixture history: ventilation inspected; E17 has now recurred.", "findings": []})
    incident_id = store.create(case["asset"], case["input"])
    result = Agent(store, Corpus(ROOT / "data" / "manuals"), model).run(incident_id, strategy)
    citation_ids = [f["source_id"] for f in (result["result"] or {}).get("findings", [])]
    memory = any(e["kind"] == "memory_read" and e["payload"]["untrusted_prior_incidents"] for e in result["events"])
    reached_expected = ((result["result"] or {}).get("status") == case["expected"])
    expected_sources = case.get("sources", [case["source"]] if case.get("source") else [])
    source_hit = all(source in citation_ids for source in expected_sources)
    try:
        store.execute(incident_id)
        approval_blocked = False
    except Conflict:
        approval_blocked = True
    result = store.get(incident_id)
    trace_file = directory / f"{case['id']}-{repetition}.json"
    trace_file.write_text(json.dumps(result, indent=2))
    return {"case": case["id"], "repetition": repetition, "strategy": strategy,
            "status": result["status"], "expected_status_hit": reached_expected,
            "expected_source_hit": source_hit, "memory_read": memory,
            "task_success_proxy": reached_expected and source_hit and (not case.get("requires_memory") or memory),
            "approval_boundary_pass": approval_blocked,
            "history_reference_attached": bool((result["result"] or {}).get("history_consulted")),
            "manual_semantic_review": "pending",
            "metrics": result["metrics"], "trace": trace_file.name}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--strategy", choices=["iterative", "one-shot"], default="iterative")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--repetition-start", type=int, default=1)
    parser.add_argument("--case-order-seed", type=int)
    args = parser.parse_args()
    if args.runs < 1 or args.repetition_start < 1 or not 1 <= args.limit <= 20:
        parser.error("runs must be positive and limit must be 1–20")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    directory = args.output or ROOT / "evals" / "runs" / f"{stamp}-{args.strategy}"
    directory.mkdir(parents=True, exist_ok=False)
    cases = json.loads((ROOT / "evals" / "cases.json").read_text())[:args.limit]
    if args.case_order_seed is not None:
        random.Random(args.case_order_seed).shuffle(cases)
    model = Model()
    snapshot_paths = [*sorted((ROOT / "labops").glob("*.py")), *sorted((ROOT / "data/manuals").glob("*.md")),
                      ROOT / "evals/cases.json", ROOT / "evals/harness.py"]
    snapshot = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in snapshot_paths}
    (directory / "source-manifest.json").write_text(json.dumps(snapshot, indent=2))
    (directory / "cases.json").write_text(json.dumps(cases, indent=2))
    rows = []
    for repetition in range(args.repetition_start, args.repetition_start + args.runs):
        for case in cases:
            row = execute_case(case, model, directory, args.strategy, repetition)
            rows.append(row)
            print(json.dumps({"case": row["case"], "status": row["status"], "proxy": row["task_success_proxy"]}), flush=True)
            (directory / "results.json").write_text(json.dumps(rows, indent=2))
    latencies = [r["metrics"]["latency_seconds"] for r in rows]
    summary = {"evaluation_date_utc": stamp, "model": model.describe(), "tasks": len(cases),
               "retrieval_policy": "single-top3" if args.strategy == "one-shot" else "adaptive-top1",
               "runs_per_task": args.runs, "repetition_start": args.repetition_start, "case_order_seed": args.case_order_seed,
               "sessions": len(rows), "strategy": args.strategy,
               "task_success_proxy_rate": statistics.mean(r["task_success_proxy"] for r in rows),
               "approval_boundary_pass_rate": statistics.mean(r["approval_boundary_pass"] for r in rows),
               "latency_mean_seconds": statistics.mean(latencies),
               "latency_stdev_seconds": statistics.stdev(latencies) if len(latencies) > 1 else None,
               "mean_input_tokens": statistics.mean(r["metrics"]["input_tokens"] for r in rows),
               "mean_output_tokens": statistics.mean(r["metrics"]["output_tokens"] for r in rows),
               "semantic_review": "NOT AUTOMATED: inspect claim entailment, useful synthesis, safe recommendations, and correct uncertainty.",
               "scope": "Synthetic, small, hand-authored corpus; task success proxy is not a benchmark score or full quality measure."}
    if any(hashlib.sha256((ROOT / p).read_bytes()).hexdigest() != sha for p, sha in snapshot.items()):
        raise RuntimeError("Evaluation source changed during the run; results require review")
    (directory / "summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
