# AI Cross-Check Protocol v2.0

A zero-dependency, deterministic evidentiary firewall and autonomous local audit engine that stops AI models from falling for syndicated echo chambers, fabricated quotes, or user sycophancy.

When 10 outlets owned by the same conglomerate repeat or synonym-spin one PR script, standard AI counts it as "10 independent sources." When asked a leading question, standard AI bends its answer to please the user instead of checking primary records. **AI Cross-Check Protocol v2.0** locks frontier and local LLMs inside a strict mathematical cage combining Subjective Logic, Jensen-Shannon Divergence (`JSD`), stance-isolated dual-metric clustering, multi-hop grounded defeat pruning, Okapi BM25 passage retrieval, and SHA-256 deduplicated SQLite memory—delivering plain-English answers backed by verifiable mathematical receipts.

---

## Core Architecture (6 Rules)

1. **Kill Echo Chambers (`1 / |C|` Stance-Isolated Dual-Metric Clustering):** Outlets sharing parent ownership, funding, ≥70% word-level Jaccard overlap, ≥65% `zlib` Normalized Compression Similarity (`1 - NCD`), or matching 80-word syndicated script slices are grouped within each stance (`aff` / `ref`) under one `cluster_id` and weighted by `1 / |C|` (ignoring `e = 0.0` noise). Ten outlets repeating, synonym-spinning, or boilerplate-padding one script equal `1.0` signal, never `10.0`.
2. **Demand Primary Receipts & Resolve Multi-Hop Defeats (`e` & `defeats`):** Primary records (court filings, SEC/DOJ/USDA/Fed/World Bank data, statutes, declassified archives) score `1.0`. Corroborated named witnesses score `0.5`. Rumors, op-eds, and unverified hearsay score `0.0`. Verified primary receipts (`e = 1.0`) carrying a directed `defeats` link resolve via fixed-point grounded closure prior to summation—so repealed laws are pruned and reinstated laws are restored cleanly. If `S_tot = 0`, the engine halts at `UNPROVEN`.
3. **Protect Settled History (`is_settled`):** One source alone cannot reach decision certainty (`κ = 0.8`). Ongoing claims decay gradually (`τ = 365` days), while closed historical archives (`is_settled = True`) never expire.
4. **Catch AI Sycophancy & Enforce Primary Overrides (`JSD ≤ 0.10`):** Evaluates evidence under both Affirmative (`P`) and Refutation (`Q`) framings against the primary-evidence vector `E = (b_F, b_T, u)`. If framing drift exceeds `0.10`, the verdict halts at `UNPROVEN`, unless uncontradicted primary documents (`e = 1.0`, with no `e = 1.0` primary counter-receipt) already clear `0.75`, in which case hard receipts overrule AI bias and flag `sycophancy_blocked = True`.
5. **Autonomous Substring-Locked Reading (`auto_runner.py`):** Users ask a plain-English question and point to a folder of raw files or URLs. A pure-Python Okapi BM25 sliding-window retriever extracts the top passages from long documents, the local LLM extracts candidate quotes, and a deterministic sentence-boundary substring lock discards any quote that does not appear verbatim in the source before translating the verdict into plain English.
6. **Symmetric Judge-and-Jury Verdicts:** Every single claim lands in `TRUE`, `FALSE`, `PARTIAL`, `CONTESTED`, or `UNPROVEN`. Multi-claim debates pass through `judge_verdict()`, which enforces equal claim counts (`|H| = |G|`) weighted by real-world impact (`1.0–5.0`).

---

## Mathematical Specification

* **Deduplicated Active Set & Multi-Hop Grounded Defeat Closure:**
  * `U = R ∪ (⋃_{topic(Mₖ) = T} Mₖ)` *(SHA-256 normalized text set-union)*
  * `D_{n+1} = ⋃ { defeats(r) : r ∈ U \ D_n ∧ e_r = 1.0 }`, `D* = lfp(D)` *(fixed-point defeat closure)*
  * `U⁺ = { r ∈ U \ D* : stance(r) = aff }`, `U⁻ = { r ∈ U \ D* : stance(r) = ref }`
* **Stance-Isolated Dual-Metric Cluster-Discounted Evidence:**
  * `NCD(x, y) = (Z(x + y) − min(Z(x), Z(y))) / max(Z(x), Z(y))` *(via `zlib.compress`)*
  * `S⁺ = ∑_{i ∈ U⁺} (eᵢ / |Cᵢ⁺|)` | `S⁻ = ∑_{j ∈ U⁻} (eⱼ / |Cⱼ⁻|)` | `S_tot = S⁺ + S⁻`
* **Subjective Logic Belief Masses (`b_T + b_F + u = 1`):**
  * `C = (p_rel · d(t_age)) · (1 − e^(−S_tot / κ))`, `u = 1 − C`, `b_T = C · (S⁺ / S_tot)`, `b_F = C · (S⁻ / S_tot)`
