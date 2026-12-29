from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "data" / "sample.xlsx"


def run_cli(*arguments):
    return subprocess.run(
        [sys.executable, "-m", "pulsewatch", *map(str, arguments)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


def test_patient_view_explains_sleep_across_a_skipped_day():
    result = run_cli(SAMPLE, "--patient", "P008")
    assert result.returncode == 0, result.stderr
    assert "8 alerts across 6 patients | 9 rule triggers" in result.stdout
    assert "Validation issues: 0" in result.stdout
    assert "Sleep: baseline 7.00, current 4.00, change -3.00" in result.stdout
    assert "Previous check-in 2026-12-04: sleep 4.50 h, change -2.50 h" in result.stdout
    assert "Hackathon prototype. Not a medical device." in result.stdout


def test_custom_threshold_is_visible_and_changes_results():
    result = run_cli(SAMPLE, "--pain-rise", "5")
    assert result.returncode == 0, result.stderr
    assert "pain rise 5" in result.stdout
    assert "5 alerts across 4 patients | 6 rule triggers" in result.stdout


@pytest.mark.parametrize("extra", [("--patient", "unknown"), ("--sleep-drop", "abc"), ("--mood-drop", "-1")])
def test_invalid_requests_produce_a_concise_error(extra):
    result = run_cli(SAMPLE, *extra)
    assert result.returncode == 2
    assert result.stderr.strip()
    assert "Traceback" not in result.stderr
