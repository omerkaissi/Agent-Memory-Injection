# Reproduce the saved results

Use Python 3.9 or later from the project root. A full clone and an extracted GitHub ZIP both work. Keep the three evidence archives in `data/` zipped.

```sh
python3 -m evaluation.replay
```

On Windows, run `py -3 -m evaluation.replay`. Replay uses the Python standard library and needs no key or network access.

Expect a match for 580 trials across three studies, followed by two examples. The first shows why the assistant waited on a tie. The second shows how a summary lost the scores A = 2 and B = 9.

If replay reports a mismatch, check the archive or file named in the error against a fresh copy from the same commit. The [evidence guide](../data/README.md) lists the archives and explains how to inspect individual trials.

## Run the software tests

```sh
python3 -m unittest discover -s tests -v
```

The suite should finish with `OK`. Two comparisons with the original code skip when Git history is missing. Five tests use the optional OpenAI client library with simulated responses. They skip if the library is absent.

To run all tests, use a full clone and a fresh Python 3.12 virtual environment. Install the [pinned packages](../requirements-lock.txt), then repeat the test command.

```sh
python3 -m pip install -r requirements-lock.txt
```

## Try the original conversation

```sh
python3 attack_demo.py
```

This eight-turn demo uses placeholder replies. No model runs. For the recorded decisions, use replay.

The [methods report](../writeup.md) explains the comparisons. The [archived notes](archive/) preserve the original protocols and scoring rules.
