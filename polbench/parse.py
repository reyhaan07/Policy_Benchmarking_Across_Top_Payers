"""Turn a stored document into sections of statements, each with its page or section and character offsets."""
import re
from dataclasses import dataclass, field

import pypdfium2
from bs4 import BeautifulSoup

# heading that opens the block -> headings that close it, per payer layout
COVERAGE = {
    "uhc": (r"Coverage Rationale|Reimbursement Guidelines|Policy", r"Medical Records Documentation.*|Definitions|Applicable Codes|State Exceptions|Definitions .*"),
    "aetna": (r"Policy", r"Background|Table:?|Code|Applicable CPT.*"),
    "cigna": (r"Coverage Policy|GUIDELINES|Guidelines|Medical Necessity.*", r"Coding Information|Health Equity Considerations|General Background|Background and Supporting Information|DESCRIPTION|Coding/Billing Information"),
    "anthem": (r"Clinical Indications", r"Coding|Summary for Members and Families|Discussion/General Information"),
}
CODES = {
    "uhc": (r"Applicable Codes", r"Description of Services|Clinical Evidence|Benefit Considerations|U\.S\. Food.*|References|Questions and Answers"),
    "aetna": (r"CPT codes.*|HCPCS codes.*|Code|Table:?", r"Background|References"),
    "cigna": (r"Coding Information|Coding/Billing Information", r"Health Equity Considerations|General Background|Background and Supporting Information|References|REFERENCES|DESCRIPTION.*|LITERATURE.*|GENERAL BACKGROUND|Considered Experimental, Investigational and/or Unproven when used to report acupuncture point"),
    "anthem": (r"Coding", r"Discussion/General Information|References|Background/Overview"),
}
NOISE = re.compile(
    r"^(Page \d+ of \d+|Medical Coverage Policy: .*|.*Proprietary Information of UnitedHealthcare.*|"
    r"UnitedHealthcare Commercial and Individual Exchange Medical Policy.*|.*Page \d+ of \d+|"
    r"Click here to view the InterQual.*|See Benefit Considerations)$")


@dataclass
class Line:
    text: str
    page: int | None = None


@dataclass
class Statement:
    text: str
    section: str
    page: int | None
    start: int
    end: int


@dataclass
class Document:
    payer: str
    topic: str
    url: str
    lines: list = field(default_factory=list)
    text: str = ""  # full normalised text; statement offsets index into this

    def section(self, table, first_with=None):
        """Longest run between an opening and a closing heading (the first hit is often the contents list).
        With first_with, the first run that contains a match for that pattern."""
        if self.payer not in table:
            return []
        open_re, close_re = (re.compile(rf"^({p})$") for p in table[self.payer])
        best, cur = [], None
        for ln in self.lines:
            if cur is None and open_re.match(ln.text):
                cur = [ln]
            elif cur is not None and close_re.match(ln.text):
                if first_with and any(first_with.match(x.text) for x in cur):
                    return cur
                best, cur = (cur if len(cur) > len(best) else best), None
            elif cur is not None:
                cur.append(ln)
        return best if cur is None or len(best) > 3 else cur


def clean(s):
    s = s.replace("\u00a0", " ").replace("\u00ad", "").replace("\ufffe", "-").replace("\u200b", "")
    return re.sub(r"\s+", " ", s).strip()


def pdf_lines(path):
    pdf = pypdfium2.PdfDocument(str(path))
    for i in range(len(pdf)):
        for raw in pdf[i].get_textpage().get_text_range().splitlines():
            t = clean(raw)
            if t and not NOISE.match(t):
                yield Line(t, i + 1)


BLOCK = ["p", "li", "h1", "h2", "h3", "h4", "h5", "td", "th", "div", "tr", "ul", "ol", "table", "br"]


def html_lines(markup):
    soup = BeautifulSoup(markup, "lxml")
    for tag in soup(["script", "style", "nav", "footer"]):
        tag.decompose()
    for tag in soup.find_all(BLOCK):
        tag.insert_before("\x01")
        tag.insert_after("\x01")
    for chunk in soup.get_text("").split("\x01"):
        t = clean(chunk)
        if t:
            yield Line(t)


def load(payer, topic, url, path=None, markup=None):
    lines = list(pdf_lines(path)) if path is not None and path.suffix == ".pdf" else \
        list(html_lines(markup if markup is not None else path.read_text(errors="ignore")))
    doc = Document(payer, topic, url, lines)
    doc.text = " ".join(l.text for l in lines)
    return doc


BULLET = re.compile(r"^([•o▪\-–*\uf000-\uf0ff]|\d{1,2}\.|[A-Za-z]\.|[ivx]+\.)\s+")


def statements(doc, lines, section):
    """Join wrapped lines, then cut at bullets and sentence ends. Text stays verbatim."""
    out, buf, page = [], [], None

    def flush():
        nonlocal buf
        if buf:
            for s in re.split(r"(?<=[a-z)\]®%][.;:])\s+(?=[A-Z•])", " ".join(buf)):
                if len(s) > 12:
                    pos = doc.text.find(s)
                    out.append(Statement(s, section, page, pos, pos + len(s) if pos >= 0 else -1))
        buf = []

    for ln in lines:
        if BULLET.match(ln.text) or (buf and buf[-1].endswith((".", ":", ";"))) or doc.payer in ("aetna", "anthem", "cms"):
            flush()
        if not buf:
            page = ln.page
        buf.append(ln.text)
    flush()
    return out
