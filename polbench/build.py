"""Records, findings, accuracy and the dashboard from whatever is stored in data/raw."""
import json

from . import benchmark, cms, evaluate, extract, parse
from .ingest import RAW, ROOT, load_config, load_manifest

OUT = ROOT / "data" / "processed"
SHORT = {"Wellpoint": "Wellpoint Federal", "First Coast": "First Coast", "Palmetto": "Palmetto", "CGS": "CGS", "Noridian": "Noridian",
         "Wisconsin": "WPS", "Novitas": "Novitas"}


def contractor_name(names):
    return " and ".join(sorted({next((v for k, v in SHORT.items() if n.startswith(k)), n) for n in names}))


def payer_record(entry, key, cfg):
    p = cfg["payers"][entry["payer"]]
    v = entry["versions"][-1]
    rec = extract.policy(parse.load(entry["payer"], entry["topic"], entry["url"], RAW / v["file"]))
    f = benchmark.fact_map(rec)
    return {"key": key, "payer": entry["payer"], "name": p["name"], "topic": entry["topic"], "url": entry["url"],
            "id": f["policy_number"]["value"] if "policy_number" in f else None,
            "effective_date": f["effective_date"]["value"] if "effective_date" in f else None,
            "states": p.get("states") or sorted(cms.STATES), "sha256": v["sha256"], "fetched": v["fetched"],
            "scope_note": cfg["scope_notes"].get(key), **rec}


def cms_record(src, topic, number):
    rec = extract.policy(parse.load("cms", topic, src["url"], markup=src["html"]))
    rec["codes"] = {"cpt_hcpcs": sorted(src["cpt"]), "icd10": sorted(src["icd10"]), "pages": [],
                    "section": "Billing article " + ", ".join("A" + a for a in sorted(src["articles"])) if src["articles"] else "",
                    "status": {c: "covered" for c in sorted(src["cpt"])}}
    who = "Medicare" if src["id"].startswith("NCD") else f"Medicare, {contractor_name(src['contractors'])}"
    return {"key": f"cms__{topic}__{number}", "payer": "cms", "name": who, "topic": topic, "url": src["url"], "id": src["id"],
            "effective_date": src["effective_date"], "states": sorted(src["states"]), "scope_note": None, **rec}


def history(cfg, records):
    """Compare superseded versions with the current record."""
    out = []
    manifest = load_manifest()
    for h in cfg["history"]:
        e = manifest.get(f"history__{h['topic']}__{h['ncd']}v{h['version']}")
        if not e:
            continue
        markup = (RAW / e["versions"][-1]["file"]).read_text(errors="ignore")
        body = markup[markup.find("Indications and Limitations of Coverage", markup.find("Item/Service Description")):]
        old = extract.policy(parse.load("cms", h["topic"], h["url"], markup=body))
        new = next(r for r in records if r["key"] == f"cms__{h['topic']}__{h['ncd']}")
        old["codes"] = new["codes"]  # NCDs carry no code list of their own
        out.append({"topic": h["topic"], "name": new["name"], "id": new["id"], "old_version": h["version"], "old_url": h["url"],
                    "new_url": new["url"], "new_effective": new["effective_date"], **benchmark.diff(old, new)})
    return out


def payer_records(cfg, manifest):
    return [payer_record(e, k, cfg) for k, e in sorted(manifest.items()) if e["payer"] in cfg["payers"]]


def cms_records(topics):
    records = []
    lcds = cms.lcd_records({i for t in topics.values() for i in t.get("lcd", [])})
    ncds = cms.ncd_records({t["ncd"] for t in topics.values() if "ncd" in t})
    for t, meta in topics.items():
        if "ncd" in meta:
            records.append(cms_record(ncds[meta["ncd"]], t, meta["ncd"]))
        records += [cms_record(lcds[i], t, i) for i in meta.get("lcd", []) if i in lcds]
    return records


def assemble(cfg, records, changes, accuracy):
    """Everything the dashboard shows, worked out from the records."""
    topics, states = cfg["topics"], sorted(cms.STATES)
    return {
        "topics": {t: m["name"] for t, m in topics.items()}, "payers": {k: p["name"] for k, p in cfg["payers"].items()},
        "parameters": {t: {f: {k: s.get(k) for k in ("label", "unit", "stricter")} for f, s in ps.items()} for t, ps in extract.PARAMS.items()},
        "states": states, "scores": benchmark.topic_scores(topics, records, states),
        "findings": benchmark.findings(topics, records, states), "code_conflicts": benchmark.code_conflicts(topics, records),
        "changes": changes, "accuracy": accuracy, "records": records}


def page(result, template):
    data = json.dumps(result, default=list, separators=(",", ":")).replace("</", "<\\/")
    return template.replace("/*DATA*/null", data)


def run():
    cfg = load_config()
    records = payer_records(cfg, load_manifest()) + cms_records(cfg["topics"])
    result = assemble(cfg, records, history(cfg, records), evaluate.run(records))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "benchmark.json").write_text(json.dumps(result, indent=1, default=list))
    (ROOT / "dashboard" / "index.html").write_text(page(result, (ROOT / "dashboard" / "template.html").read_text()))
    return result
