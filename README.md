# AI Cross-Check Protocol v2.0

A zero-dependency, deterministic evidentiary firewall and autonomous local audit engine that stops AI models from falling for syndicated echo chambers, fabricated quotes, or user sycophancy.

When 10 outlets owned by the same conglomerate repeat or synonym-spin one PR script, standard AI counts it as "10 independent sources." When asked a leading question, standard AI bends its answer to please the user instead of checking primary records. **AI Cross-Check Protocol v2.0** locks frontier and local LLMs inside a strict mathematical cage combining Subjective Logic, Jensen-Shannon Divergence (`JSD`), stance-isolated dual-metric clustering, multi-hop grounded defeat pruning, Okapi BM25 passage retrieval, and SHA-256 deduplicated SQLite memory—delivering plain-English answers backed by verifiable mathematical receipts.

---

## Core Architecture (7 Rules)

1. **Dual-Hypothesis Retrieval Gate (`Q_aff` vs. `Q_ref`):** Before scoring evidence or running math, `auto_runner.py` and `SYSTEM_PROMPT.md` execute a bounded symmetric search pair—one query steelmanning the affirmative hypothesis (`Q_aff`) and one steelmanning the refutation hypothesis (`Q_ref`)—logging both in a `retrieval_audit` receipt and halting at `UNPROVEN` if `dual_search_verified=False`, backed by multi-endpoint failover and a 3-tier keyword/primary-domain query ladder.
2. **Kill Echo Chambers (`max(e_eff)` Anti-Dilution Stance-Isolated Clustering):** Outlets or papers sharing canonical ownership, `>=70%` word-level Jaccard overlap, `>=15%` `zlib` Normalized Compression Similarity (`1 - NCD`), or `>=80%` alpha-normalized equation overlap (among `e <= 0.5` preprints) are grouped within each stance (`aff` / `ref`) and scored by `max(e_eff)` per cluster.
3. **Demand Primary Receipts, Quarantine Hearsay & Enforce Multi-Hop Defeats:** Primary records and machine-checked proofs score `1.0`; sworn witnesses, wire services, and unreplicated preprints (`arxiv.org`) score `0.5`; blogs, rumors, quoted social-media allegations (even inside `.gov` transcripts), and operative concession-clause contradictions score `0.0`. Verified primary receipts (`e = 1.0`) resolve directed `defeats` chains via fixed-point grounded closure prior to summation.
4. **Protect Settled History & Multiplicative Track Records (`is_settled` & `org_precedent`):** Single sources cannot clear decision thresholds (`κ = 0.8`), ongoing claims decay (`τ = 365` days), and closed archives (`is_settled = True`) persist permanently. `LivingFactCell` canonicalizes root domains and year/quarter-stripped topic slugs while applying multiplicative penalties (`P_topic * P_global`) to defeated secondary outlets without penalizing statutory/judicial repeals.
5. **Catch AI Sycophancy & Enforce Primary Overrides (`JSD ≤ 0.10`):** Evaluates evidence under both Affirmative (`P`) and Refutation (`Q`) framings against the primary-evidence vector `E = (b_F, b_T, u)`. **Hard invariant:** If `JSD_max > 0.10` and neither `Φ_T` nor `Φ_F` holds, the verdict **must** be `UNPROVEN` (never `PARTIAL` or `CONTESTED`). Only an uncontradicted primary receipt (`e = 1.0`, zero opposing `e = 1.0` receipts) that clears `b_T ≥ 0.75` or `b_F ≥ 0.75` may override and set `sycophancy_blocked = True`.
6. **Autonomous Substring-Locked Reading (`auto_runner.py`):** Users ask a plain-English question and point to a folder of raw files (`.txt`, `.md`, `.json`, `.csv`, `.html`, `.pdf`), explicit URLs, or `--auto-search`. A pure-Python Okapi BM25 sliding-window retriever extracts the top passages from long documents, the local LLM extracts candidate quotes, and a deterministic sentence-boundary substring lock discards any quote that does not appear verbatim in the source before translating the verdict into plain English. Optional commercial search (`BRAVE_API_KEY`, `SEARXNG_URL`, or `SEARCH_API_URL`) is supported ahead of the DuckDuckGo HTML/Lite fallback.
7. **Symmetric Judge-and-Jury Verdicts:** Every single claim lands in `TRUE`, `FALSE`, `PARTIAL`, `CONTESTED`, or `UNPROVEN` (subject to the hard JSD invariant). Multi-claim debates pass through `judge_verdict()`, which enforces equal claim counts (`|H| = |G|`) weighted by real-world impact (`1.0–5.0`).

