# PulseWatch

PulseWatch reads a synthetic daily check-in workbook, calculates a fixed baseline for each patient, and lists the check-ins that meet the project's alert rules. This first milestone runs locally from the command line.

Hackathon prototype. Not a medical device. It gives no medical advice and uses made-up data only.

## Run the sample

From the project directory, use Python 3.11 or newer with uv. The lockfile pins the runtime and test dependencies.

```powershell
uv sync --locked
uv run --locked python -m pulsewatch data/sample.xlsx
uv run --locked python -m pulsewatch data/sample.xlsx --patient P005
uv run --locked pytest -q
```

The first report lists every patient, the latest check-in, and how many check-ins triggered alerts. The patient view shows the dates and observation counts behind the baseline, each day's values, changes from baseline, and the evidence for each triggered rule. Row-level validation messages identify the sheet and Excel row that needs review.

## Data and rules

`data/sample.xlsx` is the original fictional workbook from the Patry AI Hackathon / Mindstride **Project 5 – Health alerts** archive. The importer reads the **Patients**, **Check-ins**, and **Alerts** sheets. The workbook's **Read first** and **Alerts** sheets are the sources of the default rules in `pulsewatch/rules.py`.

The engine sorts each patient's check-ins by date and calculates separate means for mood, pain, and sleep over the first three actual check-ins. A blank answer contributes no observation to that metric. The engine uses exact fractions for comparisons and rounds only the displayed measurements.

An invalid patient or date excludes that row. An invalid metric leaves the check-in in place with the affected measurement marked missing. Exact duplicates collapse into one check-in. When duplicate rows disagree, the importer flags the source rows, withholds the disputed fields, and keeps their date in sequence.

| Rule | When it triggers |
| --- | --- |
| Pain | After the baseline window, pain rises at least 3 points above baseline. |
| Mood | After the baseline window, mood drops at least 2 points below baseline. |
| Sleep | Two successive post-baseline check-ins both record sleep at least 2.5 hours below baseline. A skipped calendar day preserves adjacency. A recorded blank breaks the pair. |
| Emergency words | Symptoms contain “chest pain”, “can't breathe”, or “fainted” on any check-in, including a baseline date. Matching tolerates changes in case, whitespace, and apostrophe style and preserves the literal matched text. |

Every triggering patient/date produces one alert record with all its reasons. To try a different threshold, run `uv run python -m pulsewatch data/sample.xlsx --pain-rise 5`. The command validates and prints the active thresholds. Editing prose in Excel does not change the engine configuration.

## Verification and scope

The original workbook produced 10 patients, 69 check-ins, and zero validation issues. The acceptance test matched all eight expected patient/date alerts and all nine rule triggers across six patients. It also checks source measurements and appends a fictional emergency check-in in memory to verify that earlier baselines and results are preserved. All 49 importer, rule, acceptance, and command-line tests passed on Python 3.11, 3.13, and 3.14.

The dashboard, AI-generated summaries, and delivery to a local test inbox are later milestones. This version produces alert records. It uses openpyxl to read Excel, defusedxml for XML parsing, and pytest for tests. OpenAI Codex assisted with implementation and tests.
