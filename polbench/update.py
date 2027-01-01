"""Scheduled check: re-read every policy, log what changed, refresh the live page.

Writes only to live/. The submitted results in data/ and dashboard/ are read as the starting point and never changed.
"""
import datetime as dt
import json
import shutil

from . import benchmark, build, ingest
from .ingest import ROOT

LIVE = ROOT / "live"
ADMIN = {"effective_date", "policy_number"}  # facts about the document, not about coverage
LOG_LIMIT = 300


def criteria(rec):
    return {f["field"] for f in rec["facts"]} - ADMIN


def suspicious(old, new):
    """A rule that vanishes completely usually means the page layout changed, not the policy."""
    had, has = criteria(old), criteria(new)
    if "decision" in had and "decision" not in has:
        return "the coverage decision could not be found in the new version"
    if had - {"decision"} and not has - {"decision"}:
        return "none of the earlier criteria could be found in the new version"
    if old["codes"]["cpt_hcpcs"] and not new["codes"]["cpt_hcpcs"]:
        return "the procedure code list could not be found in the new version"
    return None


def event(today, kind, rec, **extra):
    return {"date": today, "kind": kind, "key": rec["key"], "name": rec["name"], "topic": rec["topic"], "id": rec["id"],
            "url": rec["url"], "facts": [], "codes_added": [], "codes_removed": [], **extra}


def compare(today, old, new):
    """One log entry for a changed policy, or None when it is the same document."""
    d = benchmark.diff(old, new)
    d["facts"] = [f for f in d["facts"] if f["field"] not in ADMIN]
    dates = {"old_effective": old["effective_date"], "new_effective": new["effective_date"]}
    if d["facts"] or d["codes_added"] or d["codes_removed"]:
        return event(today, "rule", new, **d, **dates)
    if old["states"] != new["states"]:
        return event(today, "states", new, **dates, states_added=sorted(set(new["states"]) - set(old["states"])),
                     states_removed=sorted(set(old["states"]) - set(new["states"])))
    same_text = old.get("sha256") == new.get("sha256") and old["url"] == new["url"]  # a CMS link carries the version number
    if same_text and old["effective_date"] == new["effective_date"]:
        return None
    return event(today, "wording", new, **dates)


def merge(today, old_records, new_records, failures):
    """Newest trustworthy record for each policy, log entries, and the policies that could not be refreshed.

    failures maps a record key to the reason it could not be read today; those keep their last good record.
    """
    old, new = {r["key"]: r for r in old_records}, {r["key"]: r for r in new_records}
    records, events, problems = [], [], []

    def keep(rec, reason):
        records.append(rec)
        problems.append({"key": rec["key"], "name": rec["name"], "topic": rec["topic"], "url": rec["url"], "reason": reason,
                         "last_good": rec.get("checked") or rec.get("fetched")})

    for key in sorted(old.keys() | new.keys()):
        a, b = old.get(key), new.get(key)
        if key in failures:
            if a:
                keep(a, failures[key])
        elif a is None:
            records.append({**b, "checked": today})
            events.append(event(today, "added", b))
        elif b is None:
            events.append(event(today, "withdrawn", a))
        elif reason := suspicious(a, b):
            keep(a, reason + "; the last good version is shown until someone checks it")
        else:
            records.append({**b, "checked": today})
            if e := compare(today, a, b):
                events.append(e)
    return records, events, problems


def read_policies(cfg, old_records, fetch_failures):
    """Records from today's documents, with a reason for each policy that could not be read."""
    manifest, records, failures = ingest.load_manifest(), [], {}
    for key, e in sorted(manifest.items()):
        if e["payer"] not in cfg["payers"]:
            continue
        if key in fetch_failures:
            failures[key] = f"could not be downloaded ({fetch_failures[key]})"
            continue
        try:
            records.append(build.payer_record(e, key, cfg))
        except Exception as x:  # one unreadable document must not stop the other policies
            failures[key] = f"could not be read ({type(x).__name__})"
    cms_error = next((f"Medicare files could not be downloaded ({v})" for k, v in fetch_failures.items() if k.startswith("cms__")), None)
    if not cms_error:
        try:
            records += build.cms_records(cfg["topics"])
        except Exception as x:
            cms_error = f"Medicare files could not be read ({type(x).__name__})"
    if cms_error:
        failures.update({r["key"]: cms_error for r in old_records if r["payer"] == "cms"})
    return records, failures


def live_page(result):
    """The normal dashboard with the update panel added, so the submitted template stays as it is."""
    html = (ROOT / "dashboard" / "template.html").read_text()
    panel, script = (ROOT / "dashboard" / "live_panel.html").read_text().split("<!--SCRIPT-->")
    html = html.replace("<main>", "<main>" + panel, 1).replace("</body>", script + "</body>", 1)
    return build.page(result, html)


def start():
    """First run: begin from the submitted results, so the log starts with changes since then."""
    LIVE.mkdir(exist_ok=True)
    for src, name in ((ROOT / "data" / "manifest.json", "manifest.json"), (build.OUT / "benchmark.json", "benchmark.json")):
        if not (LIVE / name).exists():
            shutil.copy(src, LIVE / name)
    ingest.MANIFEST = LIVE / "manifest.json"
    return json.loads((LIVE / "benchmark.json").read_text())


def run(now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    today = now.date().isoformat()
    cfg, previous = ingest.load_config(), start()
    fetch_failures = dict(ingest.run())
    new, failures = read_policies(cfg, previous["records"], fetch_failures)
    records, events, problems = merge(today, previous["records"], new, failures)
    result = build.assemble(cfg, records, previous["changes"], previous["accuracy"])
    before = previous.get("live", {})
    result["live"] = {
        "checked_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "since": before.get("since", today), "checked": len(records) - len(problems),
        "total": len(records), "problems": problems, "log": (events + before.get("log", []))[:LOG_LIMIT]}
    (LIVE / "benchmark.json").write_text(json.dumps(result, indent=1, default=list))
    (LIVE / "index.html").write_text(live_page(result))
    return result, events


def main():
    result, events = run()
    live = result["live"]
    print(f"{live['checked']} of {live['total']} policies checked, {len(events)} changed, {len(live['problems'])} need attention, {len(result['findings'])} differences")
    for e in events:
        print(f"  {e['kind']:<9} {e['name']}, {result['topics'][e['topic']]}, effective {e.get('old_effective')} -> {e.get('new_effective')}")
        for f in e["facts"]:
            print(f"            {f['label']}: {f['old']} -> {f['new']}")
        for label in ("codes_added", "codes_removed"):
            if e[label]:
                print(f"            {label.replace('_', ' ')}: {', '.join(e[label])}")
    for p in live["problems"]:
        print(f"  ATTENTION {p['key']}: {p['reason']}")
    # the page is already written; a failing exit makes GitHub email the owner
    return f"only {live['checked']} of {live['total']} policies could be checked" if live["checked"] * 2 < live["total"] else 0
