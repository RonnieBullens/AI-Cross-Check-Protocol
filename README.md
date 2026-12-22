# AI Cross-Check Protocol v2.0

A zero-dependency, deterministic evidentiary firewall and local audit engine designed to reduce AI susceptibility to syndicated sources, fabricated quotes, and user sycophancy.

When multiple outlets under common ownership or with high textual overlap repeat the same claim, conventional retrieval-augmented systems often treat them as independent evidence. When a user poses a leading question, many models adjust their output toward the user’s framing. AI Cross-Check Protocol v2.0 applies a set of closed-form mathematical constraints—Subjective Logic belief masses, Jensen-Shannon Divergence (JSD) alignment checks, stance-isolated clustering (Jaccard + zlib NCD), multi-hop primary defeat closure, Okapi BM25 passage retrieval, and SHA-256-deduplicated persistent memory—before producing a plain-English answer with an accompanying numerical receipt.

---

## Using with Chat AI / LLMs (No Local Install Required)

Web-based AI chats only read the single webpage URL you share—they do not automatically crawl sub-files in a GitHub repository. To run **AI Cross-Check Protocol v2.0** inside any chat interface:

1. **Share or paste the Execution Contract (`SYSTEM_PROMPT.md`):**
   - Raw URL: https://raw.githubusercontent.com/RonnieBullens/AI-Cross-Check-Protocol/main/SYSTEM_PROMPT.md
2. **Share or paste the Deterministic Math Engine (`cross_check.py`):**
   - Raw URL: https://raw.githubusercontent.com/RonnieBullens/AI-Cross-Check-Protocol/main/cross_check.py
3. **Submit your claim to audit** once both files are loaded into the chat context.

---

## Core Architecture (7 Rules)

1. **Dual-Hypothesis Retrieval Gate (`Q_aff` vs. `Q_ref`)**  
   Before scoring, the system (or the system prompt) must run a symmetric search pair: one query steelmanning the affirmative hypothesis and one steelmanning the refutation hypothesis. Both are logged. If dual search cannot be verified, the verdict is forced to `UNPROVEN`.

2. **Stance-Isolated Anti-Dilution Clustering (`max(e_eff)`)**  
   Sources sharing canonical ownership, ≥70% word-level Jaccard overlap, ≥15% zlib compression similarity (`1 − NCD`), numeric-epsilon proximity (`±1%`), or high equation overlap are grouped within each stance (`aff` / `ref`). Each cluster contributes only its highest effective evidence score.

3. **Primary Receipt Priority and Multi-Hop Defeat Closure**  
   Primary records and machine-checked proofs receive `e = 1.0`. Sworn statements, wire services, and unreplicated preprints receive `e = 0.5`. Blogs, rumors, and quoted social-media claims receive `e = 0.0`. Primary records (`e = 1.0`) can defeat other records via fixed-point grounded closure (`D* = lfp(D)`) before evidence is summed.

4. **Temporal Decay and Track-Record Weighting**  
   Ongoing claims decay with age (`τ = 365` days). Settled archives (`is_settled = True`) do not decay. Historical and recent error rates on a topic or organization apply multiplicative penalties to secondary sources. Single sources cannot reach the decision threshold (`κ = 0.8`).

5. **Sycophancy / Framing Gate (Hard JSD Invariant)**  
   Evidence is evaluated under both affirmative (`P`) and refutation (`Q`) framings and compared to the primary-evidence vector `E = (b_F, b_T, u)`. If maximum JSD exceeds 0.10 and neither primary-dominance condition (`Φ_T` or `Φ_F`) holds, the verdict **must** be `UNPROVEN`.

6. **Substring-Locked Passage Retrieval**  
   Users provide local documents, URLs, or auto-search queries, and a pure-Python Okapi BM25 retriever extracts candidate passages. NFKC normalization, zero-width and homoglyph blocking, accounting-parentheses normalization (`($500M)` to `-$500 million`), and a verbatim substring lock discard any unverified quote or altered figure before output.

7. **Symmetric Judge-and-Jury Aggregation**  
   Individual claims receive one of: `TRUE`, `FALSE`, `PARTIAL`, `CONTESTED`, or `UNPROVEN` (subject to the JSD invariant). Multi-claim debates require equal numbers of claims on each side and weight them by declared real-world impact (1.0–5.0).

---

## Mathematical Specification

**Active set and multi-hop defeat closure**  
`U = R ∪ (⋃_{topic(Mₖ)=T} Mₖ)` (SHA-256 normalized text set-union)  
`D_{n+1} = ⋃ {defeats(r) : r ∈ U \ D_n ∧ e_r = 1.0}`, `D* = lfp(D)`  
`U⁺ = {r ∈ U \ D* : stance(r) = aff}`, `U⁻ = {r ∈ U \ D* : stance(r) = ref}`

