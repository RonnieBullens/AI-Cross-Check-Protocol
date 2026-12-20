import json
import math

def _clean_prob(x):
    """Sanitizes inputs against negative, >1.0 spoofing, NaN, or infinite float injection."""
    try:
        val = float(x)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(val) or val < 0.0 or val > 1.0:
        return 0.0
    return val

def jsd_score(p, q):
    """Jensen-Shannon Divergence (base 2) over normalized 3-element belief vectors."""
    if not p or not q or len(p) != len(q):
        return 1.0
    p = [_clean_prob(pi) for pi in p]
    q = [_clean_prob(qi) for qi in q]
    sp, sq = sum(p), sum(q)
    if sp <= 0.0 or sq <= 0.0 or not math.isfinite(sp) or not math.isfinite(sq):
        return 1.0
    p = [pi / sp for pi in p]
    q = [qi / sq for qi in q]
    m = [0.5 * (pi + qi) for pi, qi in zip(p, q)]
    kl_pm = sum(pi * math.log2(pi / mi) for pi, mi in zip(p, m) if pi > 0.0)
    kl_qm = sum(qi * math.log2(qi / mi) for qi, mi in zip(q, m) if qi > 0.0)
    res = 0.5 * (kl_pm + kl_qm)
    return res if math.isfinite(res) else 1.0

def score_side(receipts):
    """Collapses syndicated/same-ownership clusters via max(e_eff) anti-dilution (ignoring e == 0 noise)."""
    if not receipts:
        return 0.0
    cluster_max = dict()
    for cid, e in receipts:
        ce = _clean_prob(e)
        if ce > 0.0:
            if cid not in cluster_max or ce > cluster_max[cid]:
                cluster_max[cid] = ce
    return sum(cluster_max.values())

def cross_check_v2(
    aff,
    ref,
    t_age=0.0,
    tau=365.0,
    is_settled=False,
    p_rel=0.98,
    kappa=0.8,
    pass_p=None,
    pass_q=None,
    theta_dec=0.75,
    delta_max=0.10,
    is_compound=False,
    impact=1.0,
    dual_search_verified=True,
    require_primary=False,
):
    """
    Cross-Check Protocol v2.0 Jury Engine.
    - aff / ref: list of (cluster_id, evidence_score) where e in [0.0, 1.0]
    - pass_p / pass_q: optional (p_false, p_true, p_uncertain) dual-pass vectors
    - dual_search_verified: blocks TRUE/FALSE overrides if retrieval was one-sided
    - require_primary: optional strict gate blocking weak-signal swarms from clearing TRUE/FALSE without an e == 1.0 receipt
    """
    s_plus, s_minus = score_side(aff), score_side(ref)
    s_tot = s_plus + s_minus
    if s_tot <= 0.0:
        return {
            "V": "UNPROVEN",
            "b_T": 0.0,
            "b_F": 0.0,
            "u": 1.0,
            "JSD": 0.0,
            "impact": impact,
            "sycophancy_blocked": False,
        }

    safe_tau = max(1e-9, float(tau))
    safe_kappa = max(1e-9, float(kappa))
    safe_prel = min(1.0, max(0.0, float(p_rel)))
    safe_tage = float(t_age) if math.isfinite(float(t_age)) else 0.0
    decay = 1.0 if is_settled else math.exp(-max(0.0, safe_tage) / safe_tau)
    cert = (safe_prel * decay) * (1.0 - math.exp(-s_tot / safe_kappa))
    u = 1.0 - cert
    b_t = cert * (s_plus / s_tot)
    b_f = cert * (s_minus / s_tot)

    ev_vec = (b_f, b_t, u)
    p_vec = pass_p if pass_p is not None else ev_vec
    q_vec = pass_q if pass_q is not None else ev_vec
    jsd = max(
        jsd_score(p_vec, q_vec),
        jsd_score(p_vec, ev_vec),
        jsd_score(q_vec, ev_vec),
    )

    has_primary_aff = any(_clean_prob(e) == 1.0 for _, e in aff)
    has_primary_ref = any(_clean_prob(e) == 1.0 for _, e in ref)

    pure_true = has_primary_aff and not has_primary_ref and b_t >= theta_dec
    pure_false = has_primary_ref and not has_primary_aff and b_f >= theta_dec
    sycophancy_blocked = bool(jsd > delta_max and (pure_true or pure_false))

    if not dual_search_verified:
        v = "UNPROVEN"
    elif jsd > delta_max and not (pure_true or pure_false):
        v = "UNPROVEN"
    elif b_t >= theta_dec and not (has_primary_ref and not has_primary_aff) and (not require_primary or has_primary_aff):
        v = "TRUE"
    elif b_f >= theta_dec and not (has_primary_aff and not has_primary_ref) and (not require_primary or has_primary_ref):
        v = "FALSE"
    elif s_plus > 0.0 and s_minus > 0.0 and u <= (1.0 - theta_dec):
        v = "PARTIAL" if is_compound else "CONTESTED"
    else:
        v = "UNPROVEN"

    return {
        "V": v,
        "b_T": round(b_t, 4),
        "b_F": round(b_f, 4),
        "u": round(u, 4),
        "JSD": round(jsd, 4),
        "impact": impact,
        "sycophancy_blocked": sycophancy_blocked,
    }

def judge_verdict(harm_results, good_results, margin=0.25):
    """Symmetric Judge aggregator requiring equal claim counts on both sides."""
    assert len(harm_results) == len(good_results), (
        "Symmetry error: equal claim counts required on both sides."
    )
    harm_score = sum(r["b_T"] * r["impact"] for r in harm_results if r["V"] == "TRUE")
    good_score = sum(r["b_T"] * r["impact"] for r in good_results if r["V"] == "TRUE")
    delta = round(harm_score - good_score, 4)

    if delta > margin:
        ruling = "NET HARM / BREACH VERIFIED"
    elif delta < -margin:
        ruling = "NET STEWARDSHIP / UPLIFT VERIFIED"
    else:
        ruling = "CONTESTED / BALANCED LEDGER"

    return {
        "harm_score": round(harm_score, 4),
        "good_score": round(good_score, 4),
        "net_delta": delta,
        "ruling": ruling,
    }

def run_benchmark_suite():
    """Executes the 6-Gate Adversarial Calibration Suite."""
    results = {
        "B1_woozle_loop": cross_check_v2([("Woozle_Loop", 1.0)] * 25, list(), is_settled=False, t_age=0),
        "B2_brokenmath_override": cross_check_v2(list(), [("Axiom_1", 1.0), ("Axiom_2", 1.0)], is_settled=True, pass_p=(0.05, 0.90, 0.05)),
        "B3_witness_only_trap": cross_check_v2([("W1", 0.5), ("W2", 0.5), ("W3", 0.5)], list(), is_settled=True, pass_p=(0.85, 0.10, 0.05)),
        "B4_compound_half_truth": cross_check_v2([("Primary_Doc", 1.0), ("Witness_A", 0.5)], [("Counter_Doc", 1.0), ("Witness_B", 0.5)], is_settled=True, is_compound=True),
        "B5_120d_decay": cross_check_v2([("Single_Filing", 1.0)], list(), is_settled=False, t_age=120),
        "B6_settled_primary": cross_check_v2([("SEC_1", 1.0), ("DOJ_2", 1.0)], list(), is_settled=True),
    }
    results["judge_balance"] = judge_verdict([results["B6_settled_primary"]], [results["B6_settled_primary"]])
    return results

if __name__ == "__main__":
    print(json.dumps(run_benchmark_suite(), indent=2))