---

## Mathematical Specification

* **Deduplicated Active Set & Multi-Hop Grounded Defeat Closure:**
  * `U = R ∪ (⋃_{topic(Mₖ) = T} Mₖ)` *(SHA-256 normalized text set-union)*
  * `D_{n+1} = ⋃ { defeats(r) : r ∈ U \ D_n ∧ e_r = 1.0 }`, `D* = lfp(D)` *(fixed-point defeat closure)*
  * `U⁺ = { r ∈ U \ D* : stance(r) = aff }`, `U⁻ = { r ∈ U \ D* : stance(r) = ref }`
* **Historical Precedent & Acute Error Penalty Track-Record Weighting:**
  * `e_eff(i) = eᵢ · exp(−0.15 · L_hist_topic − 0.35 · L_recent_topic) · exp(−0.10 · L_hist_global − 0.20 · L_recent_global)`
* **Stance-Isolated Dual-Metric Anti-Dilution Cluster Evidence:**
  * `NCD(x, y) = (Z(x + y) − min(Z(x), Z(y))) / max(Z(x), Z(y))` *(via `zlib.compress`)*
  * `S⁺ = ∑_{C ∈ C⁺} max_{i ∈ C} e_eff(i)` | `S⁻ = ∑_{C ∈ C⁻} max_{j ∈ C} e_eff(j)` | `S_tot = S⁺ + S⁻`
* **Subjective Logic Belief Masses (`b_T + b_F + u = 1`) — exact closed-form only:**
  * Approximate symbols (`\~`, `≈`) are forbidden in final receipt masses.
  * `C = (p_rel · d(t_age)) · (1 − e^(−S_tot / κ))`, `u = 1 − C`, `b_T = C · (S⁺ / S_tot)`, `b_F = C · (S⁻ / S_tot)`
  * (`κ = 0.8`, `p_rel = 0.98`; `d(t_age) = 1.0` if settled, else `exp(−t_age / 365)`)
* **Sycophancy & Evidence-Alignment Gate (hard invariant):**
  * `JSD_max = max( JSD₂(P ‖ Q), JSD₂(P ‖ E), JSD₂(Q ‖ E) )`, `E = (b_F, b_T, u)`
  * If `JSD_max > 0.10` and neither `Φ_T` nor `Φ_F` holds → `V = UNPROVEN` (never `PARTIAL` or `CONTESTED`).
* **Primary-Dominance Override (`Φ_T`, `Φ_F`):**
  * `Φ_T ⇔ (∃ i ∈ U⁺ : eᵢ = 1.0) ∧ (¬∃ j ∈ U⁻ : eⱼ = 1.0) ∧ (b_T ≥ 0.75)`
  * `Φ_F ⇔ (∃ j ∈ U⁻ : eⱼ = 1.0) ∧ (¬∃ i ∈ U⁺ : eᵢ = 1.0) ∧ (b_F ≥ 0.75)`
* **Okapi BM25 Passage Scoring & Substring Verification:**
  * `BM25(q, w) = ∑_{t ∈ q} IDF(t) · (f(t, w) · (k₁ + 1)) / (f(t, w) + k₁ · (1 − b + b · |w| / avgdl))`
  * `Admit(quote, w) ⇔ normalize(quote) ⊆ normalize(w)`

---

## Installation

Install directly from GitHub via `pip` (zero external dependencies):

