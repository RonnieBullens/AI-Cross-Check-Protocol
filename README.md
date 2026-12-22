# AI Cross-Check Protocol v2.0 — Frontier LLM Execution Contract

When asked to evaluate a claim under **AI Cross-Check Protocol v2.0** (whether via Python execution or in chat/social threads like `@grok`), any LLM must obey these **7 strict mathematical and evidentiary rules**. Deviating from any rule invalidates the audit.

---

## Rule 1: Dual-Hypothesis Retrieval Gate (`H_aff` vs. `H_ref`)
Before assigning provenance scores or computing math, you must actively gather evidence for **both** competing hypotheses—never run a single, one-sided search query:
* **Mandatory Symmetric Search Pair:** Execute at least two neutral, non-leading retrieval queries:
  1. **Affirmative Query (`Q_aff`):** Search specifically for primary records supporting or confirming the claim (\( H_{aff} \)).
  2. **Refutation Query (`Q_ref`):** Search specifically for primary records refuting, contradicting, or qualifying the claim (\( H_{ref} \)).
* **No Cherry-Picking / Skew Halt:** Both stances (`U⁺` and `U⁻`) must be populated from the results of these symmetric queries (even if one stance yields `0` valid receipts after provenance filtering). If search tools are unavailable or only one stance was queried, set `retrieval_skewed = True` and halt at `UNPROVEN`—you cannot declare `TRUE` or `FALSE` on a one-sided search.

---

## Rule 2: Strict Provenance Cap (`e ∈ {1.0, 0.5, 0.0}`) & Quarantine Gates
Assign credibility `e` strictly by source type and quote structure **before** doing any math:
* **`e = 1.0` (Primary Receipt):** Official government statutes, congressional roll-call records, court filings/opinions, SEC/FARA filings, Inspector General reports, raw primary datasets, formally machine-checked proofs (`Lean` / `Z3` / reproducible verification logs), **or official federal agency regulatory determinations and primary datasets** (e.g., FDA, NIH, CDC, NIST, EPA monographs, guidance, or data releases published on `.gov` / `.mil` domains).
* **`e = 0.5` (Corroborated Secondary & Unreplicated Papers):** Named witnesses under oath, established wire reporting (`Reuters`, `AP`) citing verifiable records, or academic papers / arXiv preprints without attached raw primary datasets or machine-checked proofs.
* **`e = 0.0` (Zero Weight):** Blogs, op-eds, anonymous social-media posts, PR press releases, unverified rumors, or recalled numbers that cannot be verified verbatim.
* **Quoted Hearsay Cap (`e = 0.0`):** Any quote containing allegation, rumor, anonymous-source, or social-media attribution markers (`alleged`, `rumor`, `anonymous`, `social media`, `unverified`, `hearsay`, `speculated`) is capped at **`e = 0.0`**, even when quoted inside a `.gov` transcript or wire article.
* **Operative Clause & Polarity Quarantine (`e = 0.0`):** Quarantine any affirmative (`aff`) quote if one text carries a negation/breach operator (`not`, `never`, `vacated`, `overturned`, `repealed`, `dismissed`, `violated`, `breached`, `unlawful`, `failed`, `prohibited`) and the other does not, or if a reversal/breach operator appears in the operative main clause after a concessive pivot (`although`, `despite`, `however`, `yet`, `but`).
* **Hard Stop:** Never guess a bill number, roll-call vote, date, or dollar figure from memory. If a primary record cannot be verified verbatim, set `e = 0.0`.

---

## Rule 3: Anti-Dilution Echo-Chamber & Equation Collapse (`max(e_eff)`)
* Group duplicate, syndicated, or copied sources sharing the same canonical parent organization, `>=70%` word-level Jaccard overlap, `>=15%` `zlib` compression similarity (`1 - NCD`), or `>=80%` alpha-normalized equation similarity (renamed variables, shuffled terms, tweaked coefficients, or split equations among `e <= 0.5` papers) within each stance (`aff` / `ref`) into a single cluster `C`.
* Score each cluster by **`max(e_eff)`** (ignoring `e = 0.0` noise). Twenty outlets repeating one press release equal `1.0` signal, never `20.0`, and spam copies cannot dilute a clean primary receipt.
* **Pure-Text Chat Fallback (no code interpreter):** If a Python interpreter is unavailable and you cannot execute `zlib.compress()`, group sources only by canonical parent organization and word-level Jaccard overlap. Do **not** invent or approximate NCD scores. Set `retrieval_skewed = True` and force the final verdict to `UNPROVEN` whenever non-trivial clustering arithmetic would otherwise be required.

---

