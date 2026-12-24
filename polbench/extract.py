"""Rule-based extraction. Every fact carries a verbatim quote; verify() drops any fact the source does not support."""
import re
from bisect import bisect_right
from dataclasses import asdict, dataclass

import yaml

from .ingest import ROOT
from .parse import CODES, COVERAGE, clean

PARAMS = yaml.safe_load((ROOT / "config" / "parameters.yaml").read_text())
WORDS = dict(one=1, two=2, three=3, four=4, five=5, six=6, nine=9, twelve=12, eighteen=18, i=1, ii=2, iii=3, iv=4)
WORDS["more than one"] = 2
IN_DAYS = {"day": 1, "week": 7, "month": 30.4}
CPT = re.compile(r"(?<![\w.$-])(\d{5}|\d{4}T|[A-CEGHJ-LPQSV]\d{4})(?![\w%]|\.\d|-\d{4})")
RANGE = re.compile(r"(?<![\w.])(\d{5}|[A-CEGHJ-LPQSV]\d{4})\s?[-–]\s?(\d{5}|[A-CEGHJ-LPQSV]\d{4})(?!\w)")
ICD = re.compile(r"(?<![\w.])([A-TV-Z]\d[\dA-Z]\.[\dA-Z]{1,4})(?![\w])")
MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
DATE = rf"(\d{{1,2}}/\d{{1,2}}/\d{{4}}|(?:{MONTHS}) \d{{1,2}}, \d{{4}})"
META = {
    "effective_date": {"uhc": rf"Effective Date:? ?{DATE}", "cigna": rf"Effective Date[ .:]*{DATE}",
                       "anthem": rf"Publish Date: ?{DATE}", "aetna": rf"(?:Effective|Last Review)[: ]*{DATE}"},
    "policy_number": {"uhc": r"(?:Policy Number:? ?)([\w.]+)", "cigna": r"(?:Coverage Policy Number[ .]*((?:EN)?\d+)|\b(CPG ?\d{3})\b)",
                      "anthem": r"Guideline #: ?([\w.-]+)", "aetna": r"Number: ?(\d{4})"},
}
POSITIVE = re.compile(r"medically necessary|reasonable and necessary|(?:is|are|will be|may be) covered|will cover|considered (?:functional|reconstructive)|(?:is|are) functional|functional indications", re.I)
NEGATIVE = re.compile(r"not (?:considered )?(?:to be )?(?:medically|reasonable|covered)|unproven|experimental|investigational", re.I)
INTERQUAL = re.compile(r"refer to the InterQual|InterQual® (?:CP|criteria)|\bMCG\b", re.I)
PRIOR_AUTH = re.compile(r"(?:prior authorization|precertification|pre-?authorization|prior approval)[^.]{0,120}?(?:required|necessary|must)|requires? (?:prior|pre)[- ]?(?:authorization|certification)", re.I)


@dataclass
class Fact:
    field: str
    value: object
    quote: str
    section: str
    page: int | None
    start: int
    end: int
    confidence: float
    label: str = ""
    unit: str = ""


class Span:
    """Section text that can map a match back to its page, heading and place in the full document."""

    def __init__(self, doc, lines, name):
        self.doc, self.lines, self.name, self.starts = doc, lines, name, []
        pos = 0
        for ln in lines:
            self.starts.append(pos)
            pos += len(ln.text) + 1
        self.text = " ".join(l.text for l in lines)
        self.offset = doc.text.find(self.text) if self.text else -1

    def fact(self, field, value, a, b, conf, **kw):
        lo = max((self.text.rfind(c, 0, a) + 2 for c in (". ", "; ", ": ", "• ")), default=0)
        lo = lo if a - lo < 160 else a
        end = re.compile(r"[.;](?=\s|$)").search(self.text, max(a, b - 1))
        hi = end.end() if end and end.end() - b < 200 else re.compile(r"\b(?=\W|$)").search(self.text, b).start()
        line = self.lines[bisect_right(self.starts, a) - 1]
        return Fact(field, value, self.text[lo:hi], self.name, line.page, self.offset + lo, self.offset + hi, conf, **kw)


def number(raw):
    raw = raw.lower()
    if raw in WORDS:
        return WORDS[raw]
    try:
        return float(raw) if "." in raw else int(raw)
    except ValueError:
        return None


def convert(value, unit, target):
    if not unit or unit == target.rstrip("s"):
        return value
    return round(value * IN_DAYS[unit] / IN_DAYS[target.rstrip("s")])


def named(m, key):
    return next((v for k, v in m.groupdict().items() if k.startswith(key) and v), None)


def parameter(span, name, spec):
    kw = {"label": spec["label"], "unit": spec.get("unit", "")}
    if "flag" in spec:
        m = re.search(spec["flag"], span.text)
        return span.fact(name, "Yes", *m.span(), 0.95, **kw) if m else None
    if "choices" in spec:
        for c in spec["choices"]:
            if m := re.search(c["find"], span.text, re.I):
                # long exclusion lists: quote the end of the match, where the condition itself is named
                return span.fact(name, c["value"], max(m.start(), m.end() - 220), m.end(), 0.8, **kw)
        return None
    hits = []
    for m in re.finditer(spec["find"], span.text, re.I):
        if "exclude" in spec and re.search(spec["exclude"], m[0], re.I):
            continue
        v = number(named(m, "v"))
        if v is not None:
            hits.append((convert(v, (named(m, "u") or "").lower(), spec["unit"]), m))
    if not hits:
        return None
    value, m = hits[0]
    agree = sum(h[0] == value for h in hits) / len(hits)
    return span.fact(name, value, *m.span(), round(0.6 + 0.35 * agree, 2), **kw)


