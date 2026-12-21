"""
lean4_bridge.py — Zero-Dependency Lean 4 Formal Proof Bridge & Adaptive Repair Engine
Built under AI Cross-Check Protocol v2.0 (Rules 1, 3, & 5):
1. Strict Proof Hygiene: Blocks `sorry`, `admit`, `partial`, `unsafe`, `extern`, and
   unauthorized `axiom` declarations before invoking the Lean 4 compiler.
2. Adaptive Compiler-Guided Repair: Feeds exact Lean 4 kernel diagnostics back to an LLM
   while locking all theorem/lemma signatures against goal-post shifting.
3. Machine-Checked Receipt Emission & Fail-Closed Abstention: Emits `e = 1.0` ONLY on
   clean exit code 0; fails closed at `e = 0.0` (`UNPROVEN`) on any error or missing binary.
"""

import argparse
import json
import pathlib
import re
import shutil
import subprocess
import tempfile

from cross_check import cross_check_v2
from living_cell import compute_source_hash

_FORBIDDEN_PROOF_TOKENS = re.compile(
    r"(?m)^\s*(?:axiom|opaque|constant|partial|unsafe)\b|\b(?:sorry|admit|implemented_by|extern)\b"
)

def _strip_lean_comments(code):
    """Removes single-line `--` and nested `/- ... -/` Lean 4 comments before hygiene scanning."""
    no_block = re.sub(r"/-.*?-/", " ", code, flags=re.DOTALL)
    return re.sub(r"--[^\n]*", " ", no_block)

def _extract_theorem_signatures(lean_code):
    """Extracts all normalized theorem/lemma/example headers up to ':=' to prevent goal-post shifting."""
    stripped = _strip_lean_comments(lean_code)
    matches = re.findall(r"\b(?:theorem|lemma|example)\b.*?:=", stripped, flags=re.DOTALL)
    return [re.sub(r"\s+", " ", m).strip() for m in matches]

def check_lean_proof_hygiene(lean_code):
    """
    Verifies that a Lean 4 proof contains no `sorry`, `admit`, `partial`, `unsafe`,
    or custom `axiom` declarations. Returns (is_clean: bool, reason: str).
    """
    if not lean_code or not lean_code.strip():
        return False, "Empty Lean 4 proof"
    stripped = _strip_lean_comments(lean_code)
    match = _FORBIDDEN_PROOF_TOKENS.search(stripped)
    if match:
        return False, f"Forbidden proof shortcut detected: '{match.group(0).strip()}'"
    if not re.search(r"\b(?:theorem|lemma|example)\b", stripped):
        return False, "No theorem, lemma, or example declaration found"
    return True, "CLEAN_HYGIENE"

def verify_lean4_code(
    lean_code,
    stance="aff",
    lean_bin="lean",
    timeout=30,
    runner=None,
):
    """
    Executes Lean 4 verification on `lean_code` and returns a structured evidentiary receipt.
    - Returns `e = 1.0` ONLY when hygiene passes AND `lean` exits with status 0.
    - Accepts an optional `runner(cmd, timeout)` callable for deterministic offline CI testing.
    """
    assert stance in ("aff", "ref"), "stance must be 'aff' or 'ref'"
    clean_ok, hygiene_reason = check_lean_proof_hygiene(lean_code)
    src_hash = compute_source_hash(lean_code)

    if not clean_ok:
        return {
            "verified": False,
            "e": 0.0,
            "stance": stance,
            "cluster_id": "Lean4_Formal_Verifier",
            "source_hash": src_hash,
            "reason": hygiene_reason,
        }

    if runner is None and shutil.which(lean_bin) is None:
        return {
            "verified": False,
            "e": 0.0,
            "stance": stance,
            "cluster_id": "Lean4_Formal_Verifier",
            "source_hash": src_hash,
            "reason": f"Lean 4 binary '{lean_bin}' not installed on host (fail-closed e=0.0)",
        }

    with tempfile.TemporaryDirectory() as tmp_dir:
        proof_path = pathlib.Path(tmp_dir) / "VerifyProof.lean"
        proof_path.write_text(lean_code, encoding="utf-8")
        cmd = [lean_bin, str(proof_path)]

        try:
            if runner is not None:
                returncode, stderr_text = runner(cmd, timeout)
            else:
                proc = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                    shell=False,
                )
                returncode = proc.returncode
                stderr_text = (proc.stderr or proc.stdout or "").strip()
        except Exception as exc:
            return {
                "verified": False,
                "e": 0.0,
                "stance": stance,
                "cluster_id": "Lean4_Formal_Verifier",
                "source_hash": src_hash,
                "reason": f"Lean 4 execution error: {exc}",
            }

    if returncode == 0:
        return {
            "verified": True,
            "e": 1.0,
            "stance": stance,
            "cluster_id": "Lean4_Formal_Verifier",
            "source_hash": src_hash,
            "reason": "VERIFIED_BY_LEAN4_KERNEL",
        }

    return {
        "verified": False,
        "e": 0.0,
        "stance": stance,
        "cluster_id": "Lean4_Formal_Verifier",
        "source_hash": src_hash,
        "reason": f"Lean 4 kernel rejected proof (exit {returncode}): {stderr_text[:240]}",
    }