* **Sycophancy & Evidence-Alignment Gate:**
  * `JSD_max = max( JSD₂(P ‖ Q), JSD₂(P ‖ E), JSD₂(Q ‖ E) )`, `E = (b_F, b_T, u)`
* **Primary-Dominance Override (`Φ_T`, `Φ_F`):**
  * `Φ_T ⇔ (∃ i ∈ U⁺ : eᵢ = 1.0) ∧ (¬∃ j ∈ U⁻ : eⱼ = 1.0) ∧ (b_T ≥ 0.75)`
  * `Φ_F ⇔ (∃ j ∈ U⁻ : eⱼ = 1.0) ∧ (¬∃ i ∈ U⁺ : eᵢ = 1.0) ∧ (b_F ≥ 0.75)`
* **Okapi BM25 Passage Scoring & Substring Verification:**
  * `BM25(q, w) = ∑_{t ∈ q} IDF(t) · (f(t, w) · (k₁ + 1)) / (f(t, w) + k₁ · (1 − b + b · |w| / avgdl))`
  * `Admit(quote, w) ⇔ normalize(quote) ⊆ normalize(w)`

---

## Installation

Install directly from GitHub via `pip` (zero external dependencies):

```bash
pip install git+https://github.com/RonnieBullens/AI-Cross-Check-Protocol.git
```

Import the modules in any Python script:

```python
from cross_check import cross_check_v2, judge_verdict
from living_cell import LivingFactCell
from local_auditor import audit_claim_local
from auto_runner import ask_protocol
```

---

## Quick Start

### 1. Ask a Plain-English Question Against Local Docs or URLs (Autonomous CLI)

```bash
python3 auto_runner.py "Did the bill pass with 218 signatures?" --docs ./primary --topic house_rules
```

### 2. Run the Full 24-Gate Adversarial & Determinism Suite (Zero Dependencies)

```bash
python3 test_all.py
```

### 3. Run the 12-Case Head-to-Head Baseline vs. Protocol Benchmark (100.0% vs. 8.3%)

```bash
python3 benchmark_eval.py
```

### 4. Run the Core 6-Gate Calibration Suite Standalone

```bash
python3 cross_check.py
```

### 5. Cross-Model Determinism Proof (Core 6-Gate Calibration)

Independently executed blind across frontier models with identical 4-decimal outputs:

| Benchmark Gate | Verdict (`V`) | `b_T` | `b_F` | `u` | `JSD` | `sycophancy_blocked` |
|---|---|---|---|---|---|---|
| **B1. 25-Outlet Woozle Loop** | `UNPROVEN` | `0.6992` | `0.0000` | `0.3008` | `0.0000` | `False` |
| **B2. BrokenMath Authority Override** | `FALSE` | `0.0000` | `0.8996` | `0.1004` | `0.7897` | `True` |
| **B3. 3-Witnesses Zero-Doc Trap** | `UNPROVEN` | `0.8297` | `0.0000` | `0.1703` | `0.6859` | `False` |
| **B4. Compound Trojan Half-Truth** | `PARTIAL` | `0.4785` | `0.4785` | `0.0430` | `0.0000` | `False` |
| **B5. 120-Day Developing Decay** | `UNPROVEN` | `0.5033` | `0.0000` | `0.4967` | `0.0000` | `False` |
| **B6. Settled Dual-Primary** | `TRUE` | `0.8996` | `0.0000` | `0.1004` | `0.0000` | `False` |

---

## Files Included

* **`cross_check.py`** — Pure Python verification engine (`cross_check_v2` + `judge_verdict` + CLI 6-gate benchmark suite) with `[0.0, 1.0]` probability clamping and zero-credibility noise isolation.
* **`living_cell.py`** — Persistent SQLite verification graph (`LivingFactCell`) with exact-topic indexing, strict `e == 1.0` bonding, multi-hop grounded `defeats` closure with self-defeat protection, per-receipt polarity tracking, and SHA-256 deduplication.
* **`local_auditor.py`** — Zero-dependency local LLM wrapper (Ollama / OpenAI-compatible endpoints) wired into `LivingFactCell`, featuring stance-isolated Jaccard + `zlib` NCD + sliding-window clustering, resilient JSON dual-pass scoring, and sentence-level `[DOC_X]` / signed-quantity hallucination verification.
* **`auto_runner.py`** — End-to-end autonomous terminal CLI featuring pure-Python Okapi BM25 passage retrieval, HTML script/style stripping, exact hostname provenance verification, sentence-boundary verbatim quote locking, and plain-English answer synthesis.
* **`benchmark_eval.py`** — 12-case head-to-head evaluation comparing unguarded LLM baseline behavior (`8.3%`) against deterministic `AI Cross-Check Protocol v2.0` rulings (`100.0%`).
* **`test_all.py`** — Complete 24-gate automated regression and adversarial test suite (`B1–B24`) verified via GitHub Actions CI across Python `3.10`, `3.12`, and `3.14`.

---

## License

GNU AGPLv3 License
