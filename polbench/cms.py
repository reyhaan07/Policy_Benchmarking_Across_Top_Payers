"""Medicare baseline: NCDs, LCDs with their billing articles, and the states each contractor covers."""
import csv
import io
import zipfile
from collections import defaultdict
from functools import cache

from .ingest import RAW, load_manifest

csv.field_size_limit(10**9)
LCD_URL = "https://www.cms.gov/medicare-coverage-database/view/lcd.aspx?lcdid={}&ver={}"
NCD_URL = "https://www.cms.gov/medicare-coverage-database/view/ncd.aspx?ncdid={}&ncdver={}"
STATES = set("AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC "
             "ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".split())
SPLIT = {"QN": "NY", "UN": "NY", "DN": "NY", "NF": "CA", "SF": "CA"}  # MCD splits NY and CA into regions
NATIONWIDE = 40  # one A/B contract listing this many states is the legacy national-provider contract


@cache
def _inner(kind):
    v = load_manifest()[f"cms__{kind}"]["versions"][-1]
    outer = zipfile.ZipFile(RAW / v["file"])
    name = next(n for n in outer.namelist() if n.endswith("_csv.zip"))
    return zipfile.ZipFile(io.BytesIO(outer.read(name)))


def rows(kind, table):
    with _inner(kind).open(table + ".csv") as fh:
        yield from csv.DictReader(io.TextIOWrapper(fh, encoding="cp1252", errors="replace"))


@cache
def contractor_states():
    abbr = {r["state_id"]: r["state_abbrev"] for r in rows("lcd", "state_lookup")}
    out = defaultdict(set)
    for r in rows("lcd", "contractor_jurisdiction"):
        s = SPLIT.get(abbr.get(r["state_id"]), abbr.get(r["state_id"]))
        if not r["term_date"] and s in STATES:
            out[r["contractor_id"]].add(s)
    return dict(out)


def lcd_records(ids):
    """LCD text, contractor names, states and article codes for the given LCD ids."""
    ids, out = set(ids), {}
    for r in rows("lcd", "lcd"):
        if r["lcd_id"] in ids and r["status"] == "A":
            out[r["lcd_id"]] = {
                "id": "L" + r["lcd_id"], "version": r["lcd_version"], "title": r["title"],
                "effective_date": (r["rev_eff_date"] or r["orig_det_eff_date"])[:10],
                "html": "<h2>Coverage Indications, Limitations, and/or Medical Necessity</h2>" + r["indication"]
                        + "<h2>Utilization Guidelines</h2>" + r["util_guide"],
                "url": LCD_URL.format(r["lcd_id"], r["lcd_version"]),
                "states": set(), "contractors": set(), "articles": set(), "cpt": set(), "icd10": set()}
    names = {r["contractor_id"]: r["contractor_bus_name"] for r in rows("lcd", "contractor")}
    cs = contractor_states()
    for r in rows("lcd", "lcd_x_contractor"):
        d = out.get(r["lcd_id"])
        if d and r["lcd_version"] == d["version"]:
            d["contractors"].add(names[r["contractor_id"]])
            st = cs.get(r["contractor_id"], set())
            if len(st) < NATIONWIDE:
                d["states"] |= st
    by_article = defaultdict(set)
    for r in rows("lcd", "lcd_related_documents"):
        d = out.get(r["lcd_id"])
        if d and r["lcd_version"] == d["version"] and r["r_article_id"]:
            d["articles"].add(r["r_article_id"])
            by_article[r["r_article_id"]].add(r["lcd_id"])
    billing = {r["article_id"]: r["article_version"] for r in rows("article", "article")
               if r["article_id"] in by_article and "response to comment" not in r["title"].lower()}
    for table, col, dest in (("article_x_hcpc_code", "hcpc_code_id", "cpt"), ("article_x_icd10_covered", "icd10_code_id", "icd10")):
        for r in rows("article", table):
            if billing.get(r["article_id"]) == r["article_version"]:
                for lid in by_article[r["article_id"]]:
                    out[lid][dest].add(r[col])
    return out


def ncd_records(ids):
    ids, out = set(ids), {}
    for r in rows("ncd", "ncd_trkg"):
        if r["NCD_id"] in ids:
            out[r["NCD_id"]] = {
                "id": "NCD " + r["NCD_mnl_sect"], "version": r["NCD_vrsn_num"], "title": r["NCD_mnl_sect_title"],
                "effective_date": r["NCD_efctv_dt"][:10],
                "html": "<h2>Item/Service Description</h2>" + r["itm_srvc_desc"]
                        + "<h2>Indications and Limitations of Coverage</h2>" + r["indctn_lmtn"],
                "url": NCD_URL.format(r["NCD_id"], r["NCD_vrsn_num"]), "states": set(STATES),
                "contractors": {"CMS (national)"}, "articles": set(), "cpt": set(), "icd10": set()}
    return out
