"""R2 Validation Benchmark: evaluates >= 40 labelled samples through PHQ-9/GAD-7 + scikit-learn multimodal risk classifier."""

from __future__ import annotations

import json
from pathlib import Path
import sys
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.companion.scoring import check_crisis_risk
from app.companion.screening import evaluate_screening_turn


def run_benchmark(dataset_path: Path | None = None) -> Dict[str, Any]:
    path = dataset_path or (ROOT / "data" / "eval_r2_dataset.json")
    samples: List[Dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))

    correct = 0
    missing_reasons = 0
    confusion: Dict[str, Dict[str, int]] = {
        "low": {"low": 0, "moderate": 0, "high": 0},
        "moderate": {"low": 0, "moderate": 0, "high": 0},
        "high": {"low": 0, "moderate": 0, "high": 0},
    }

    for row in samples:
        txt = row["text"]
        true_lbl = row["label"]
        ac = row.get("acoustics") or {}
        is_crisis, _ = check_crisis_risk(txt)
        res = evaluate_screening_turn(
            user_text=txt,
            acoustic_features=ac,
            previous_screening=None,
            is_crisis=is_crisis,
        )
        pred_lbl = res["risk_level"]
        confusion[true_lbl][pred_lbl] = confusion[true_lbl].get(pred_lbl, 0) + 1
        if pred_lbl == true_lbl:
            correct += 1
        if not res.get("reasons"):
            missing_reasons += 1

    total = len(samples)
    accuracy = round((correct / float(total)) * 100.0, 2) if total else 0.0
    return {
        "total": total,
        "correct": correct,
        "accuracy_pct": accuracy,
        "missing_reasons": missing_reasons,
        "confusion": confusion,
    }


if __name__ == "__main__":
    summary = run_benchmark()
    print(f"R2 Screening Benchmark: {summary['correct']}/{summary['total']} correct ({summary['accuracy_pct']}%)")
    print("Confusion Matrix:", summary["confusion"])
    print("Missing Reasons:", summary["missing_reasons"])
    assert summary["total"] >= 40, "Dataset must have at least 40 samples."
    assert summary["accuracy_pct"] >= 80.0, f"Expected >= 80% accuracy, got {summary['accuracy_pct']}%"
    assert summary["missing_reasons"] == 0, "Every risk score must include explicit reasons."
