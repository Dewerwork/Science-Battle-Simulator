"""Run the real batch, plan, run and merge commands on a sparse source roster."""
from pathlib import Path
import subprocess
import sys
import tempfile

batch, chunk = [str(Path(arg).resolve()) for arg in sys.argv[1:]]
with tempfile.TemporaryDirectory() as folder:
    root = Path(folder)

    def run(*args, fails=False):
        result = subprocess.run(args, cwd=root, text=True, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=60)
        if bool(result.returncode) != fails:
            raise RuntimeError(result.stdout)
        return result.stdout

    (root / "units.txt").write_text(
        'Guard [1] Q4+ D4+ | 50pts | Tough(3)\nRifle (24", A2)\n\n'
        'Extra [1] Q4+ D4+ | 40pts | Spawn(3)\nRifle (24", A1)\n\n'
        'Unknown [1] Q4+ D4+ | 40pts | Odd Rule\nRifle (24", A1)\n\n'
        'Hero [1] Q4+ D4+ | 30pts | Hero\nSword (A2)\n', encoding="utf-8")
    log = run(batch, "units.txt", "-t", "1", "-q", "-o", "smoke.bin")
    if "Hero (30pts)" not in log or "Guard (50pts)" not in log:
        raise RuntimeError(log)
    exclusions = (root / "smoke.bin.excluded.tsv").read_text()
    if "Spawn" not in exclusions or "Odd Rule" not in exclusions or "# excluded\t2" not in exclusions:
        raise RuntimeError(exclusions)
    run(batch, "units.txt", "-t", "1", "-q", "-o", "repeat.bin", "-n", "3")
    repeated = (root / "repeat.bin").read_bytes()
    pairs = [(int.from_bytes(repeated[i:i+4], "little"), int.from_bytes(repeated[i+4:i+8], "little") & 0xFFFFF)
             for i in range(16, len(repeated), 8)]
    if pairs != [(a, b) for a in (0, 3) for b in (0, 3) for _ in range(3)]:
        raise RuntimeError(f"Expected each pairing three times in a row, got {pairs}")
    run(batch, "units.txt", "-q", "-o", "bad.bin", "-n", "0", fails=True)
    manifest = "chunks/manifest.txt"
    run(chunk, "plan", "units.txt", "-n", "1", "-o", "chunks")
    run(chunk, "run", manifest, "--all", "-t", "1")
    merge = (chunk, "merge", manifest, "-o", "merged.bin")
    run(*merge)
    original = (root / "merged.bin").read_bytes()
    if len(original) != 16 + 4 * 8:
        raise RuntimeError("Expected four compact matchups")
    if (root / "merged.bin.ruleset").read_text() != (root / "smoke.bin.ruleset").read_text():
        raise RuntimeError("Batch and chunk rulesets differ")
    (root / "chunks/chunk_000000.bin.ruleset").write_text("other edition")
    run(*merge, fails=True)
    if (root / "merged.bin").read_bytes() != original:
        raise RuntimeError("Rejected merge changed existing output")

    run(chunk, "plan", "units.txt", "-n", "1", "-o", "sampled", "-f", "aggregated")
    run(chunk, "run", "sampled/manifest.txt", "--all", "-t", "1", "--sample-rate", "1")
    tier1 = (root / "sampled/chunk_000000.bin").read_bytes()
    tier2 = (root / "sampled/chunk_0_samples.bin").read_bytes()
    if len(tier1) != 272 or [int.from_bytes(tier1[i:i+4], "little") for i in (16, 144)] != [0, 3]:
        raise RuntimeError("Aggregate IDs must match the original loadouts")
    if len(tier2) != 32 + 4 * 16:
        raise RuntimeError(f"Expected four samples, got {len(tier2)} bytes")
    pairs = {(int.from_bytes(tier2[i:i+3], "little"), int.from_bytes(tier2[i+3:i+6], "little"))
             for i in range(32, len(tier2), 16)}
    if pairs != {(0, 0), (0, 3), (3, 0), (3, 3)}:
        raise RuntimeError(f"Unexpected sample IDs {pairs}")
print("Ranked command checks passed")
