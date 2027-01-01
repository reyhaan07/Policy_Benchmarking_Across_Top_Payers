# Policy benchmarking across top payers

Reads public coverage policies from Aetna, UnitedHealthcare, Cigna and Anthem, sets them against the Medicare rule in force in each state, and shows where they differ. Every value links to the sentence it came from.

Built for the Payment Integrity Hackathon, Problem Statement 1.

## See the result

Open `dashboard/index.html` in a browser. It is one file and works offline.

Pick a service and a state, then select any value to read the policy sentence behind it. The slides are in `docs/Policy_Benchmarking_Deck.pptx`.

![Dashboard comparing varicose vein rules in California](docs/dashboard.png)

## What it found

78 policies, 12 services, 26 differences. Five to look at first:

| Service | Payer rule | Medicare rule |
|---|---|---|
| Bariatric surgery | Cigna: BMI 30 with a comorbidity | BMI 35 with a comorbidity |
| Breast reduction | Aetna and Anthem: 3 months of conservative care | 6 months in 10 states |
| Bone growth stimulator after spinal fusion | UnitedHealthcare: 6 months after the failed fusion | 9 months |
| Vagus nerve stimulation for depression | Not covered by any of the four | Covered only inside an approved study |
| Cochlear implant | Hearing aid trial: Aetna 30 days, Cigna 3 months | No trial length given |

Medicare also differs from itself. Varicose vein treatment needs six weeks of conservative care in 12 states and three months in 19.

These are leads for review, not findings of overpayment.

## Run it

Python 3.11 or later.

```bash
pip install -r requirements.txt
```

```bash
python -m polbench all
```

`all` downloads the documents (about 90 MB), then rebuilds the records, accuracy figures and dashboard. It takes under a minute on a normal connection. `fetch` and `build` run the two halves separately. `build` needs one `fetch` first, because the source documents are not stored in this repository.

```bash
python -m pytest -q
```

## Daily updates

`.github/workflows/update-policies.yml` runs `python -m polbench update` once a day. It downloads every policy again, compares it with the last version, and writes a fresh dashboard with a "Policy updates" panel: the old value, the new value and the sentence behind each.

- Results go to the `live-updates` branch. The files in `data/` and `dashboard/` on this branch are the submitted version and are not changed.
- If a policy cannot be downloaded, or its rules can no longer be found on the page, the last good version stays and the policy is listed for a manual check.
- To put the live page online, set GitHub Pages to deploy from the `live-updates` branch.
- GitHub runs the schedule only from the default branch, and pauses it if a public repository has no activity for 60 days.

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
| Update | `polbench/update.py` | Daily check: logs what changed and refreshes the live page |
| Measure | `polbench/evaluate.py` | Precision and recall against `gold/labels.yaml` |

Results are written to `data/processed/benchmark.json` and `dashboard/index.html`. Each fact in the JSON holds its value, unit, quote, section, page (PDF only), position in the source text and confidence.

```
config/      source links and extraction patterns
data/        version log and processed results
dashboard/   page template and the finished dashboard
docs/        slides and screenshot
gold/        reference labels
polbench/    pipeline code
tests/       33 tests, no network needed
```

**Variation score.** For each criterion: 0 if all sources agree, otherwise 50 to 100 by relative distance. A service's score is the average, plus 30 if payers disagree on whether it is covered at all.

**Priority.** Gap size × direction × confidence × share of states. Payer rules looser than Medicare rank highest, because that is where an overpayment rule may be missing.

**Confidence.** For a number, 0.95 when every mention in the policy agrees and lower when the policy gives several values. Coverage decisions get 0.75 to 0.95 depending on how clearly the policy states them.

## Add a payer

1. Add the payer and its document links to `config/sources.yaml`.
2. In `polbench/parse.py`, add the headings that open and close its coverage and coding sections.
3. In `polbench/extract.py`, add how it prints its policy number and date.
4. Run `python -m polbench all`, then check a few values against the source.

Criteria are defined once per service in `config/parameters.yaml` and shared by every payer.

## Accuracy

Measured on 24 labelled policies; method and limits are in `gold/README.md`. The rules were tuned on these same policies, so the current score of 100% is a regression check, not an estimate for unseen policies. On the first run, criteria scored 88.1% precision and 90.2% recall.

## Known limits

- Missing policies: Anthem for varicose veins, TMS and bone growth stimulators; Cigna for varicose veins; UnitedHealthcare for blepharoplasty.
- UnitedHealthcare points to licensed InterQual criteria in 4 of its 11 policies, so those thresholds cannot be compared.
- Dates are what each payer prints. Cigna, UnitedHealthcare and Medicare give an effective date. Aetna pages give the last review date and Anthem pages the publish date.
- No prior authorization rule was found in these policies. The pipeline looks for one, but payers usually publish those lists separately.
- Payer policies other than Anthem's are treated as national. State differences come from the Medicare regional rules.
- Medicare's TMS policies ask for "one trial" of a drug "from at least two different agent classes". The number is recorded as worded; read the quote before treating it as a gap.
- Commercial plans may set their own rules. A difference from Medicare is a lead for review, not an error or an overpayment.
- Three documents have a narrower scope than the service name: UnitedHealthcare on TMS, Cigna on wound therapy and UnitedHealthcare on acupuncture. The dashboard says so.

## AI disclosure

The hackathon rules ask teams to state which AI tools were used and where.

- **Claude Code (Anthropic)** was used to write the code, draft the reference labels, and draft the slides and this README.
- **No AI model runs inside the pipeline.** Extraction uses written rules, so the same input always gives the same output.
- Extracted facts are checked against the source text by `verify()` in `polbench/extract.py`.