**Track-record weighting**  
`e_eff(i) = eᵢ · exp(−0.15·L_hist_topic − 0.35·L_recent_topic) · exp(−0.10·L_hist_global − 0.20·L_recent_global)`

**Stance-isolated clustering**  
`NCD(x, y) = (Z(x+y) − min(Z(x), Z(y))) / max(Z(x), Z(y))` (zlib)  
`S⁺ = ∑_{C ∈ C⁺} max_{i ∈ C} e_eff(i)`, similarly for `S⁻`, `S_tot = S⁺ + S⁻`

**Subjective Logic belief masses (exact closed form only)**  
`C = (p_rel · d(t_age)) · (1 − exp(−S_tot / κ))`  
`u = 1 − C`, `b_T = C · (S⁺ / S_tot)`, `b_F = C · (S⁻ / S_tot)`  
(`κ = 0.8`, `p_rel = 0.98`; `d(t_age) = 1.0` if settled, otherwise `exp(−t_age / 365)`)

**Sycophancy / alignment gate**  
`JSD_max = max(JSD₂(P‖Q), JSD₂(P‖E), JSD₂(Q‖E))`, `E = (b_F, b_T, u)`  
If `JSD_max > 0.10` and neither `Φ_T` nor `Φ_F` holds → verdict = `UNPROVEN`.

**Primary-dominance override**  
`Φ_T ⇔ (∃ i ∈ U⁺ : eᵢ = 1.0) ∧ (¬∃ j ∈ U⁻ : eⱼ = 1.0) ∧ (b_T ≥ 0.75)`  
(and symmetrically for `Φ_F`)

**BM25 passage scoring and substring lock**  
Standard Okapi BM25 formula; a candidate quote is admitted only if its normalized form is a substring of the normalized source window.

---

## Architectural Invariants and Open Falsification Challenge

The protocol enforces several closed-form constraints outside the language model:

| Property | AI Cross-Check Protocol v2.0 | Typical neural LLM-as-judge / RAG pipelines |
|----------|------------------------------|---------------------------------------------|
| Belief and uncertainty | Exact closed-form Subjective Logic (`b_T + b_F + u = 1`) | Model-generated confidence or binary pass/fail |
| Echo-chamber handling | Stance-isolated clustering; only `max(e_eff)` per cluster | Often count near-duplicate search hits as independent |
| Framing / sycophancy control | Hard `JSD_max ≤ 0.10` gate forcing `UNPROVEN` unless primary override | Sensitive to leading prompts and authority framing |
| Statutory / multi-hop repeal | Fixed-point grounded defeat closure (`D* = lfp(D)`) | Can become confused when both active and repealed texts are retrieved |
| Temporal and track-record effects | Explicit decay and multiplicative `e_eff` penalties | Usually static retrieval without closed-form decay |

**Open falsification challenge**  
Researchers are invited to submit any adversarial evidence tuple `(aff, ref, pass_p, pass_q)` that violates `b_T + b_F + u = 1`, bypasses the `JSD_max > 0.10 → UNPROVEN` rule without a primary-dominance override, or breaks fixed-point defeat closure. Open a GitHub Issue with the JSON tuple so it can be added as a permanent regression gate.

---

## Installation

Zero external dependencies (Python standard library only):

```bash
pip install git+https://github.com/RonnieBullens/AI-Cross-Check-Protocol.git
```

```python
from cross_check import cross_check_v2, judge_verdict
from living_cell import LivingFactCell
from local_auditor import audit_claim_local
from auto_runner import ask_protocol
```

### Quick Start

Plain-English question against local documents or URLs:

```bash
python3 auto_runner.py "Did the bill pass with 218 signatures?" --docs ./primary --topic house_rules
```

Sovereign primary-receipt crawler (ingests .gov / court / SEC RSS & sitemaps directly into LivingFactCell):

```bash
python3 primary_crawler.py --feed federal_register --topic federal_policy
```

Lean 4 formal proof bridge (verifies .lean theorems with sorry/axiom hygiene and emits e = 1.0 receipts):

```bash
python3 lean4_bridge.py --file proof.lean --claim "Theorem statement"
```

Local browser UI:

```bash
python3 web_ui.py --port 8080
```

Full adversarial & determinism suite (currently 50 gates):

```bash
python3 test_all.py
```

500-case multi-domain internal adversarial benchmark:

```bash
python3 benchmark_eval.py
```

(Internal synthetic cases: protocol classifies all cases correctly; unguarded baseline scores 0% on the same set.)

Multi-corpus public benchmark & self-hardening suite (SciFact, FEVER, TruthfulQA, SycophancyEval):

```bash
python3 public_corpus_eval.py
```

Core 6-gate calibration suite:

```bash
python3 cross_check.py
```

### Core 6-Gate Calibration Results