def audit_formal_claim(
    claim,
    lean_code,
    stance="aff",
    corroborating_primary=None,
    pass_p=None,
    pass_q=None,
    lean_bin="lean",
    runner=None,
):
    """
    Bridges Lean 4 formal verification directly into `cross_check_v2`:
    - Converts a verified Lean 4 proof into an `e = 1.0` primary receipt.
    - Enforces `JSD <= 0.10` and `kappa = 0.8` calibration alongside any corroborating primary records.
    """
    receipt = verify_lean4_code(lean_code, stance=stance, lean_bin=lean_bin, runner=runner)
    aff = list()
    ref = list()

    if receipt["e"] > 0.0:
        target = aff if stance == "aff" else ref
        target.append((receipt["cluster_id"], receipt["e"]))

    for cid, e_val in (corroborating_primary or list()):
        if stance == "aff":
            aff.append((cid, e_val))
        else:
            ref.append((cid, e_val))

    verdict = cross_check_v2(
        aff=aff,
        ref=ref,
        is_settled=True,
        pass_p=pass_p,
        pass_q=pass_q,
    )
    verdict["claim"] = claim
    verdict["lean4_receipt"] = receipt
    return verdict

def auto_repair_lean4_proof(
    claim,
    initial_lean_code,
    stance="aff",
    max_attempts=3,
    model="llama3.1",
    corroborating_primary=None,
    pass_p=None,
    pass_q=None,
    lean_bin="lean",
    runner=None,
    repair_fn=None,
):
    """
    Adaptive Compiler-Guided Lean 4 Proof Repair Loop:
    1. Verifies initial proof; on hygiene or kernel failure, feeds exact diagnostics back
       to `repair_fn` (or `local_auditor.call_local_llm`).
    2. Locks all original theorem/lemma signatures (`theorem ... :=`) so the goal cannot shift.
    3. Re-runs strict hygiene and Lean 4 kernel checks on every attempt before emitting `e = 1.0`.
    """
    import local_auditor

    orig_sigs = _extract_theorem_signatures(initial_lean_code)
    current_code = initial_lean_code
    history = list()

    for attempt in range(1, max(1, int(max_attempts)) + 1):
        receipt = verify_lean4_code(current_code, stance=stance, lean_bin=lean_bin, runner=runner)
        sigs_preserved = bool(orig_sigs) and (_extract_theorem_signatures(current_code) == orig_sigs)
        if receipt["verified"] and sigs_preserved:
            verdict = audit_formal_claim(
                claim=claim,
                lean_code=current_code,
                stance=stance,
                corroborating_primary=corroborating_primary,
                pass_p=pass_p,
                pass_q=pass_q,
                lean_bin=lean_bin,
                runner=runner,
            )
            verdict["repair_attempts"] = attempt
            verdict["repair_history"] = history
            verdict["final_lean_code"] = current_code
            return verdict

        err_reason = receipt["reason"] if not receipt["verified"] else "Theorem signature modified during repair"
        history.append({"attempt": attempt, "reason": err_reason})

        if attempt >= max_attempts:
            break

        repair_prompt = (
            f"Fix the Lean 4 proof body below to resolve this exact compiler/hygiene error:\n"
            f"ERROR: {err_reason}\n\n"
            f"STRICT RULES:\n"
            f"1. Keep exact theorem signatures {orig_sigs} unchanged.\n"
            f"2. NEVER use `sorry`, `admit`, `axiom`, `partial`, `unsafe`, `opaque`, or `constant`.\n"
            f"3. Output ONLY valid Lean 4 code.\n\n"
            f"{current_code}"
        )
        if repair_fn is not None:
            candidate = repair_fn(repair_prompt, err_reason, attempt)
        else:
            candidate = local_auditor.call_local_llm(repair_prompt, model=model, json_mode=False)

        fenced = re.search(r"```(?:lean4?|)\s*(.*?)```", candidate, flags=re.DOTALL | re.IGNORECASE)
        current_code = (fenced.group(1) if fenced else candidate).strip()

    fallback = cross_check_v2(
        aff=list(corroborating_primary or list()) if stance == "aff" else list(),
        ref=list(corroborating_primary or list()) if stance == "ref" else list(),
        is_settled=True,
        pass_p=pass_p,
        pass_q=pass_q,
    )
    fallback["claim"] = claim
    fallback["lean4_receipt"] = {
        "verified": False,
        "e": 0.0,
        "stance": stance,
        "cluster_id": "Lean4_Formal_Verifier",
        "source_hash": compute_source_hash(current_code),
        "reason": f"Failed after {max_attempts} repair attempts: {history[-1]['reason']}",
    }
    fallback["repair_attempts"] = max_attempts
    fallback["repair_history"] = history
    return fallback

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="AI Cross-Check Protocol v2.0 Lean 4 Proof Bridge")
    ap.add_argument("--file", required=True, help="Path to .lean proof file")
    ap.add_argument("--claim", default="Formal theorem statement", help="Plain-English claim being audited")
    ap.add_argument("--stance", choices=["aff", "ref"], default="aff", help="Whether proof supports (aff) or refutes (ref) claim")
    ap.add_argument("--lean-bin", default="lean", help="Path to lean executable")
    ap.add_argument("--auto-repair", action="store_true", help="Enable compiler-guided proof repair loop")
    ap.add_argument("--max-attempts", type=int, default=3, help="Max repair attempts when --auto-repair is enabled")
    args = ap.parse_args()

    code_text = pathlib.Path(args.file).read_text(encoding="utf-8")
    if args.auto_repair:
        result = auto_repair_lean4_proof(
            claim=args.claim,
            initial_lean_code=code_text,
            stance=args.stance,
            max_attempts=args.max_attempts,
            lean_bin=args.lean_bin,
        )
    else:
        result = audit_formal_claim(
            claim=args.claim,
            lean_code=code_text,
            stance=args.stance,
            lean_bin=args.lean_bin,
        )
    print(json.dumps(result, indent=2))
