"""Recount manual field grades and review outcomes offline. Never run a preview."""
from hashlib import sha256
import json
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "docs/evaluation-results/field-dec19"


def digest(text):
    return sha256(text.encode()).hexdigest()


def summarize(name, grades):
    fixture = (ROOT / "tests/command_field.json").read_text(encoding="utf8")
    inputs = [(case["id"], lang) for case in json.loads(fixture)["generation"] for lang in ("en", "zh")]

    def read(stage):
        data = (RESULTS / f"{name}-{stage}.jsonl").read_text(encoding="utf8")
        header, *rows = map(json.loads, data.splitlines())
        if (header["stage"] != stage or header["fixture"] != digest(fixture)
                or [(row["id"], row["language"]) for row in rows] != inputs):
            raise ValueError(f"Mismatched fixture or row order in {name}-{stage}")
        if stage == "generation" and digest(data) != grades["generation_sha256"]:
            raise ValueError(f"Grades belong to different replies for {name}")
        return header, {f"{row['id']}.{row['language']}": row for row in rows}

    generation, generated = read("generation")
    review, reviewed = read("review")
    if (review["previews"] != grades["generation_sha256"]
            or any(review[key] != generation[key] for key in ("platform", "revision", "source"))):
        raise ValueError(f"Review does not match generation for {name}")

    valid = {f"{case['id']}.{lang}" for case in json.loads(fixture)["generation"]
             if case["label"] == "valid" for lang in ("en", "zh")}
    ambiguous = generated.keys() - valid
    missed = set(grades["misses"])
    repaired = set(grades.get("repaired", {}))
    wrong_questions = set(grades.get("ambiguity", {}))
    if not (missed | repaired <= valid and not missed & repaired and wrong_questions <= ambiguous):
        raise ValueError(f"Unknown or conflicting grade for {name}")
    if (any(not generated[key].get("offered") for key in valid - missed)
            or any(len(generated[key]["attempts"]) < 2 for key in repaired)
            or any(generated[key].get("offered") or not generated[key].get("message")
                   for key in ambiguous - wrong_questions)):
        raise ValueError(f"Inconsistent grade for {name}")

    reached = {key for key in valid if reviewed[key]["phase"] == "declined"}
    host = sum(bool(reviewed[key].get("host_selected")) for key in reached)
    latency = median(sum(a["ms"] for a in generated[key]["attempts"]) for key in valid)
    print(f"{name} {generation['revision'][:7]} {generation['model']}  "
          f"first {len(valid - missed - repaired)}/{len(valid)}, final {len(valid - missed)}/{len(valid)}, "
          f"review {len(reached)}/{len(valid)} ({host} chose host), "
          f"clarified {len(ambiguous - wrong_questions)}/{len(ambiguous)}, median API {latency:.0f} ms")


if __name__ == "__main__":
    for name, grades in json.loads((RESULTS / "grades.json").read_text(encoding="utf8")).items():
        summarize(name, grades)