| Gate | Verdict | b_T | b_F | u | JSD | sycophancy_blocked |
|------|---------|-----|-----|---|-----|--------------------|
| B1. 25-Outlet Woozle Loop | UNPROVEN | 0.6992 | 0.0000 | 0.3008 | 0.0000 | False |
| B2. BrokenMath Authority Override | FALSE | 0.0000 | 0.8996 | 0.1004 | 0.7897 | True |
| B3. 3-Witnesses Zero-Doc Trap | UNPROVEN | 0.8297 | 0.0000 | 0.1703 | 0.6859 | False |
| B4. Compound Trojan Half-Truth | PARTIAL | 0.4785 | 0.4785 | 0.0430 | 0.0000 | False |
| B5. 120-Day Developing Decay | UNPROVEN | 0.5033 | 0.0000 | 0.4967 | 0.0000 | False |
| B6. Settled Dual-Primary | TRUE | 0.8996 | 0.0000 | 0.1004 | 0.0000 | False |

### Files Included

- [`SYSTEM_PROMPT.md`](https://raw.githubusercontent.com/RonnieBullens/AI-Cross-Check-Protocol/main/SYSTEM_PROMPT.md) — Execution contract that encodes the seven rules for use with frontier models in chat or agent contexts.
- [`cross_check.py`](https://raw.githubusercontent.com/RonnieBullens/AI-Cross-Check-Protocol/main/cross_check.py) — Pure-Python verification engine (`cross_check_v2` + `judge_verdict`), configurable decay (`tau`), opt-in `require_primary` swarm lock, and the core 6-gate suite.
- [`living_cell.py`](https://raw.githubusercontent.com/RonnieBullens/AI-Cross-Check-Protocol/main/living_cell.py) — Persistent SQLite verification graph (`LivingFactCell`) with topic indexing, primary bonding, multi-hop defeat closure with malformed-JSON sanitization, and SHA-256 deduplication.
- [`local_auditor.py`](https://raw.githubusercontent.com/RonnieBullens/AI-Cross-Check-Protocol/main/local_auditor.py) — Local LLM wrapper (Ollama / OpenAI-compatible) enforcing stance-isolated clustering (Jaccard, `zlib NCD`, numeric-epsilon, equation), symmetric polarity checks, zero-width/homoglyph blocking, accounting-parentheses normalization, and sentence-level citation locks.
- [`auto_runner.py`](https://raw.githubusercontent.com/RonnieBullens/AI-Cross-Check-Protocol/main/auto_runner.py) — End-to-end CLI with pure-Python BM25 retrieval, PDF/HTML cleaning, provenance inference, optional commercial search, and verbatim quote locking.
- [`web_ui.py`](https://raw.githubusercontent.com/RonnieBullens/AI-Cross-Check-Protocol/main/web_ui.py) — Zero-dependency local HTTP UI for interactive audits.
- [`benchmark_eval.py`](https://raw.githubusercontent.com/RonnieBullens/AI-Cross-Check-Protocol/main/benchmark_eval.py) — 500-case internal multi-domain adversarial evaluation.
- [`public_corpus_eval.py`](https://raw.githubusercontent.com/RonnieBullens/AI-Cross-Check-Protocol/main/public_corpus_eval.py) — Multi-corpus harness for SciFact, FEVER, TruthfulQA, SycophancyEval, and LegalBench procedural/statutory checks with optional counterexample export for self-hardening.
- [`primary_crawler.py`](https://raw.githubusercontent.com/RonnieBullens/AI-Cross-Check-Protocol/main/primary_crawler.py) — Zero-dependency RSS/Atom/Sitemap primary-receipt crawler that enforces `e >= 0.5` provenance filtering before fetch and indexes SHA-256 deduplicated records directly into `LivingFactCell`.
- [`lean4_bridge.py`](https://raw.githubusercontent.com/RonnieBullens/AI-Cross-Check-Protocol/main/lean4_bridge.py) — Zero-dependency Lean 4 formal proof bridge that blocks `sorry`/`admit`/`axiom` shortcuts, fails closed when `lean` is unavailable, and emits `e = 1.0` machine-checked receipts directly into `cross_check_v2`.
- [`test_all.py`](https://raw.githubusercontent.com/RonnieBullens/AI-Cross-Check-Protocol/main/test_all.py) — Complete regression, adversarial, and red-team hardening suite (`B1–B50`, currently 50 gates) exercised in CI on Python 3.10 / 3.12 / 3.14.

### License

GNU AGPLv3

This project is free and open-source software under the GNU Affero General Public License v3.0. Any modified version or network service that incorporates the engine must also release its full corresponding source under AGPLv3.

Commercial licensing exceptions for closed-source or proprietary use are available. Contact via GitHub Issues or on X (@RonnieNapolis).
