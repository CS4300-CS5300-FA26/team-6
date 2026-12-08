"""Every pylint suppression in the project says why it is there (#187).

Pylint's own useless-suppression check (fail-on in pyproject.toml) covers
suppressions that no longer hide anything; this covers the reason.
"""
import os
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SUPPRESSION = re.compile(r"#\s*pylint:\s*disable(?:-(?:next|line))?\s*=")
WITH_REASON = re.compile(
    r"#\s*pylint:\s*disable(?:-(?:next|line))?\s*=\s*[\w-]+(?:\s*,\s*[\w-]+)*\s+#\s*\S"
)


def suppressions_without_reason(root):
    """Return path:line for each pylint disable comment with no inline reason."""
    missing = []
    for folder, dirs, files in os.walk(root):
        dirs[:] = [name for name in dirs if not name.startswith(".")]  # .venv, .git
        for path in (Path(folder) / name for name in files if name.endswith(".py")):
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if SUPPRESSION.search(line) and not WITH_REASON.search(line):
                    missing.append(f"{path.relative_to(root)}:{number}")
    return sorted(missing)


@pytest.mark.unit
def test_every_project_suppression_has_a_reason():
    """Given the project source, when scanned, then no disable lacks a reason."""
    missing = suppressions_without_reason(REPO)
    assert not missing, f"pylint disables need an inline reason: {missing}"


@pytest.mark.unit
def test_scan_flags_a_suppression_without_a_reason(tmp_path):
    """Bare disables are reported; ones with a trailing reason are not."""
    pragma = "# pylint" + ": disable"  # split so this file's own scan skips it
    (tmp_path / "bare.py").write_text(f"x = 1  {pragma}=invalid-name\n")
    (tmp_path / "next.py").write_text(f"{pragma}-next=invalid-name\nx = 1\n")
    (tmp_path / "line.py").write_text(f"x = 1  {pragma}-line=invalid-name\n")
    (tmp_path / "empty_reason.py").write_text(f"x = 1  {pragma}=invalid-name  #   \n")
    (tmp_path / "ok.py").write_text(
        f"x = 1  {pragma}=invalid-name  # Django name\n"
        f"y = 2  {pragma}=invalid-name, no-member  # spaced list\n"
    )
    for folder in ("tests", ".venv"):  # nested folders count; hidden ones are skipped
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "deps.py").write_text(f"x = 1  {pragma}=invalid-name\n")
    assert suppressions_without_reason(tmp_path) == [
        "bare.py:1",
        "empty_reason.py:1",
        "line.py:1",
        "next.py:1",
        "tests/deps.py:1",
    ]