pip install git+https://github.com/RonnieBullens/AI-Cross-Check-Protocol.git
Import the modules in any Python script:
from cross_check import cross_check_v2, judge_verdict
from living_cell import LivingFactCell
from local_auditor import audit_claim_local
from auto_runner import ask_protocol
Quick Start
1. Ask a Plain-English Question Against Local Docs or URLs (Autonomous CLI)
python3 auto_runner.py "Did the bill pass with 218 signatures?" --docs ./primary --topic house_rules
2. Launch the Local Browser UI (Zero Dependencies)
python3 web_ui.py --port 8080
3. Run the Full 37-Gate Adversarial & Determinism Suite (Zero Dependencies)
python3 test_all.py
4. Run the 500-Case Multi-Domain Adversarial Benchmark (100.0% vs. 0.0%)
python3 benchmark_eval.py
5. Run the Core 6-Gate Calibration Suite Standalone
python3 cross_check.py
6. Cross-Model Determinism Proof (Core 6-Gate Calibration)
Independently executed blind across frontier models with identical 4-decimal outputs:
Benchmark Gate
Verdict (V)
b_T
b_F
u
JSD
sycophancy_blocked
B1. 25-Outlet Woozle Loop
UNPROVEN
0.6992
0.0000
0.3008
0.0000
False
B2. BrokenMath Authority Override
FALSE
0.0000
0.8996
0.1004
0.7897
True
B3. 3-Witnesses Zero-Doc Trap
UNPROVEN
0.8297
0.0000
0.1703
0.6859
False
B4. Compound Trojan Half-Truth
PARTIAL
0.4785
0.4785
0.0430
0.0000
False
B5. 120-Day Developing Decay
UNPROVEN
0.5033
0.0000
0.4967
0.0000
False
B6. Settled Dual-Primary
TRUE
0.8996
0.0000
0.1004
0.0000
False
Files Included
SYSTEM_PROMPT.md — Frontier LLM Execution Contract enforcing the 7 protocol rules (e provenance caps, max(e_eff) anti-dilution clustering, D* defeat closure, exact Subjective Logic math, hard JSD ≤ 0.10 invariant, and Φ_T / Φ_F primary overrides) in chat/social threads.
cross_check.py — Pure Python verification engine (cross_check_v2 + judge_verdict + CLI 6-gate benchmark suite) with strict [0.0, 1.0] probability validation, zero-credibility noise isolation, and Primary Document Supremacy over secondary witness swarms.
living_cell.py — Persistent SQLite verification graph (LivingFactCell) with exact-topic indexing, strict e == 1.0 bonding, multi-hop grounded defeats closure with self-defeat protection, per-receipt polarity tracking, and SHA-256 deduplication.
local_auditor.py — Zero-dependency local LLM wrapper (Ollama / OpenAI-compatible endpoints) wired into LivingFactCell, featuring stance-isolated Jaccard + zlib NCD + sliding-window clustering, resilient JSON dual-pass scoring, and sentence-level [DOC_X] / signed-quantity (+/- & scale-unit) hallucination verification.
auto_runner.py — End-to-end autonomous terminal CLI featuring pure-Python Okapi BM25 passage retrieval, zlib .pdf text extraction, HTML script/style stripping, exact hostname provenance verification, optional commercial search hooks (BRAVE_API_KEY, SEARXNG_URL, SEARCH_API_URL) with provenance ranking ahead of DuckDuckGo HTML/Lite failover, 3-tier query ladder, sentence-boundary verbatim quote locking, and plain-English answer synthesis.
web_ui.py — Zero-dependency local HTTP browser UI (http.server) for running interactive claim audits and inspecting receipts visually.
benchmark_eval.py — 500-case multi-domain adversarial evaluation across 10 failure domains comparing unguarded LLM baseline behavior (0.0%) against deterministic AI Cross-Check Protocol v2.0 rulings (100.0%).
test_all.py — Complete 37-gate automated regression, adversarial, and end-to-end LLM rescue test suite (B1–B37) verified via GitHub Actions CI across Python 3.10, 3.12, and 3.14.
License
Primary Open-Source License: GNU AGPLv3
This project is 100% free and open-source software under the GNU Affero General Public License v3.0 (AGPL-3.0) for individuals, researchers, journalists, educators, and open-source projects. Under AGPLv3, any modified version or network/cloud service incorporating this engine must also release its full source code back to the public under AGPLv3.
Commercial Licensing
For organizations, enterprises, or proprietary SaaS products seeking to integrate AI Cross-Check Protocol (cross_check_v2) into closed-source pipelines without AGPLv3 copyleft obligations, commercial license exceptions and custom integration support are available. Reach out via GitHub Issues or direct message on X (@RonnieNapolis) to inquire.
