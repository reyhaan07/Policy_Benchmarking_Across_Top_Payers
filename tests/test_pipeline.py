import pytest

from polbench import benchmark, evaluate, extract, ingest
from polbench.parse import CODES, COVERAGE, load

UHC = """<p>Contents</p><p>Coverage Rationale</p><p>Applicable Codes</p>
<p>Coverage Rationale</p><p>Vein ablation is proven and medically necessary after a 3-month trial of conservative care.</p>
<p>It is limited to adults.</p><p>Laser is not medically necessary for all other uses.</p><p>Documentation is needed.</p>
<p>Applicable Codes</p><p>36475</p><p>36478</p><p>References</p>"""


@pytest.fixture
def doc():
    return load("uhc", "varicose", "https://example.org/p", markup=UHC)


def test_coverage_section_skips_contents_list(doc):
    text = " ".join(l.text for l in doc.section(COVERAGE))
    assert "3-month trial" in text and "36475" not in text


def test_duration_is_normalised_and_quoted(doc):
    fact = benchmark.fact_map(extract.policy(doc))["conservative_care"]
    assert fact["value"] == 13 and fact["unit"] == "weeks"
    assert "3-month trial of conservative" in fact["quote"]


def test_every_kept_fact_is_verbatim(doc):
    for f in extract.policy(doc)["facts"]:
        assert doc.text[f["start"]:f["end"]] == f["quote"]


@pytest.mark.parametrize("change", [{"quote": "a 6-month trial of conservative care."}, {"value": 26}, {"start": 0}, {"quote": ""}])
def test_unsupported_fact_is_rejected(doc, change):
    good = extract.Fact(**benchmark.fact_map(extract.policy(doc))["conservative_care"])
    for k, v in change.items():
        setattr(good, k, v)
    kept, rejected = extract.verify(doc, [good])
    assert not kept and rejected == [good]


def test_code_ranges_expand():
    d = load("cigna", "varicose", "u", markup="<p>Coding Information</p><p>97810-97814</p><p>E0747</p><p>G89.29</p><p>References</p>")
    span = extract.Span(d, d.section(CODES, first_with=extract.CPT), "Coding")
    assert set(extract.codes(span)) == {"97810", "97811", "97812", "97813", "97814", "E0747"}


def test_footnote_in_a_description_does_not_change_code_status():
    d = load("aetna", "varicose", "u", markup="<p>CPT codes covered if selection criteria are met:</p><p>36475</p><p>first vein [not covered for reticular veins]</p>"
             "<p>36476</p><p>CPT codes not covered for indications listed in the CPB:</p><p>0524T</p><p>Background</p>")
    status = extract.code_status(extract.Span(d, d.section(CODES, first_with=extract.CPT), "Coding"))
    assert status == {"36475": "covered", "36476": "covered", "0524T": "not_covered"}


def rec(payer, id_, states, value, field="conservative_care"):
    f = {"field": field, "value": value, "quote": "q", "section": "s", "page": None, "confidence": 0.9, "label": "l", "unit": "weeks"}
    return {"payer": payer, "id": id_, "name": id_, "topic": "varicose", "states": states, "facts": [f], "url": "u", "effective_date": "d",
            "codes": {"cpt_hcpcs": ["36475"], "status": {}}}


def test_regional_rule_beats_national_and_respects_state():
    recs = [rec("cms", "NCD 1", ["CA", "NY"], 4), rec("cms", "L1", ["NY"], 6)]
    assert benchmark.baseline("varicose", "conservative_care", "NY", recs)[1]["value"] == 6
    assert benchmark.baseline("varicose", "conservative_care", "CA", recs)[1]["value"] == 4
    assert benchmark.baseline("varicose", "conservative_care", "TX", recs) is None


def test_findings_only_name_states_where_payer_and_rule_overlap():
    recs = [rec("cms", "L1", ["NY", "TX"], 6), rec("anthem", "A", ["NY", "CA"], 13)]
    found = benchmark.findings({"varicose": {"name": "Veins"}}, recs, ["CA", "NY", "TX"])
    assert [(f["states"], f["direction"]) for f in found] == [(["NY"], "stricter")]


@pytest.mark.parametrize("value,base,stricter,expected", [(13, 6, "high", "stricter"), (30, 35, "high", "looser"),
                                                          (2, 2.5, "low", "stricter"), (5, 5, "low", "same"), ("No", "Yes", "high", "different")])
def test_direction(value, base, stricter, expected):
    assert benchmark.direction(value, base, stricter) == expected


def test_diff_reports_changed_criterion_and_codes():
    old, new = rec("cms", "L1", [], 6), rec("cms", "L1", [], 13)
    new["codes"] = {"cpt_hcpcs": ["36475", "36482"], "status": {}}
    d = benchmark.diff(old, new)
    assert (d["facts"][0]["old"], d["facts"][0]["new"], d["codes_added"]) == (6, 13, ["36482"])


def test_new_version_only_when_content_changes(tmp_path, monkeypatch):
    monkeypatch.setattr(ingest, "RAW", tmp_path)
    m = {}
    assert ingest.record_version(m, "k", {"url": "u"}, b"one", ".html")
    assert not ingest.record_version(m, "k", {"url": "u"}, b"one", ".html")
    assert ingest.record_version(m, "k", {"url": "u"}, b"two", ".html")
    assert len(m["k"]["versions"]) == 2


def test_page_token_is_not_a_new_version(tmp_path, monkeypatch):
    monkeypatch.setattr(ingest, "RAW", tmp_path)
    page, m = "<html><script>t='{}'</script><input value='{}'><p>Wait {} months</p></html>", {}
    assert ingest.record_version(m, "k", {"url": "u"}, page.format("a", "a", 3).encode(), ".html")
    assert not ingest.record_version(m, "k", {"url": "u"}, page.format("b", "b", 3).encode(), ".html")
    assert ingest.record_version(m, "k", {"url": "u"}, page.format("b", "b", 6).encode(), ".html")


def test_logged_document_missing_from_disk_is_saved_again(tmp_path, monkeypatch):
    monkeypatch.setattr(ingest, "RAW", tmp_path)
    m = {}
    ingest.record_version(m, "k", {"url": "u"}, b"one", ".html")
    saved = tmp_path / m["k"]["versions"][0]["file"]
    saved.unlink()
    assert not ingest.record_version(m, "k", {"url": "u"}, b"one", ".html")
    assert saved.read_bytes() == b"one" and len(m["k"]["versions"]) == 1


def test_robots_block_is_respected(monkeypatch):
    class R:
        status_code, text = 200, "User-agent: *\nDisallow: /private/"
    monkeypatch.setattr(ingest.requests, "get", lambda *a, **k: R())
    out = ingest.fetch_host("example.org", [{"url": "https://example.org/private/a.pdf", "format": "pdf"}])
    assert out[0][1] is None and "robots" in out[0][2]


def test_wrong_value_counts_against_precision_and_recall():
    s = evaluate.score([(1, 1), (2, 3), (None, 4), (5, None)])
    assert (s["tp"], s["fp"], s["fn"]) == (1, 2, 2)
