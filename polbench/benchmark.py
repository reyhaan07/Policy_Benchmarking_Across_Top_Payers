"""Line the records up by topic, set the Medicare baseline for each state, score the variation, write findings."""
from .extract import PARAMS

DECISION_WEIGHT = 30  # points added when payers disagree on whether the service is covered at all


def fact_map(rec):
    return {f["field"]: f for f in rec["facts"]}


def baseline(topic, field, state, records):
    """Medicare rule in force in a state: the regional LCD if it states the criterion, otherwise the NCD."""
    ncd = None
    for r in records:
        if r["topic"] == topic and r["payer"] == "cms" and state in r["states"]:
            f = fact_map(r).get(field)
            if f and r["id"].startswith("L"):
                return r, f
            if f:
                ncd = (r, f)
    return ncd


def direction(value, base, stricter):
    if value == base:
        return "same"
    if not isinstance(value, (int, float)) or not isinstance(base, (int, float)):
        return "different"
    return "stricter" if (value > base) == (stricter == "high") else "looser"


def spread(values):
    """0 when every source agrees, 50 to 100 when they do not, by relative distance."""
    if len(set(map(str, values))) < 2:
        return 0
    if all(isinstance(v, (int, float)) for v in values):
        return round(50 + 50 * (max(values) - min(values)) / max(values))
    return 100


def topic_scores(topics, records, states):
    out = {}
    for t in topics:
        recs = [r for r in records if r["topic"] == t]
        parts = {}
        for field in PARAMS[t]:
            vals = [fact_map(r)[field]["value"] for r in recs if field in fact_map(r)]
            if len(vals) > 1 and "flag" not in PARAMS[t][field]:
                parts[field] = spread(vals)
        decisions = {fact_map(r)["decision"]["value"] for r in recs if "decision" in fact_map(r) and not r.get("scope_note")}
        score = sum(parts.values()) / len(parts) if parts else 0
        regional = sum(1 for f in PARAMS[t]
                       if len({str(b[1]["value"]) for s in states if (b := baseline(t, f, s, records))}) > 1)
        out[t] = {"score": min(100, round(score + (DECISION_WEIGHT if len(decisions) > 1 else 0))),
                  "parts": parts, "regional_rules": regional}
    return out


def cite(rec, fact):
    return {"source": rec["name"], "id": rec["id"], "value": fact["value"], "quote": fact["quote"], "section": fact["section"],
            "page": fact["page"], "url": rec["url"], "effective_date": rec["effective_date"], "confidence": fact["confidence"]}


def findings(topics, records, states):
    """Payer against Medicare, grouped by the set of states where the same comparison holds; then Medicare against itself."""
    out = []
    for t, meta in topics.items():
        for field, spec in PARAMS[t].items():
            if "flag" in spec:
                continue
            bases = {s: baseline(t, field, s, records) for s in states}
            groups = {}
            for s, b in bases.items():
                if b:
                    groups.setdefault(b[0]["id"], [b, []])[1].append(s)
            by_value = {}
            for (rec, f), sts in groups.values():
                by_value.setdefault(f["value"], []).append((rec, f, sts))
            for r in records:
                if r["topic"] != t or r["payer"] == "cms" or field not in fact_map(r):
                    continue
                f = fact_map(r)[field]
                for value, members in by_value.items():
                    d = direction(f["value"], value, spec.get("stricter", "high"))
                    sts = sorted(set(s for m in members for s in m[2]) & set(r["states"]))
                    if d != "same" and sts:
                        out.append(finding("payer_vs_medicare", t, meta, field, spec, d, sts, cite(r, f), cite(*members[0][:2])))
            if len(by_value) > 1:
                items = sorted(by_value.items(), key=lambda kv: str(kv[0]))
                lo, hi = items[0][1][0], items[-1][1][0]
                sts = sorted(set(s for v in by_value.values() for m in v for s in m[2]))
                x = finding("medicare_by_region", t, meta, field, spec, "regional", sts, cite(lo[0], lo[1]), cite(hi[0], hi[1]))
                x["by_state"] = {s: b[1]["value"] for s, b in bases.items() if b}
                out.append(x)
            pay = [(r, fact_map(r)[field]) for r in records if r["topic"] == t and r["payer"] != "cms" and field in fact_map(r)]
            if not by_value and len({str(f["value"]) for _, f in pay}) > 1:
                pay.sort(key=lambda p: p[1]["value"])
                sts = sorted(set(pay[0][0]["states"]) & set(pay[-1][0]["states"]))
                out.append(finding("payer_vs_payer", t, meta, field, spec, "different", sts, cite(*pay[-1]), cite(*pay[0])))
    return sorted(out, key=lambda x: -x["priority"])


