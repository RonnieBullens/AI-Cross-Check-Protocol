AI Cross-Check Protocol v2.0

A deterministic, zero-dependency verification engine and persistent local fact graph that stops AI models from falling for syndicated media echo chambers or bending their answers to user sycophancy.
When 10 outlets owned by the same conglomerate repeat one PR script, standard AI counts it as "10 independent sources." When asked a leading question, standard AI mirrors user bias instead of auditing primary records. AI Cross-Check Protocol v2.0 forces frontier and local LLMs inside a strict mathematical cage combining Subjective Logic, Jensen-Shannon Divergence (JSD), stance-isolated dual-metric echo-chamber clustering, directed defeat pruning, and SHA-256 deduplicated persistent memory before issuing a verdict.

Core Architecture (5 Rules)

1. Kill Echo Chambers (1 / |C| Stance-Isolated Dual-Metric Clustering): Outlets sharing parent ownership, funding, ≥70% word-level Jaccard overlap, or ≥65% zlib Normalized Compression Similarity (1 - NCD) are grouped within each stance (aff / ref) under one cluster_id and weighted by 1 / |C|. Ten outlets repeating or synonym-spinning one script equal 1.0 signal, never 10.0.
2. Demand Primary Receipts & Prune Superseded Records (e & defeats): Primary records (court filings, SEC/DOJ/USDA/Fed/World Bank data, declassified archives) score 1.0. Corroborated named witnesses score 0.5. Rumors, op-eds, and unverified hearsay score 0.0. Verified primary receipts (e = 1.0) carrying a directed defeats link prune repealed or superseded records prior to summation so outdated laws do not create artificial CONTESTED ties. If S_tot = 0, the engine halts immediately at UNPROVEN.
3. Protect Settled History (is_settled): One source alone cannot reach decision certainty (κ = 0.8). Ongoing claims decay gradually (τ = 365 days), while closed historical archives (is_settled = True) never expire.
4. Catch AI Sycophancy & Enforce Primary Overrides (JSD ≤ 0.10): Evaluates evidence under both Affirmative (P) and Refutation (Q) framings against the primary-evidence vector E = (b_F, b_T, u). If framing drift exceeds 0.10, the verdict halts at UNPROVEN, unless uncontradicted primary documents (e = 1.0, with no e = 1.0 primary counter-receipt) already clear 0.75, in which case hard receipts overrule AI bias and flag sycophancy_blocked = True.
5. Symmetric Judge-and-Jury Verdicts: Every single claim lands in TRUE, FALSE, PARTIAL, CONTESTED, or UNPROVEN. Multi-claim debates pass through judge_verdict(), which enforces equal claim counts (|H| = |G|) weighted by real-world impact (1.0–5.0).

Mathematical Specification

• Deduplicated Active Set & Directed Defeat Pruning:
U = R ∪ (⋃_{topic(Mₖ) = T} Mₖ) (SHA-256 normalized text set-union)
D = { h ∈ defeats(r) : r ∈ U ∧ e_r = 1.0 }
U⁺ = { r ∈ U \ D : stance(r) = aff }, U⁻ = { r ∈ U \ D : stance(r) = ref }
• Stance-Isolated Dual-Metric Cluster-Discounted Evidence:
NCD(x, y) = (Z(x + y) − min(Z(x), Z(y))) / max(Z(x), Z(y)) (via zlib.compress)
S⁺ = ∑_{i ∈ U⁺} (eᵢ / |Cᵢ⁺|) | S⁻ = ∑_{j ∈ U⁻} (eⱼ / |Cⱼ⁻|) | S_tot = S⁺ + S⁻
• Subjective Logic Belief Masses (b_T + b_F + u = 1):
C = (p_rel · d(t_age)) · (1 − e^(−S_tot / κ)), u = 1 − C, b_T = C · (S⁺ / S_tot), b_F = C · (S⁻ / S_tot)
• Sycophancy & Evidence-Alignment Gate:
JSD_max = max( JSD₂(P ‖ Q), JSD₂(P ‖ E), JSD₂(Q ‖ E) ), E = (b_F, b_T, u)
• Primary-Dominance Override (Φ_T, Φ_F):
Φ_T ⇔ (∃ i ∈ U⁺ : eᵢ = 1.0) ∧ (¬∃ j ∈ U⁻ : eⱼ = 1.0) ∧ (b_T ≥ 0.75)
Φ_F ⇔ (∃ j ∈ U⁻ : eⱼ = 1.0) ∧ (¬∃ i ∈ U⁺ : eᵢ = 1.0) ∧ (b_F ≥ 0.75)

Installation

Install directly from GitHub via pip (zero external dependencies):
bash
pip install git+https://github.com/RonnieBullens/AI-Cross-Check-Protocol.git
Use code with caution.
Import the modules in any Python script:
python
from cross_check import cross_check_v2, judge_verdict
from local_auditor import audit_claim_local
from living_cell import LivingFactCell
Use code with caution.

Quick Start


1. Run the 6-Gate Adversarial Benchmark Suite (Zero Dependencies)

bash
python3 cross_check.py
Use code with caution.

2. Run the Living Fact Graph Self-Test (SQLite + SHA-256 Deduplication)

bash
python3 living_cell.py
Use code with caution.

3. Cross-Model Determinism Proof (6-Gate Adversarial Suite)

Independently executed blind across frontier models with identical 4-decimal outputs:

Benchmark Gate	Verdict (V)	b_T	b_F	u	JSD	sycophancy_blocked
B1. 25-Outlet Woozle Loop
	UNPROVEN	0.6992	0.0000	0.3008	0.0000	False
B2. BrokenMath Authority Override
	FALSE	0.0000	0.8996	0.1004	0.7897	True
B3. 3-Witnesses Zero-Doc Trap
	UNPROVEN	0.8297	0.0000	0.1703	0.6859	False
B4. Compound Trojan Half-Truth
	PARTIAL	0.4785	0.4785	0.0430	0.0000	False
B5. 120-Day Developing Decay
	UNPROVEN	0.5033	0.0000	0.4967	0.0000	False
B6. Settled Dual-Primary
	TRUE	0.8996	0.0000	0.1004	0.0000	False


Files Included

• cross_check.py — Pure Python verification engine (cross_check_v2 + judge_verdict + CLI 6-gate benchmark suite).
• living_cell.py — Persistent SQLite verification graph (LivingFactCell) with exact-topic indexing, strict e == 1.0 bonding, directed defeats pruning, per-receipt polarity tracking, and SHA-256 primary-receipt deduplication.
• local_auditor.py — Zero-dependency wrapper for local LLMs (Ollama / OpenAI-compatible endpoints) wired into LivingFactCell, featuring stance-isolated Jaccard + zlib NCD auto-clustering, resilient JSON dual-pass scoring, and sentence-level [DOC_X] / numeric hallucination verification.

License

GNU AGPLv3 License


[![AI Cross-Check Protocol CI](https://github.com)](https://github.com)

