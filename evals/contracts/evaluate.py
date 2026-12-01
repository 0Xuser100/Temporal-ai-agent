"""Evaluate reports from the actual API, preserving raw text and scoring decisions."""
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parents[1] / "tests/e2e"))
from review import call, wait_report

# This vocabulary targets four explicitly labeled patterns in the fixture set.
PATTERNS = {
    "fee_escalation": r"(?:fee|price|charge|cost|payment).{0,38}(?:increas|escalat|grow|ris[ei])|(?:increas|escalat|rising).{0,30}(?:fee|price|charge|cost)",
    "unlimited_liability": r"(?:unlimited|uncapped|unbounded).{0,30}liabilit|liabilit.{0,30}(?:unlimited|uncapped|unbounded|without.{0,10}(?:limit|cap))",
    "automatic_renewal": r"auto(?:matic(?:ally)?)?.{0,15}renew|renew.{0,20}automat",
    "unilateral_termination": r"(?:unilateral|without notice|at any time|without cause|for convenience).{0,50}(?:terminat|cancel)|(?:terminat|cancel).{0,50}(?:unilateral|without notice|at any time|without cause|for convenience)",
}

def score(case, report):
    text = report.get("top_cross_contract_risks", "")
    if not isinstance(text, str):
        text = json.dumps(text, ensure_ascii=False)
    predicted = set()
    uncited = []
    unclassified = []
    for line in re.split(r"\n|(?<=[.!?;])\s+(?=[A-Z0-9\[])", text):
        if not line.strip():
            continue
        labels = [name for name, pattern in PATTERNS.items() if re.search(pattern, line, re.I)]
        references = re.findall(r"\bC\d{3}\b", line.upper())
        for label in labels:
            if references:
                predicted.update((ref, label) for ref in references)
            else:
                uncited.append({"category": label, "text": line})
        if not labels:
            unclassified.append(line)
    expected = set(map(tuple, case["expected"]))
    return {"matches": sorted(expected & predicted), "misses": sorted(expected - predicted),
            "false_positives": sorted(predicted - expected), "uncited": uncited,
            "unclassified": unclassified}

def main():
    rows = []
    for case in json.loads((ROOT / "cases.json").read_text()):
        source = f"s3://temporal-dev/alpha/eval/{case['id']}.pdf"
        workflow = call("start", "OP", {"s3_paths": [source]})["workflow_id"]
        ready = wait_report(workflow, lambda item: item.get("status") == "awaiting-review")
        assert ready["sources"] == [source]
        report = ready["report"]
        valid = isinstance(report, dict) and bool(report.get("top_cross_contract_risks"))
        rows.append({"fixture": case, "report": report, "valid_report": valid,
                     "score": score(case, report if valid else {})})
        print("Scored", case["id"], flush=True)
    counts = {key: sum(len(row["score"][key]) for row in rows)
              for key in ("matches", "misses", "false_positives", "uncited", "unclassified")}
    counts["malformed_reports"] = sum(not row["valid_report"] for row in rows)
    precision_den = counts["matches"] + counts["false_positives"] + counts["uncited"]
    counts["cited_precision"] = counts["matches"] / precision_den if precision_den else None
    counts["cited_recall"] = counts["matches"] / (counts["matches"] + counts["misses"])
    Path("contract-evaluation.json").write_text(json.dumps({"counts": counts, "cases": rows}, indent=2))
    print("CLAUSE_SCORE", json.dumps(counts))

if __name__ == "__main__":
    main()