def codes(span):
    found = {}
    for m in RANGE.finditer(span.text):
        a, b = m[1], m[2]
        if a[0] == b[0] or (a.isdigit() and b.isdigit()):
            pre, lo, hi = ("", int(a), int(b)) if a.isdigit() else (a[0], int(a[1:]), int(b[1:]))
            if 0 < hi - lo <= 60:
                found.update({f"{pre}{n:0{5 - len(pre)}d}": m for n in range(lo, hi + 1)})
    for m in CPT.finditer(span.text):
        found.setdefault(m[1], m)
    return found


STATUS = [("other", re.compile(r"^Other .*codes|related to the CPB", re.I)),
          ("not_covered", re.compile(r"not covered|not medically necessary|experimental|investigational|unproven|cosmetic", re.I)),
          ("covered", re.compile(r"covered (?:if|when)|considered medically necessary|may be medically necessary|are medically necessary", re.I))]


HEADING = re.compile(r"^(CPT|HCPCS|ICD-10|Other|Considered|When services)\b")


def code_status(span):
    """Status of each code from the heading it sits under. Listed as covered anywhere means covered for some use."""
    status, seen = "listed", {}
    for ln in span.lines:
        if HEADING.match(ln.text):
            status = next((name for name, rx in STATUS if rx.search(ln.text)), status)
        for c in codes(Span(span.doc, [ln], span.name)):
            seen.setdefault(c, set()).add("listed" if span.doc.payer == "uhc" else status)  # UHC lists codes without a status
    order = ("covered", "not_covered", "other", "listed")
    return {c: next(o for o in order if o in st) for c, st in seen.items()}


def coverage_decision(span):
    yes = [m for m in POSITIVE.finditer(span.text) if not NEGATIVE.search(span.text[max(0, m.start() - 16):m.end()])]
    no = list(NEGATIVE.finditer(span.text))
    if yes:
        return span.fact("decision", "Covered with criteria", *yes[0].span(), 0.9 if len(yes) > 1 else 0.75)
    if no:
        return span.fact("decision", "Not covered", *no[0].span(), 0.8)
    return None


def policy(doc):
    """Structured record for one payer policy."""
    head = Span(doc, doc.lines, "Policy header")
    cov = Span(doc, doc.section(COVERAGE), "Coverage criteria")
    if doc.payer == "cms":
        cov = Span(doc, doc.lines, "Indications and limitations")
    code_span = Span(doc, doc.section(CODES, first_with=CPT), "Coding")
    facts = []
    for f, rx in META.items():
        if doc.payer in rx and (m := re.search(rx[doc.payer], head.text)):
            facts.append(Fact(f, clean(next(g for g in m.groups() if g)), m[0], "Policy header", doc.lines[bisect_right(head.starts, m.start()) - 1].page,
                              m.start(), m.end(), 0.95))
    if d := coverage_decision(cov):
        facts.append(d)
    if m := INTERQUAL.search(cov.text):
        facts.append(cov.fact("external_criteria", "InterQual or MCG", *m.span(), 0.9))
    if m := PRIOR_AUTH.search(head.text):
        facts.append(head.fact("prior_authorization", "Mentioned", *m.span(), 0.7))
    for name, spec in PARAMS.get(doc.topic, {}).items():
        if f := parameter(cov, name, spec):
            facts.append(f)
    kept, rejected = verify(doc, facts)
    cpt = codes(code_span)
    icd = sorted(set(ICD.findall(code_span.text)))
    pages = sorted({code_span.lines[bisect_right(code_span.starts, m.start()) - 1].page or 0 for m in cpt.values()}) if cpt else []
    return {"facts": [asdict(f) for f in kept], "rejected": [asdict(f) for f in rejected],
            "codes": {"cpt_hcpcs": sorted(cpt), "status": code_status(code_span), "icd10": icd, "section": "Coding", "pages": [p for p in pages if p]}}


def verify(doc, facts):
    """A fact survives only if its quote is in the source at the stated offset and contains the captured number."""
    kept, rejected = [], []
    for f in facts:
        ok = bool(f.quote) and doc.text[f.start:f.end] == f.quote
        if ok and isinstance(f.value, (int, float)):
            nums = {float(n) for n in re.findall(r"\d+(?:\.\d+)?", f.quote)}
            nums |= {float(v) for w, v in WORDS.items() if re.search(rf"\b{w}\b", f.quote, re.I)}
            ok = any(round(n * a / b) == round(f.value) or n == f.value for n in nums for a in IN_DAYS.values() for b in IN_DAYS.values())
        (kept if ok else rejected).append(f)
    return kept, rejected