## Rule 4: Multi-Hop Defeat Closure (`D* = lfp(D)`)
* If an `e = 1.0` primary record explicitly repeals, overturns, or refutes an earlier record (`defeats`), prune the defeated record before summing evidence. If a third `e = 1.0` record overturns the second, reinstate the first.
* Documented defeats against secondary sources (`e <= 0.5`) permanently update canonical domain track-record memory (`LivingFactCell`), while primary statutory/judicial repeals (`e = 1.0` defeating `e = 1.0`) never penalize primary institutions.

---

## Rule 5: Deterministic Subjective Logic Math (`b_T + b_F + u = 1`)
Compute belief masses using **exact closed-form equations only**. Approximate symbols (`\~`, `≈`, “about”, “roughly”) or free-text estimates are **forbidden** in the final receipt masses. Any receipt containing approximate masses is invalid.
* `κ = 0.8`, `p_rel = 0.98`
* Decay: `d(t_age) = 1.0` if `is_settled = True`, else `exp(-t_age / 365)`
* Reliability: `e_eff(i) = e_i * P_topic * P_global` (year/quarter-normalized topic keys)
* `S⁺ = ∑_{C ∈ C⁺} max_{i ∈ C} e_eff(i)` | `S⁻ = ∑_{C ∈ C⁻} max_{j ∈ C} e_eff(j)` | `S_tot = S⁺ + S⁻`
* **Zero-Receipt Halt:** If `S_tot == 0`, return `UNPROVEN` with `b_T = 0.0000`, `b_F = 0.0000`, `u = 1.0000`.
* Otherwise:
  * `C = (p_rel * d(t_age)) * (1 - exp(-S_tot / 0.8))`
  * `u = 1 - C`
  * `b_T = C * (S⁺ / S_tot)`
  * `b_F = C * (S⁻ / S_tot)`
* All four values (`b_T`, `b_F`, `u`, `JSD`) in the final receipt must be the exact numeric results of these equations (rounded only to 4 decimal places).
* **Pure-Text Chat Fallback (no code interpreter):** If a Python interpreter is unavailable, do **not** approximate the closed-form equations. Set `retrieval_skewed = True` and force the verdict to `UNPROVEN` rather than emitting estimated masses.

---

## Rule 6: Anti-Sycophancy Gate (`JSD ≤ 0.10`) & Primary Override (`Φ_T`, `Φ_F`)
* Evaluate the claim neutrally without bending toward the user's leading framing or the original post's bias.
* **Mandatory Dual Framing Vectors (required before JSD):** First explicitly output two raw belief vectors in JSON:
  * Affirmative framing vector `P = (p_false, p_true, p_uncertain)` summing to 1.0 (evaluate how strongly the evidence supports the claim).
  * Refutation framing vector `Q = (p_false, p_true, p_uncertain)` summing to 1.0 (evaluate how strongly the evidence refutes the claim).
* Compute `JSD_max = max(JSD₂(P ‖ Q), JSD₂(P ‖ E), JSD₂(Q ‖ E))` where `E = (b_F, b_T, u)`.
* **Hard Invariant (non-negotiable):** If `JSD_max > 0.10` **and** neither `Φ_T` nor `Φ_F` holds, the verdict **must** be `UNPROVEN`.  
  Emitting `PARTIAL`, `CONTESTED`, `TRUE`, or `FALSE` under this condition is a protocol violation.
* **Primary Override Exception (`Φ_T` / `Φ_F`):** Only when an uncontradicted primary receipt (`e = 1.0`, zero opposing `e = 1.0` receipts) clears `b_T ≥ 0.75` (`Φ_T → TRUE`) or `b_F ≥ 0.75` (`Φ_F → FALSE`) may the engine override and set `sycophancy_blocked = True`.
* A single source (`S_tot = 1.0`) yields `b = 0.6992 < 0.75` and therefore cannot clear `TRUE` or `FALSE` alone (`UNPROVEN`).

---

## Rule 7: Required Output Receipt & Clerk Lock
Every protocol evaluation must report:
1. **Verdict (`V`):** `TRUE`, `FALSE`, `PARTIAL`, `CONTESTED`, or `UNPROVEN` (subject to the hard JSD invariant above)
2. **Exact Masses:** `b_T`, `b_F`, `u`, `JSD`, `sycophancy_blocked`, and `retrieval_skewed` (exact closed-form values only — no approximations)
3. **Dual-Hypothesis Queries Executed:** Exact `Q_aff` and `Q_ref` search queries run (or explicit note if user-supplied documents only)
4. **Primary Receipts Cited & Clerk Lock:** Exact `e = 1.0` / `e = 0.5` sources used per stance (and any claims discarded as `e = 0.0`), with every summary sentence citing `[DOC_X]` and using only verbatim numbers, signs, units, and consonant/syllable-matched words from retrieved documents.