MONTHS = {4: "1 month", 13: "3 months", 17: "4 months", 26: "6 months", 39: "9 months", 52: "12 months", 78: "18 months"}


def fmt(v, unit):
    if unit == "weeks" and v in MONTHS:
        return MONTHS[v]
    if v == 1 and unit.endswith("s"):
        unit = unit[:-1]
    return f"{v:g} {unit}".strip() if isinstance(v, (int, float)) else str(v).lower()


def finding(kind, topic, meta, field, spec, d, states, a, b):
    unit = spec.get("unit", "")
    gap = spread([a["value"], b["value"]])
    conf = min(a["confidence"], b["confidence"])
    # looser-than-Medicare rules rank first: they are where a payer may be paying for care Medicare would not
    weight = {"looser": 1.0, "regional": 0.9, "different": 0.8, "stricter": 0.6}[d]
    check = {
        "looser": f"Pull paid {meta['name'].lower()} claims that meet {a['source']}'s rule but not the Medicare one, and check whether the gap is intended.",
        "stricter": f"Check that {a['source']}'s tighter rule is applied at claim time; without an edit it exists on paper only.",
        "regional": "Apply the rule for the state where the service was given; one national edit will be wrong in some regions.",
        "different": "Review whether the difference is deliberate and whether claims are edited to match the written rule.",
    }[d]
    return {"kind": kind, "topic": topic, "topic_name": meta["name"], "field": field, "label": spec["label"], "unit": unit,
            "direction": d, "states": states, "a": a, "b": b, "confidence": conf,
            "priority": round(gap * weight * conf * (0.6 + 0.4 * len(states) / 51), 1),
            "headline": f"{meta['name']}: {spec['label'][0].lower() + spec['label'][1:]} is {fmt(a['value'], unit)} at {a['source']}, {fmt(b['value'], unit)} at {b['source']}",
            "check": check}


def code_conflicts(topics, records):
    """Same code listed as covered by one source and as not covered by another."""
    out = []
    for t in topics:
        seen = {}
        for r in records:
            if r["topic"] == t and r["payer"] != "cms":
                for c, s in r["codes"]["status"].items():
                    seen.setdefault(c, {}).setdefault(s, []).append(r)
        for c, by in sorted(seen.items()):
            if "covered" in by and "not_covered" in by:
                out.append({"topic": t, "code": c, "covered_by": [r["name"] for r in by["covered"]],
                            "not_covered_by": [r["name"] for r in by["not_covered"]],
                            "urls": {r["name"]: r["url"] for k in ("covered", "not_covered") for r in by[k]}})
    return out


def diff(old, new):
    """What changed between two versions of one record."""
    a, b = fact_map(old), fact_map(new)
    out = [{"field": k, "label": (b.get(k) or a[k]).get("label") or k, "unit": (b.get(k) or a[k]).get("unit", ""),
            "old": a[k]["value"] if k in a else None, "new": b[k]["value"] if k in b else None,
            "old_quote": a[k]["quote"] if k in a else "", "new_quote": b[k]["quote"] if k in b else ""}
           for k in sorted(set(a) | set(b)) if a.get(k, {}).get("value") != b.get(k, {}).get("value")]
    ca, cb = set(old["codes"]["cpt_hcpcs"]), set(new["codes"]["cpt_hcpcs"])
    return {"facts": out, "codes_added": sorted(cb - ca), "codes_removed": sorted(ca - cb)}
