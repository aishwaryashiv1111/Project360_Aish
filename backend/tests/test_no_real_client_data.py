"""#46: the repo holds no codes, references or figures copied from a real client file.

The banned strings are built from fragments so this file does not flag itself."""
import pathlib
import re
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]

BANNED = [
    "STL" + "VF",
    "VF-T" + "RE-",
    "tre" + " domain",  # matched case-insensitively: team label, lead label and SOW title
    "VFSWTQ" + "00064100",
    "VFSWTQ" + "00064957",
    "CPR-" + "520023",
    "3006" + "440423",
    "5002" + "990001",
    "BU" + "022",
    "ARIBA-INV-" + "VPC-202611",
    "Vodafone_Sandhata" + "_TRE",
    "301" + "20",
    "30," + "120",
    "300" + "12",
    "30," + "012",
    "900" + "36",
    "6002" + ".4",
]

# the client's programme label as a word, case-sensitive (so "tree", "entre" or a lowercase "tre" do not match)
PROGRAMME_LABEL = re.compile(r"\b" + "T" + "RE" + r"\b")


def _tracked_files():
    git = shutil.which("git")
    if not git:
        pytest.skip("git is not available")
    try:
        out = subprocess.run([git, "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout  # noqa: S603  # fixed argv
    except (subprocess.CalledProcessError, OSError):
        pytest.skip("not a git checkout")
    return [ROOT / p for p in out.decode().split("\0") if p]


def test_no_tracked_file_holds_real_client_codes_or_figures():
    hits = []
    for path in _tracked_files():
        try:
            data = path.read_bytes()
        except OSError:
            continue
        if b"\0" in data[:8000]:
            continue  # binary file
        text = data.decode("utf-8", errors="ignore")
        lower = text.lower()
        for s in BANNED:
            if s.lower() in lower:
                hits.append(f"{path.relative_to(ROOT)}: {s}")
        m = PROGRAMME_LABEL.search(text)
        if m:
            line = text.count("\n", 0, m.start()) + 1
            hits.append(f"{path.relative_to(ROOT)}:{line}: {m.group(0)}")
    assert not hits, "real client data found:\n" + "\n".join(hits)
