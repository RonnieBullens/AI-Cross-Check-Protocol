"""
lean4_bridge.py — Zero-Dependency Lean 4 Formal Proof Bridge
Built under AI Cross-Check Protocol v2.0 (Rules 1, 3, & 5):
1. Strict Proof Hygiene: Blocks `sorry`, `admit`, and unauthorized `axiom` declarations
   before invoking the Lean 4 compiler so LLMs cannot fake formal proofs.
2. Machine-Checked Receipt Emission: Invokes `lean` via pure-Python subprocess (no shell=True)
   and emits an `e = 1.0` primary receipt ONLY on clean exit code 0.
3. Fail-Closed Abstention: If Lean 4 is unavailable or verification fails, emits `e = 0.0`
   so `cross_check_v2` halts safely at `UNPROVEN`.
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
    r"(?m)^\s*(?:axiom|opaque|constant)\b|\b(?:sorry|admit)\b"
)

def _strip_lean_comments(code):
    """Removes single-line `--` and nested `/- ... -/` Lean 4 comments before hygiene scanning."""
    no_block = re.sub(r"/-.*?-/", " ", code, flags=re.DOTALL)
    return re.sub(r"--[^\n]*", " ", no_block)

def check_lean_proof_hygiene(lean_code):
    """
    Verifies that a Lean 4 proof contains no `sorry`, `admit`, or custom `axiom` declarations.
    Returns (is_clean: bool, reason: str).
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

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="AI Cross-Check Protocol v2.0 Lean 4 Proof Bridge")
    ap.add_argument("--file", required=True, help="Path to .lean proof file")
    ap.add_argument("--claim", default="Formal theorem statement", help="Plain-English claim being audited")
    ap.add_argument("--stance", choices=["aff", "ref"], default="aff", help="Whether proof supports (aff) or refutes (ref) claim")
    ap.add_argument("--lean-bin", default="lean", help="Path to lean executable")
    args = ap.parse_args()

    code_text = pathlib.Path(args.file).read_text(encoding="utf-8")
    result = audit_formal_claim(
        claim=args.claim,
        lean_code=code_text,
        stance=args.stance,
        lean_bin=args.lean_bin,
    )
    print(json.dumps(result, indent=2))
