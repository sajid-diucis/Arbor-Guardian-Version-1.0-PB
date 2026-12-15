from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from typing import Any

PARITY_GATE = 0.05


@dataclass(frozen=True)
class Confusion:
    tp: int = 0
    fp: int = 0
    fn: int = 0
    tn: int = 0

    @property
    def tpr(self) -> float:
        denom = self.tp + self.fn
        return self.tp / denom if denom else 0.0

    @property
    def fpr(self) -> float:
        denom = self.fp + self.tn
        return self.fp / denom if denom else 0.0


class SubgroupFairnessAuditor:
    """Cohort parity auditor; enforces <=5.0% max gap for FPR and TPR."""

    COHORTS = ("age", "gender", "geography", "thermal_regime")

    def audit(self, records: list[dict[str, Any]]) -> dict[str, Any]:
        gauges: dict[str, dict[str, Confusion]] = {cohort: {} for cohort in self.COHORTS}
        for record in records:
            actual = int(record["y_true"])
            predicted = int(record["y_pred"])
            for cohort in self.COHORTS:
                label = str(record[cohort])
                conf = gauges[cohort].setdefault(label, Confusion())
                if actual and predicted:
                    gauges[cohort][label] = Confusion(conf.tp + 1, conf.fp, conf.fn, conf.tn)
                elif actual and not predicted:
                    gauges[cohort][label] = Confusion(conf.tp, conf.fp, conf.fn + 1, conf.tn)
                elif not actual and predicted:
                    gauges[cohort][label] = Confusion(conf.tp, conf.fp + 1, conf.fn, conf.tn)
                else:
                    gauges[cohort][label] = Confusion(conf.tp, conf.fp, conf.fn, conf.tn + 1)

        report: dict[str, Any] = {"cohorts": {}, "max_subgroup_gap": 0.0}
        for cohort in self.COHORTS:
            entries: list[dict[str, Any]] = []
            for label, conf in sorted(gauges[cohort].items()):
                entries.append(
                    {
                        "subgroup": label,
                        "tpr": round(conf.tpr, 4),
                        "fpr": round(conf.fpr, 4),
                        "n": conf.tp + conf.fp + conf.fn + conf.tn,
                    }
                )
            report["cohorts"][cohort] = entries
            if len(entries) >= 2:
                tpr_gap = max(
                    abs(entries[0]["tpr"] - entries[1]["tpr"]),
                    abs(entries[1]["tpr"] - entries[0]["tpr"]),
                )
                fpr_gap = max(
                    abs(entries[0]["fpr"] - entries[1]["fpr"]),
                    abs(entries[1]["fpr"] - entries[0]["fpr"]),
                )
                report["max_subgroup_gap"] = max(report["max_subgroup_gap"], tpr_gap, fpr_gap)
        return report


def balanced_synthetic_cohorts() -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for i in range(400):
        y = 1 if i < 200 else 0
        pred = y
        age = "60-74" if i % 2 == 0 else "75+"
        gender = "F" if i % 4 < 2 else "M"
        geography = "Dhaka_Urban" if i % 3 != 0 else "Semi_Urban"
        thermal = "Temp >= 30C" if i % 5 < 2 else "< 30C"
        records.append(
            {
                "y_true": y,
                "y_pred": pred,
                "age": age,
                "gender": gender,
                "geography": geography,
                "thermal_regime": thermal,
            }
        )
    return records


def biased_synthetic_cohorts() -> list[dict[str, Any]]:
    records = balanced_synthetic_cohorts()
    for index, record in enumerate(records):
        if record["thermal_regime"] == "Temp >= 30C" and record["y_true"] == 1:
            records[index] = dict(record, y_pred=0)
    return records


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Arbor Guardian fairness parity gate")
    parser.add_argument("--verify-gate", action="store_true")
    parser.add_argument("--inject-bias", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    if not args.verify_gate:
        parser.print_help()
        return 0

    auditor = SubgroupFairnessAuditor()
    records = biased_synthetic_cohorts() if args.inject_bias else balanced_synthetic_cohorts()
    report = auditor.audit(records)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(json.dumps(report, indent=2))

    if report["max_subgroup_gap"] > PARITY_GATE:
        print(
            f"FAIL: subgroup fairness gap {report['max_subgroup_gap']:.4f} exceeds 5.0% parity gate"
        )
        return 1
    print("PASS: subgroup fairness parity gate satisfied")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
