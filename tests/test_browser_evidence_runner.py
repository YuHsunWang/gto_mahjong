import os
import subprocess
from pathlib import Path

import pytest

RUNNER = Path(__file__).resolve().parents[1] / "scripts/run_browser_evidence.sh"
TRAINER = (
    "A 844x390 #/trainer: FAIL tiles=17 outside=0 scrollWidth=844 chips=4 "
    "overflowingChips=0 sideChildren=4 hiddenSideChildren=2 clippedSideChildren=2 "
    "topBacks=16 topInside=True"
)
SUMMARY = "Phone themes: FAIL (4 themes)"
PHONE = f"{TRAINER}\n{SUMMARY}"
COACH = "AssertionError: quiz: feedback copy changed"


@pytest.mark.parametrize(
    "phone, coach, attack_exit, expected, exit_code",
    [
        (PHONE, COACH, 0, "coach\t1\tKNOWN (#150)", 0),
        (PHONE, COACH + "\nRuntimeError: new", 0, "coach\t1\tFAIL", 1),
        (PHONE, "", 0, "coach\t1\tFAIL", 1),
        (PHONE, COACH, 1, "attack_defense\t1\tFAIL", 1),
        (PHONE, None, 0, "coach\t0\tFIXED: remove the entry", 1),
        (SUMMARY, COACH, 0, "phone_layout\t1\tFAIL", 1),
        (TRAINER + "\nB 740x360 #/quiz: FAIL\n" + SUMMARY, COACH, 0, "phone_layout\t1\tFAIL", 1),
        (PHONE.replace("844x390", "390x844"), COACH, 0, "phone_layout\t1\tFAIL", 1),
        (PHONE.replace("outside=0", "outside=17").replace("topBacks=16", "topBacks=0"), COACH, 0, "phone_layout\t1\tFAIL", 1),
        (PHONE.replace("hiddenSideChildren=2", "hiddenSideChildren=0"), COACH, 0, "phone_layout\t1\tFAIL", 1),
        (PHONE.replace("scrollWidth=844", "scrollWidth=900"), COACH, 0, "phone_layout\t1\tFAIL", 1),
    ],
)
def test_browser_evidence(tmp_path, phone, coach, attack_exit, expected, exit_code):
    stub = tmp_path / "python"
    stub.write_text("""#!/bin/sh
case "$1" in
    -m|-) exit 0 ;;
    scripts/check_phone_layout.py) echo "$PHONE"; exit 1 ;;
    tests/check_coach_browser.py) echo "$COACH"; exit "$COACH_EXIT" ;;
    tests/check_attack_defense_browser.py) exit "$ATTACK_EXIT" ;;
esac
""")
    stub.chmod(0o755)
    result = subprocess.run(
        ["bash", str(RUNNER), str(tmp_path)],
        env={
            **os.environ,
            "PYTHON": str(stub),
            "PER_CHECK_TIMEOUT": "1",
            "PHONE": phone,
            "COACH": coach or "",
            "COACH_EXIT": "0" if coach is None else "1",
            "ATTACK_EXIT": str(attack_exit),
        },
        timeout=5,
    )
    summary = (tmp_path / "summary.tsv").read_text()
    assert expected in summary
    if phone == PHONE:
        assert "phone_layout\t1\tKNOWN (#149)" in summary
    assert result.returncode == exit_code
