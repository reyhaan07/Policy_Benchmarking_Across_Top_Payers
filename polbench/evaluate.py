"""Precision and recall of the extracted records against gold/labels.yaml."""
import yaml

from .benchmark import fact_map
from .ingest import ROOT


def score(pairs):
    """pairs of (expected, got); a wrong value is both a false positive and a false negative."""
    tp = sum(1 for e, g in pairs if e is not None and e == g)
    fp = sum(1 for e, g in pairs if g is not None and e != g)
    fn = sum(1 for e, g in pairs if e is not None and e != g)
    p, r = tp / (tp + fp) if tp + fp else 1.0, tp / (tp + fn) if tp + fn else 1.0
    return {"tp": tp, "fp": fp, "fn": fn, "precision": round(p, 3), "recall": round(r, 3),
            "f1": round(2 * p * r / (p + r), 3) if p + r else 0.0}


def run(records):
    gold = yaml.safe_load((ROOT / "gold" / "labels.yaml").read_text())
    first = yaml.safe_load((ROOT / "gold" / "first_pass.yaml").read_text())
    recs = {r["key"]: r for r in records}
    before = {}
    pairs, errors = {"Criteria": [], "Coverage decision": [], "Effective date": [], "Policy number": [], "Procedure codes": []}, []

    def add(group, key, field, expected, got):
        pairs[group].append((expected, got))
        if group != "Procedure codes":  # codes were labelled after the first run
            before.setdefault(group, []).append((expected, first.get(key, {}).get(field, got)))
        if expected != got:
            errors.append({"policy": key, "field": field, "expected": expected, "got": got})

    for key, g in gold.items():
        r, f = recs[key], fact_map(recs[key])
        for name, want in g["params"].items():
            add("Criteria", key, name, want, f[name]["value"] if name in f else None)
        add("Coverage decision", key, "decision", g["decision"], f["decision"]["value"] if "decision" in f else None)
        add("Effective date", key, "effective_date", str(g["effective_date"]), r["effective_date"])
        add("Policy number", key, "policy_number", str(g["policy_number"]), r["id"])
        if "codes" in g:
            want, got = {str(c) for c in g["codes"]}, set(r["codes"]["cpt_hcpcs"])
            for c in want | got:
                add("Procedure codes", key, c, c if c in want else None, c if c in got else None)
    return {"policies": len(gold), "reviewed": sum(bool(g["reviewer"]) for g in gold.values()),
            "groups": {k: score(v) for k, v in pairs.items()}, "overall": score([p for v in pairs.values() for p in v]), "errors": errors,
            "first_pass": {k: score(v) for k, v in before.items()}}
