import json

import pytest

from polbench import build, ingest, update

OLD = json.loads((build.OUT / "benchmark.json").read_text())


def rec(key="aetna__varicose", value=13, decision="Covered with criteria", sha="a", date="2026-01-01", codes=("36475",)):
    def f(field, v):
        return {"field": field, "value": v, "quote": f"{field} {v}", "section": "s", "page": None, "confidence": 0.9, "label": field, "unit": "weeks"}
    facts = [f("decision", decision)] * bool(decision) + [f("conservative_care", value)] * bool(value)
    return {"key": key, "payer": key.split("__")[0], "name": "Aetna", "topic": "varicose", "id": "0050", "url": "u", "states": ["NY"],
            "effective_date": date, "sha256": sha, "fetched": "2026-12-24", "scope_note": None, "facts": facts,
            "codes": {"cpt_hcpcs": list(codes), "status": {}}}


def test_changed_number_is_published_and_logged_with_both_quotes():
    records, events, problems = update.merge("2027-01-02", [rec()], [rec(value=26, sha="b")], {})
    assert records[0]["facts"][1]["value"] == 26 and not problems
    f = events[0]["facts"][0]
    assert (events[0]["kind"], f["old"], f["new"], f["old_quote"], f["new_quote"]) == (
        "rule", 13, 26, "conservative_care 13", "conservative_care 26")


def test_unchanged_policy_is_not_logged():
    records, events, _ = update.merge("2027-01-02", [rec()], [rec()], {})
    assert not events and records[0]["checked"] == "2027-01-02"


@pytest.mark.parametrize("new,kind", [(rec(sha="b"), "wording"), (rec(date="2027-01-01"), "wording"), (rec(codes=["36475", "36482"]), "rule")])
def test_kind_of_change(new, kind):
    assert [e["kind"] for e in update.merge("d", [rec()], [new], {})[1]] == [kind]


@pytest.mark.parametrize("broken", [rec(decision=None, sha="b"), rec(value=None, sha="b"), rec(codes=[], sha="b")])
def test_page_that_lost_its_rules_keeps_the_last_good_version(broken):
    records, events, problems = update.merge("2027-01-02", [rec()], [broken], {})
    assert records == [rec()] and not events and problems[0]["last_good"] == "2026-12-24"


def test_download_failure_keeps_the_last_good_version():
    records, events, problems = update.merge("d", [rec()], [], {"aetna__varicose": "HTTP 403"})
    assert records == [rec()] and not events and problems[0]["reason"] == "HTTP 403"


def test_policy_gone_from_the_source_is_removed_and_logged():
    records, events, _ = update.merge("d", [rec("cms__varicose__1")], [], {})
    assert not records and events[0]["kind"] == "withdrawn"


def test_full_run_offline_changes_only_the_live_folder(tmp_path, monkeypatch):
    """Every download fails: the page still builds from the last good data and the submitted files are untouched."""
    submitted = [ingest.MANIFEST, build.OUT / "benchmark.json", ingest.ROOT / "dashboard" / "index.html"]
    before = [p.read_bytes() for p in submitted]
    monkeypatch.setattr(update, "LIVE", tmp_path / "live")
    monkeypatch.setattr(ingest, "MANIFEST", ingest.MANIFEST)  # restored after the test
    monkeypatch.setattr(ingest, "fetch_host", lambda host, jobs: [(j, None, "HTTP 403") for j in jobs])
    result, events = update.run()
    assert not events and len(result["records"]) == len(OLD["records"]) == len(result["live"]["problems"])
    assert result["findings"] == OLD["findings"] and result["scores"] == OLD["scores"]
    html = (tmp_path / "live" / "index.html").read_text()
    assert 'id="live-log"' in html and "/*DATA*/null" not in html
    assert [p.read_bytes() for p in submitted] == before
