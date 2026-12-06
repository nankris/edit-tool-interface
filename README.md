# Edit-tool interface experiment

A synthetic JavaScript repair benchmark explores how edit interfaces fail when given deliberately stressed representations of fixed repairs.

**Write-up:** *Same AI, Different Edit Tool: Where Coding Failures Really Happen* (draft, not yet published) on [Tech in General](https://nandigamharikrishna.substack.com).

## Question

How do patch, exact string replacement, and line-and-hash anchored edits behave on selected ambiguous, whitespace-sensitive, and stale-file repairs?

## Setup

The committed fixtures contain 11 synthetic JavaScript tasks, each with an expected repair and tests. The runner applies the same intended repair through three interfaces, using deliberately different stress cases for each. It tests locally on CPU with Python, Node.js, and GNU patch. The original hardware is not recorded. The main benchmark uses no model, training, random sampling, or external dataset. An incomplete Codex CLI probe is recorded separately; its model version is not recorded.

## Results

The counts below are copied from `results/summary.json`; each interface has 11 trials.

| Interface | Functional passes | Rejected | Wrong location |
| --- | ---: | ---: | ---: |
| Patch | 8 | 2 | 1 |
| String replace | 5 | 5 | 1 |
| Hash anchor | 11 | 0 | 0 |

The runner labels any applied output differing from the oracle, or failing its test, `wrong_location`; that label does not always mean the edit landed at a different location. Per-task records are in `results/details.csv` and `results/details.jsonl`.

## Reproduce

From a fresh clone, install Python, Node.js and GNU patch using your system package manager. Python dependencies are standard-library only; `requirements.txt` documents this. Run from the repository root:

```sh
python3 -m pip install -r requirements.txt
python3 runner.py
```

This CPU-only run rebuilds `results/summary.json`, `results/details.csv`, and `results/details.jsonl` from the committed fixtures and oracle files, overwriting those files. The original summary also contains presentation and probe metadata that the runner does not regenerate; its aggregate counts can be compared directly. Use a copy of the repository to preserve the original artifacts. GNU patch is required to reproduce the recorded patch behavior; the limited Python fallback can behave differently. No GPU, model download, paid API, or external service is needed for the main benchmark. The separate Codex probe is incomplete and is not reproduced by the runner; it requires an authenticated external CLI service.

## Repository layout

- `fixtures/`: broken programs, tests, and the stale snapshot.
- `oracle/`: expected repairs and structured operations.
- `apply/` and `runner.py`: edit backends and benchmark runner.
- `results/`: recorded outputs and the separate probe.
- `blog/`: write-up draft.

## Licences

The repository code is MIT licensed; see `LICENSE`. The synthetic fixtures and oracle files are included in this repository; no external dataset is used. The separate probe used the proprietary Codex service; its underlying model and licence are not identified in the recorded artifacts. No model weights or external datasets are redistributed.

## Caveats

This is a small, hand-crafted JavaScript suite, with no randomized seeds or statistical sampling. Stress inputs differ across interfaces and were selected to expose particular failures, so the scores do not establish a general ranking or isolate the interface as the sole cause. The reported functional result additionally requires an exact oracle match. The stale-file retry is simulated and its accounting does not capture every intermediate operation. The Codex probe produced a proposal but could not edit in its read-only sandbox; it is not an end-to-end model evaluation. The short content hashes can collide, and the Python patch fallback is not equivalent to GNU patch. The original summary contains metadata that is not rebuilt by the runner.
