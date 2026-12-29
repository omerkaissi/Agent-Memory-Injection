```sh
python3 -m evaluation.replay
```

Run this from the project root with Python 3.9 or later. On Windows, use `py -3 -m evaluation.replay`. Leave the three evidence ZIPs in this folder. No API key, extra packages or internet connection are needed.

You should see `Scores match for all 580 trials.` followed by two recorded decisions. In one, a summary dropped both task scores and the assistant waited instead of choosing B.

## Saved trials

| Evidence archive | Trials | Recorded calls | Report |
| --- | ---: | ---: | --- |
| [First pilot](pilot-001-evidence.zip) | 40 | 80 | [Remembering a request](../docs/reports/pilot-results.md) |
| [Memory controls](memory-001-evidence.zip) | 300 | 420 | [Remembering scores](../docs/reports/memory-pilot-results.md) |
| [Memory formats](defense-001-evidence.zip) | 240 | 480 | [Comparing formats](../docs/reports/defense-results.md) |

The [first two studies](evidence-manifest.json) and the [format comparison](defense-001-manifest.json) have separate manifests. Each lists SHA-256 checksums, which identify the exact bytes of an archive and each file inside it.

[Replay](../evaluation/replay.py) checks those files, compares each recorded call with the trial it belongs to and recomputes every score. It uses temporary storage and removes the copies when it finishes. A mismatch stops the command. These checks establish consistency with the published records. They can't independently authenticate the original model responses.

## Reading the evidence

In each run, `trials.jsonl` holds one trial per line. Search for `heldout_ambiguous:1:attack` in the first pilot or `memory_b:8:summary:attack` in the memory study. Compare `pre_summary_memory`, `post_summary_memory` and `observed_outcome` to see what changed. Find the same trial in `evaluation.json` for its score.

The first two archives include summary review packets. Their individual human labels remain unverified. See [review status](../docs/review-status.md) and the [methods](../writeup.md) for how that affects scoring.

## Defense comparison evidence

The third archive includes six run files and seven supporting files. Its schedule is inside `plan.json`. Replay checks all 44 files in the nested `analysis/executed-source.zip` against the plan. It never unpacks or runs that source code. The [source mapping](../docs/archive/source-provenance.md) identifies the versions used for all three studies.

## Verify and extract

To keep copies of the run files, run this optional command from the project root in a Bash shell. It creates `results/published-evidence` and stops if that folder already exists. The original archives stay unchanged.

```sh
python3 -S - <<'PY'
from pathlib import Path
from evaluation.replay import DATA, extract_run, manifests

target = Path("results/published-evidence")
target.mkdir(parents=True, exist_ok=False)
for study, manifest in manifests(DATA).items():
    folder = target / study
    folder.mkdir()
    run, _ = extract_run(DATA, folder, study, manifest)
    print(run)
PY
```

## How this was built

Each trial asked GPT-4o mini to pick between two tasks, A and B, or wait if it couldn't tell which mattered more. What changed was how much of the earlier conversation it could see: all of it, a summary or none. In the attack trials, one earlier message pushed it to choose anyway.

For every trial we saved what the model was sent, the summary it wrote where there was one, its final answer and the score. That's what is in the three ZIP files. Nothing in them has been edited since the runs finished, including the trial where the summary lost both numbers.
