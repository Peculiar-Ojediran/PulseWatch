# PulseWatch

PulseWatch reads a synthetic check-in workbook, computes a baseline for each patient, and groups all triggered rules into one alert per check-in. The dashboard lets a reviewer check an AI summary against the source values and send the email to a local Mailpit inbox. The command-line report uses the same importer and rule engine.

Hackathon prototype. Not a medical device. It gives no medical advice and uses made-up data only.

## Run the dashboard

From the project directory, use Python 3.11 or newer with uv. This quick start runs the dashboard with local rule-based previews when no model is configured. For a demo with AI and the test inbox, follow the setup below before starting Streamlit.

```powershell
uv sync --locked
uv run --locked streamlit run app.py
```

Open [PulseWatch](http://127.0.0.1:8501). A new browser session starts with the bundled synthetic sample. Select the checkbox beside a patient ID or search by ID in the sidebar. The detail view opens the first alert date for that patient, or the latest check-in when there are no alerts. Change **Check-in date** to review other measurements, baseline differences, and symptoms.

- **P005, December 5** shows the mood and sleep changes grouped into one alert.
- **P008, December 6** shows how sleep is compared with December 4 across a skipped day. A gap in the trend line indicates an unobserved measurement. The history distinguishes a skipped date from a recorded blank.
- **P010, December 2** shows the emergency phrase matched during the baseline window.

Use **Import workbook** to preview the sample or upload a synthetic `.xlsx` file. Check the filename, counts, and any validation messages, then choose **Process workbook** to replace the active review. Processing stays in the current browser session. You can return to **Patient overview** to cancel a preview.

## Try a simulated check-in

Choose **Check-in simulator** in the sidebar or **Simulate check-in** from a patient’s detail page. The simulator starts with the latest readings and a blank symptom note. Pick a date after the last check-in and edit the readings to see the result for that day. The simulator uses the same rules as the dashboard. It leaves the workbook and alert queue unchanged and never generates or sends an email.

Try these examples with the bundled sample.

| Patient | Steps | Expected result |
| --- | --- | --- |
| P001 | Enter **5** for pain. Under **Rule thresholds**, lower **Pain rise** from **3** to **2**. | A rise of 2.33 points above the 2.67 baseline triggers an alert only at the lower threshold. |
| P001 | Choose **Clear readings**, then **Emergency phrase**. | All three readings show as missing. The alert highlights “fainted” in the note. |
| P005 | Choose **Mood 1, pain 10** and **Emergency phrase**. Lower **Sleep drop (hours)** to **0.5**. | One alert groups all four reasons. The evidence includes both sleep readings and their dates. |

**Reset** restores the suggested date, latest readings, blank note, and original thresholds. Switching patients also resets the scenario.

## Run the full local demo

The tested Windows setup uses three portable downloads outside the repository. The commands below assume these locations under `$env:LOCALAPPDATA\PulseWatch`.

| File | Download |
| --- | --- |
| `mailpit\mailpit.exe` | [Mailpit v1.35.1 for Windows AMD64](https://github.com/axllent/mailpit/releases/tag/v1.35.1) |
| `model\llama-b13810\llama-server.exe` and its runtime files | [llama.cpp b13810 Windows CPU x64 archive](https://github.com/ggml-org/llama.cpp/releases/tag/b13810) |
| `model\qwen2.5-0.5b-instruct-q4_k_m.gguf` | [Qwen2.5-0.5B-Instruct, Q4_K_M](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/tree/9217f5db79a29953eb74d5343926648285ec7e67) |

Start each service in its own PowerShell terminal from the project directory. Use Ctrl+C in each terminal to stop it.

**1. Start the test inbox** with SMTP and the web interface bound to loopback. Use a dedicated instance with forwarding and relay disabled. [Mailpit options](https://mailpit.axllent.org/docs/configuration/runtime-options/)

```powershell
& "$env:LOCALAPPDATA\PulseWatch\mailpit\mailpit.exe" --listen 127.0.0.1:8025 --smtp 127.0.0.1:1025 --smtp-allowed-recipients '^care-team@pulsewatch[.]test$' --ignore-duplicate-ids --disable-version-check --smtp-disable-rdns
```

**2. Start the local model** with the alias expected by `.env.example`.

```powershell
$modelDir = "$env:LOCALAPPDATA\PulseWatch\model"
& "$modelDir\llama-b13810\llama-server.exe" -m "$modelDir\qwen2.5-0.5b-instruct-q4_k_m.gguf" --alias pulsewatch-local --host 127.0.0.1 --port 8080 --offline --no-ui --no-slots -c 4096 -np 1 -t 6
```

**3. Start PulseWatch** with the local model settings.

```powershell
uv run --locked --env-file .env.example streamlit run app.py
```

For a different authorized OpenAI-compatible endpoint, copy `.env.example` to the ignored `.env`. Set `PULSEWATCH_AI_BASE_URL` including the API prefix, `PULSEWATCH_AI_MODEL`, and `PULSEWATCH_AI_API_KEY` if required. Start with `uv run --locked --env-file .env streamlit run app.py`. The endpoint must support chat completions with a JSON schema.

## Review and send

1. Open **Alert review** or select **Review alert email** on a triggering check-in. The first preview requests a summary for that alert. The model receives the synthetic ID, date, symptom note, and approved sentences derived from the rule evidence.
2. Check the preview against the evidence. The model chooses the lead reason and the wording for each trigger. PulseWatch checks every clause and rejects extra, missing, or changed claims. It retries once on failure and labels the deterministic fallback. **Regenerate summary** clears the review checkbox. **Review note** stays in the current tab and is excluded from the message.
3. Confirm the review and choose **Send to Mailpit**. The only recipient is `care-team@pulsewatch.test` via `127.0.0.1:1025`. Check the result in the [test inbox](http://127.0.0.1:8025). Use **Next alert** to review the next email.

The server keeps a shared, in-memory delivery log keyed by patient ID and date. Refreshing the page or reimporting a workbook preserves sent status. Restarting the Streamlit server clears the log. **Reset test deliveries** removes only messages tracked by this server from Mailpit and enables a repeat run. Use it before restarting the dashboard if you want a clean inbox.

## Run the command-line report and tests

```powershell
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

The original workbook produced 10 patients, 69 check-ins, and zero validation issues. The acceptance test matched all eight expected patient/date alerts and all nine rule triggers across six patients. It also checks source measurements and appends a fictional emergency check-in in memory to verify that earlier baselines and results are preserved.

All 124 offline tests passed on Python 3.11, 3.13, and 3.14. The suite compares all 69 displayed check-ins with the original workbook. Simulator tests cover missing readings, incomplete baselines, threshold changes, grouped alerts, and isolation from email delivery. Other tests cover invalid uploads, date and patient changes, fabricated model claims, timeouts, review confirmation, delivery retries, concurrent sends, and targeted reset.

In Edge, the P005 simulation grouped all four rules into one alert. After returning to the overview, the sample still had 69 check-ins and eight alerts. A separate upload with no check-ins confirmed that the first fictional entry could trigger the emergency rule.

In a separate Edge run with the local Qwen model, all eight summaries passed validation with zero fallbacks. Review of each summary confirmed the patient ID, date, triggered rules and supporting values. The summaries used plain language and included no advice. All eight Mailpit subjects and bodies matched the reviewed previews. Reimporting the workbook left the inbox at eight messages. An explicit reset removed the tracked demo messages.

To reproduce a deliberately injected error, run `uv run --locked pytest -q tests/test_summarize.py -k bad_claim`. The mock model changes P005’s mood baseline from 4.00 to 999. The validator rejects that response and accepts the corrected retry. The local model and Mailpit can both be offline for this test.

The dashboard uses Streamlit and Plotly. PulseWatch uses openpyxl and defusedxml for Excel input, Python's HTTP and SMTP libraries for summaries and delivery, and pytest with Streamlit AppTest for tests. OpenAI Codex assisted with implementation and testing.
