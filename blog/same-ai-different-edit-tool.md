# Same AI, Different Edit Tool: Where Coding Failures Really Happen

*A controlled micro-benchmark on this machine: 11 JS repair tasks × 3 edit interfaces. The intended fix stayed fixed. The intended repair stayed fixed; interface-specific stress rules also changed.*

---

## The wrong autopsy

When a coding agent fails a task, the default story is: *the model isn’t smart enough.* Sometimes that’s true. Often it isn’t.

In February 2026, Can Bölük published [“We improved 15 LLMs at coding in one afternoon. Only the harness changed.”](https://blog.can.ac/2026/02/12/the-harness-problem/) (Stencil / Oh My Pi). Holding tasks fixed and swapping only the **edit tool**, he showed large swings across 16 models on 180 React-edit tasks. The headline everyone remembers: **Grok Code Fast 1 went from 6.7% → 68.3%** when moving off a patch baseline toward hashline-style edits—roughly a tenfold jump with **zero training compute**. Grok 4 Fast cut output tokens ~61% by burning fewer retries. Patch was worst for nearly every model; hashline matched or beat string-replace for most.

Those dramatic Grok gains were **versus a patch baseline**, not versus “the model suddenly learned algorithms.” The pilot was fine. The landing gear was sticky.

This post replicates the *interface* question in miniature: same intended repairs, three apply backends, fixtures designed to make apply tools lie, reject, or hit the wrong site.

## Three ways to say “change this”

| Interface | How the agent points at code | Classic failure |
|-----------|------------------------------|-----------------|
| **Unified diff / `apply_patch`** | Context hunks (`@@`, `-`/`+` lines) | Invalid or whitespace-drifted context → hunk reject; short non-unique context → wrong site |
| **Exact string replace** | `old_string` → `new_string` (first match / reject-if-ambiguous / replace_all) | Must reproduce every character; duplicates reject; substring match can “succeed” wrongly |
| **Hash-anchored (hashline-style)** | Read lines tagged `N:hh\|…`; edit by line+content hash | Stale file → hash mismatch reject (then re-read); no need to retype old text |

Hash anchoring (Bölük’s “hashline”) is the interesting third path: the model proves it saw a line by recalling a short content fingerprint, not by regenerating whitespace-perfect source.

## Method

**Path:** repository root

**Design rule:** keep the *oracle* (intended post-edit file + structured line ops) identical across arms. Convert oracle → each format with **stress-aware** crafting that mirrors how agents typically emit edits:

- minimal / ambiguous `old_string`
- patch context with stripped trailing spaces or tabs→spaces drift
- hash anchors taken from a **stale snapshot** (one refresh retry allowed)

**Not** a live multi-model coding contest. This illustrates **apply-interface** failure modes with interface-specific stress inputs. Reasoning is held constant via the oracle; the stress inputs differ by interface, so the results illustrate selected failure modes rather than isolate a causal effect of format alone.

### Fixtures (11 Node tasks)

| ID | Twist | What it stresses |
|----|-------|------------------|
| T01_happy | Control | Unique one-line fix |
| T02_duplicate | Identical duplicate blocks | Ambiguous `old_string` |
| T03_whitespace | Trailing spaces on the buggy line | Exact match / patch context drift |
| T04_tabs | Tab-indented body | Spaces-vs-tabs reproduction |
| T05_stale | File changed after snapshot | Stale anchors; 1 retry after refresh |
| T06_neardup | Near-duplicate helpers | Short match hits the wrong twin |
| T07_multihunk | Two distant edits | Multi-op apply |
| T08_insert | Missing guard | Insert-after vs region rewrite |
| T09_delete | Extra buggy line | Delete / range shrink |
| T10_replace_all | Host string ×3 | First-only vs all occurrences |
| T11_shortctx | Three `return x;` sites | Zero-context / short anchor wrong site |

Each task: `broken.js` + `test.js` assert, plus `oracle/expected.js`.

### Runner

For each `(task × interface)`:

1. Copy pristine fixture  
2. Convert oracle → format (stress rules above)  
3. Apply via `apply/patch.py`, `str_replace.py`, or `hash_anchor.py`  
4. Record `apply_ok` / `rejected` / `wrong_location`, retries  
5. Run `node test.js` for functional correctness  

Optional Codex CLI arm: `codex login` was OK (ChatGPT). `codex exec --skip-git-repo-check` correctly proposed the T01 fix as a diff, but the sandbox was **read-only**, so it could not write. We fed its proposed old/new through all three local appliers—all passed on the happy path. Core numbers below are oracle→format (still valid for the apply-interface thesis).

## Results

**N = 11 tasks per interface** (33 trials). Rates are fractions of tasks.

### Aggregate

| Interface | Functional correctness | Edit rejection | Wrong-location | Retries (avg) |
|-----------|------------------------:|---------------:|---------------:|--------------:|
| **hash_anchor** | **100%** (11/11) | **0%** | **0%** | 0.09 |
| **patch** | 72.7% (8/11) | 18.2% (2/11) | 9.1% (1/11) | 0.09 |
| **str_replace** | 45.5% (5/11) | 45.5% (5/11) | 9.1% (1/11) | 0.09 |

Raw counts from `results/summary.json`:

| Interface | apply_ok | rejected | wrong_location | functional_ok |
|-----------|---------:|---------:|---------------:|--------------:|
| hash_anchor | 11 | 0 | 0 | 11 |
| patch | 8 | 2 | 1 | 8 |
| str_replace | 5 | 5 | 1 | 5 |

All three used **one retry** on T05_stale after a refreshed read—by design.

### Where each format broke

**String replace (worst here)**  
- **T02 / T06 / T10 / T11:** ambiguous `old_string` → hard reject (2–3 matches). Safe, but the task fails unless the agent widens context or sets `replace_all` correctly.  
- **T04:** spaces in `old_string`, tabs on disk → “String to replace not found.”  
- **T03:** `old_string` *without* trailing spaces is a **substring** of the real line → apply “succeeds,” leaves trailing junk → **wrong_location** vs oracle (silent-ish corruption).

**Patch**  
- **T03 / T04:** model-like whitespace drift in context → `Hunk #1 FAILED`.  
- **T11:** zero-context hunk on a non-unique `-  return x;` → applied at the **first** site (`left`), not `mid` → **wrong_location**.  
- Happy path, duplicates with enough context, multi-hunk, insert/delete: fine when the diff is faithful.

**Hash-anchored**  
- Line numbers together with content hashes target duplicates and near-duplicates without retyping bodies.  
- Whitespace is irrelevant to *targeting* (you don’t re-emit the old line to find it).  
- Stale snapshot hashes **reject** instead of writing to the wrong lines; retry after refresh succeeds (T05).  
- Under this stress suite: no rejects, no wrong sites, 11/11 functional.

### Per-task matrix (functional OK?)

| Task | patch | str_replace | hash_anchor |
|------|:-----:|:-----------:|:-----------:|
| T01_happy | ✓ | ✓ | ✓ |
| T02_duplicate | ✓ | ✗ reject | ✓ |
| T03_whitespace | ✗ reject | ✗ wrong | ✓ |
| T04_tabs | ✗ reject | ✗ reject | ✓ |
| T05_stale | ✓ (retry) | ✓ (retry) | ✓ (retry) |
| T06_neardup | ✓ | ✗ reject | ✓ |
| T07_multihunk | ✓ | ✓ | ✓ |
| T08_insert | ✓ | ✓ | ✓ |
| T09_delete | ✓ | ✓ | ✓ |
| T10_replace_all | ✓ | ✗ reject | ✓ |
| T11_shortctx | ✗ wrong | ✗ reject | ✓ |

## How to tell reasoning failure from tool-interface failure

Use this triage before you blame the weights:

1. **Did the model name the right fix in prose or in a proposed hunk, but apply failed?** → interface / harness. (Our Codex probe did exactly this on T01: correct diff in chat, sandbox blocked write.)  
2. **Reject with “not found” / “matched N times” / “hunk failed” / “hash mismatch”?** → mechanical. Log the apply error class; don’t score it as “can’t code.”  
3. **Apply succeeded, tests failed, and the edit landed on a sibling symbol?** → wrong-location interface bug (short anchors, first-match). Especially dangerous because it looks like a logic error.  
4. **Apply succeeded at the right site, tests still fail with a bad algorithm?** → *then* it’s reasoning.

If your eval only checks final tests, (2) and (3) are mislabeled as model quality. Bölük’s Grok jump is what that mislabeling looks like at scale.

## Practical advice for harness authors

1. **Prefer hash-anchored edits when you control the read path.** Tag every read/grep line with a short content hash; require those anchors on edit. You buy stale-file safety and drop “reproduce the old text” tax.  
2. **If you stick with `str_replace`:** reject ambiguous matches (don’t silently first-match); support explicit `replace_all`; consider whitespace-normalized fallbacks *only* with a clear warning; never treat substring success as proof of intent (see T03).  
3. **If you stick with patch:** expect high reject rates on non-Codex-tuned models; fuzzy whitespace matching helps; still watch short-context wrong applies (T11). Patch is a *language* many models don’t speak reliably—Bölük measured ~50% patch failure on some strong models.  
4. **Always surface apply error taxonomy** in traces and benchmarks: `reject_ambiguous`, `reject_not_found`, `reject_stale_hash`, `reject_hunk_context`, `wrong_location`, `functional_fail`.  
5. **Retry policy:** one re-read + rebuild anchors on stale/hash mismatch is cheap and was enough for T05 across all three formats.  
6. **Don’t A/B models on a single edit dialect** and declare a winner. You’re partly ranking harness fit.

## Honest limits

- **Synthetic, N=11.** Directionally aligned with Bölük’s larger study; not a replacement for 180×16.  
- **Oracle→format, not live multi-model generation.** We stress *apply* given realistic malformed/minimal expressions of a known-good intent. Live models add “wrong intent” and “invalid syntax” on top.  
- **Codex arm incomplete:** auth worked; proposal was correct; sandbox read-only blocked end-to-end apply-in-agent. Documented in `results/codex_arm.json`.  
- **Language:** Node/JS only. Independent work (e.g. hashline vs replace across Python/TS/Rust) reports language-dependent gaps—don’t over-generalize.  
- **Hash length:** 2-hex-char fingerprints are collision-prone in huge files; production systems should use longer hashes or (line,hash) pairs with collision checks.

## Re-run

```bash
python3 runner.py
# → results/summary.json, results/details.csv, results/details.jsonl
```

Requires `python3`, `node`, and GNU `patch` (Python fallback exists).

## Takeaway

On this machine, with the intended repair held constant but stress inputs differing across interfaces, **hash-anchored apply went 11/11**, **patch 8/11**, **string-replace 5/11**. These counts describe this hand-crafted suite and do not establish a general ranking of interfaces.

So when your agent “can’t code,” ask one more question: **can’t code, or can’t point?**

Same AI. Different edit tool. Different autopsy.

---

*Sources: Can Bölük, [The Harness Problem](https://blog.can.ac/2026/02/12/the-harness-problem/) (2026-02-12); local run artifacts under `results/`.*
