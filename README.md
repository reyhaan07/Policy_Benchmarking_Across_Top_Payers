# Policy benchmarking across top payers

Reads public coverage policies from Aetna, UnitedHealthcare, Cigna and Anthem, sets them against the Medicare rule in force in each state, and shows where they differ. Every value links to the sentence it came from.

Built for the Payment Integrity Hackathon, Problem Statement 1.

## See the result

Open `dashboard/index.html` in a browser. It is one file and works offline.

The slides are in `docs/Policy_Benchmarking_Deck.pptx`.

## Run it

Python 3.11 or later.

```bash
pip install -r requirements.txt
```

```bash
python -m polbench all
```

`all` downloads the documents (about 30 seconds, 80 MB), then rebuilds the records, accuracy figures and dashboard. `fetch` and `build` run the two halves separately. `build` needs one `fetch` first, because the source documents are not stored in this repository.

```bash
python -m pytest -q
```

## Data

All sources are free and open without a login. The full list of links is in `config/sources.yaml`.

| Source | Policies | Format |
|---|---|---|
| Aetna Clinical Policy Bulletins | 12 | HTML |
| UnitedHealthcare commercial medical and reimbursement policies | 11 | PDF |
| Cigna coverage policies | 11 | PDF |
| Anthem clinical guidelines | 9 | HTML |
| Medicare national determinations (NCD) | 6 | CMS download |
| Medicare regional determinations (LCD) and billing articles | 29 | CMS download |

**Location.** Medicare LCDs are written by regional contractors. The CMS download lists which states each contractor covers, so each state gets the rule that applies there: the regional one if it states the criterion, otherwise the national one. One legacy national-provider contract (WPS) lists 48 states; it is ignored so that it does not override the regional contractor. Anthem is limited to the 14 states where it sells its own plans.

**Crawling.** `robots.txt` is checked for every host, requests to one host are two seconds apart, and blocked pages are skipped. Anthem's `robots.txt` disallows PDFs, so only its HTML pages are used.

**Licensed content.** Code numbers are stored; CPT descriptions are not. Where a policy points to InterQual or MCG, the record says so and nothing is copied.

## How it works

| Step | File | What it does |
|---|---|---|
| Fetch | `polbench/ingest.py` | Downloads, hashes, and keeps a new version only when the content changes. Web pages are hashed on their visible text, because their markup changes on every request. `data/manifest.json` is the version log |
| Parse | `polbench/parse.py` | Splits each payer's layout into coverage and coding sections, keeping page numbers |
| Medicare | `polbench/cms.py` | Reads NCDs, LCDs, billing articles and contractor states from the CMS files |
| Extract | `polbench/extract.py` | Applies the patterns in `config/parameters.yaml`, then drops any fact whose quote is not in the source |
| Compare | `polbench/benchmark.py` | Picks the baseline per state, scores differences, finds code conflicts, compares versions |
| Measure | `polbench/evaluate.py` | Precision and recall against `gold/labels.yaml` |

**Variation score.** For each criterion: 0 if all sources agree, otherwise 50 to 100 by relative distance. A service's score is the average, plus 30 if payers disagree on whether it is covered at all.

**Priority.** Gap size × direction × confidence × share of states. Payer rules looser than Medicare rank highest, because that is where an overpayment rule may be missing.

**Confidence.** 0.95 when every mention of a criterion in a policy agrees, lower when the policy gives several values.

## Accuracy

Measured on 24 labelled policies; method and limits are in `gold/README.md`. The rules were tuned on these same policies, so the current score of 100% is a regression check, not an estimate for unseen policies. On the first run, criteria scored 88.1% precision and 90.2% recall.

## Known limits

- Anthem pages were found for 9 of 12 services, UnitedHealthcare and Cigna for 11.
- Prior authorization is recorded only when the policy itself mentions it. Payers usually publish those lists separately.
- Medicare's TMS policies ask for "one trial" of a drug "from at least two different agent classes". The number is recorded as worded; read the quote before treating it as a gap.
- Commercial plans may set their own rules. A difference from Medicare is a lead for review, not an error or an overpayment.
- `(UnitedHealthcare, TMS)` and `(Cigna, wound therapy)` cover a narrower scope than the service name; the dashboard says so.

## AI disclosure

The hackathon rules ask teams to state which AI tools were used and where.

- **Claude Code (Anthropic)** was used to write the code, draft the reference labels and draft the slides.
- **No AI model runs inside the pipeline.** Extraction uses written rules, so the same input always gives the same output.
- Extracted facts are checked against the source text by `verify()` in `polbench/extract.py`.
