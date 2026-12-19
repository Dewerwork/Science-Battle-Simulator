"""Convert the pinned Army Forge samples and run them through the pipeline and parser.

Usage: check_army_forge_pipeline.py <path to test_army_forge_pipeline binary>
No network required.
"""
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "scripts"))
import import_army_forge as af  # noqa: E402

samples = sorted((root / "tests" / "data" / "army_forge").glob("*.json"))
with tempfile.TemporaryDirectory() as tmp:
    args = []
    for s in samples:
        args += ["--from-file", str(s)]
    if af.main(args + ["-o", tmp]) != 0:
        sys.exit("import failed")
    sys.exit(subprocess.call([sys.argv[1], tmp]))
