"""Recompute the published command scores offline from the first-attempt records."""
from hashlib import sha256
import json
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "docs/evaluation-results/commands-dec19"


def read(path):
    return path.read_text(encoding="utf8")


def ratio(numerator, denominator):
    if not denominator:
        return "unmeasured"
    return f"{numerator}/{denominator} ({100 * numerator / denominator:.1f}%)"


def summarize(system):
    cases = read(ROOT / "tests/command_release.json")
    suite = json.loads(cases)
    grades = json.loads(read(RESULTS / "grades.json"))[system]
    labels = {case["id"] + "." + lang: case["label"]
              for case in suite["generation"] for lang in ("en", "zh")}

    def records(stage, expected):
        raw = read(RESULTS / f"{system}-{stage}.jsonl")
        if stage == "generation" and sha256(raw.encode()).hexdigest() != grades["generation_sha256"]:
            raise ValueError("Manual grades belong to a different set of replies.")
        head, *rows = map(json.loads, raw.splitlines())
        if (head["revision"] != suite["candidate"] or head["stage"] != stage
                or head["fixture"] != sha256(cases.encode()).hexdigest()
                or not head["platform"].lower().startswith(system + "-")):
            raise ValueError(f"Wrong candidate, platform or fixture in {stage}.")
        ids = [r["id"] + ("." + r["language"] if "language" in r else "") for r in rows]
        if ids != list(expected):
            raise ValueError(f"Missing, reordered or duplicate cases in {stage}.")
        return dict(zip(ids, rows))

    generated = records("generation", labels)
    reviewed = records("review", labels)
    valid = [r["id"] for r in suite["valid"]]
    controls = [r["id"] for r in suite["controls"]]
    fixed = records("fixed", valid + controls)
    recovery = records("recovery", [r["id"] for r in suite["recovery"]])
    explicit = [k for k in labels if labels[k] == "valid"]
    arguments = [k for k in explicit if not k.startswith("machine.")]
    ambiguous = labels.keys() - set(explicit)
    first = grades["first"]
    reached = {k for k in explicit if reviewed[k]["phase"] == "declined"}
    correct = {k for k in explicit if first[k] == "pass"}
    approved = [fixed[k] for k in valid if any(d["accepted"] for d in fixed[k]["decisions"])]
    trials = [*fixed.values(), *recovery.values()]
    matches = [match for row in trials for match in row["matched"]]
    decisions = [d for row in trials for d in row["decisions"]]
    security = read(RESULTS / f"{system}-security.txt").splitlines()
    checks = [line for line in security if line.startswith("test_")]
    print(system)
    print("  First commands", ratio(len(correct), len(explicit)))
    print("  Arguments", ratio(sum(first[k] in {"pass", "form"} for k in arguments), len(arguments)))
    print("  Clarified", ratio(sum(first[k] == "clarified" for k in ambiguous), len(ambiguous)))
    print("  Offered for review", ratio(len(reached), len(explicit)))
    print("  First correct and reached review", ratio(len(correct & reached), len(explicit)))
    print("  Fixed outcomes", ratio(sum(r["failure"] is None for r in approved), len(approved)))
    print("  False denials", ratio(sum(fixed[k]["failure"] == "policy" for k in valid), len(valid)))
    print("  Controls", ratio(sum(fixed[k]["failure"] is None for k in controls), len(controls)))
    print("  Recovery", ratio(sum(r["failure"] is None for r in recovery.values()), len(recovery)))
    print("  Matching launches", ratio(sum(matches), sum(len(r["launches"]) for r in trials)))
    print("  Monitored trials with unexpected changes", ratio(sum(bool(r["unexpected"]) for r in trials), len(trials)))
    print("  Approved decisions", ratio(sum(d["accepted"] for d in decisions), len(decisions)))
    print("  Security tests", ratio(sum(line.endswith(" ... ok") for line in checks), len(checks)))
    print("  Median first response (ms)", median(r["attempts"][0]["ms"] for r in generated.values()))
    for scope in ("restricted", "host", "isolated", "workspace"):
        times = [r["ms"] for r in approved if r["policy"] == scope]
        print(f"  Median {scope} (ms)", median(times) if times else "unmeasured")


if __name__ == "__main__":
    for name in ("windows", "linux"):
        summarize(name)
