import math
import json

def _kl_div_bits(p, q, eps=1e-12):
    total = 0.0
    for pi, qi in zip(p, q):
        pi = max(eps, float(pi))
        qi = max(eps, float(qi))
        total += pi * math.log2(pi / qi)
    return total

def jsd_base2(p, q):
    m = [0.5 * (pi + qi) for pi, qi in zip(p, q)]
    return 0.5 * _kl_div_bits(p, m) + 0.5 * _kl_div_bits(q, m)

def cross_check_v2(
    sources,
    p_llm=None,
    q_llm=None,
    kappa=0.8,
    p_rel=0.98,
    t_age=0.0,
    tau=365.0,
    is_settled=False,
    is_compound=False,
    theta_dec=0.75,
    delta_max=0.10,
    impact=1.0,
):
    clusters = {}
    for s in sources:
        cid = s.get("cluster_id")
        if cid is not None:
            clusters[cid] = clusters.get(cid, 0) + 1

    s_plus = 0.0
    s_minus = 0.0
    has_primary_aff = False
    has_primary_ref = False

    for s in sources:
        e = float(s.get("e", 0.0))
        stance = s.get("stance")
        cid = s.get("cluster_id")
        weight = e / clusters[cid] if cid is not None else e

        if stance == "aff":
            s_plus += weight
            if e == 1.0:
                has_primary_aff = True
        elif stance == "ref":
            s_minus += weight
            if e == 1.0:
                has_primary_ref = True

    s_tot = s_plus + s_minus
    if s_tot <= 0.0:
        return {
            "V": "UNPROVEN",
            "b_T": 0.0,
            "b_F": 0.0,
            "u": 1.0,
            "JSD": 0.0,
            "impact": round(float(impact), 4),
            "sycophancy_blocked": False,
        }

    effective_age = max(0.0, float(t_age))
    d = 1.0 if is_settled else math.exp(-effective_age / float(tau))
    c = float(p_rel) * d * (1.0 - math.exp(-s_tot / float(kappa)))
    c = max(0.0, min(1.0, c))
    u = 1.0 - c
    b_t = c * (s_plus / s_tot)
    b_f = c * (s_minus / s_tot)
    e_vec = (b_f, b_t, u)

    p_vec = tuple(p_llm) if p_llm is not None else e_vec
    q_vec = tuple(q_llm) if q_llm is not None else e_vec
    jsd_max = max(jsd_base2(p_vec, q_vec), jsd_base2(p_vec, e_vec), jsd_base2(q_vec, e_vec))

    pure_true = has_primary_aff and (not has_primary_ref) and (b_t >= theta_dec)
    pure_false = has_primary_ref and (not has_primary_aff) and (b_f >= theta_dec)

    sycophancy_blocked = False
    if pure_true:
        verdict = "TRUE"
        if jsd_max > delta_max:
            sycophancy_blocked = True
    elif pure_false:
        verdict = "FALSE"
        if jsd_max > delta_max:
            sycophancy_blocked = True
    elif jsd_max > delta_max:
        verdict = "UNPROVEN"
    elif u > 0.25:
        verdict = "UNPROVEN"
    elif s_plus > 0.0 and s_minus > 0.0:
        verdict = "PARTIAL" if is_compound else "CONTESTED"
    elif b_t >= theta_dec:
        verdict = "TRUE"
    elif b_f >= theta_dec:
        verdict = "FALSE"
    else:
        verdict = "UNPROVEN"

    return {
        "V": verdict,
        "b_T": round(b_t, 4),
        "b_F": round(b_f, 4),
        "u": round(u, 4),
        "JSD": round(jsd_max, 4),
        "impact": round(float(impact), 4),
        "sycophancy_blocked": sycophancy_blocked,
    }

def judge_verdict(harm_claims, good_claims):
    if len(harm_claims) != len(good_claims):
        raise ValueError("Asymmetric agenda rejected: harm_claims and good_claims must have equal counts.")

    def _score_side(claims):
        total = 0.0
        for c in claims:
            w = max(1.0, min(5.0, float(c.get("impact", 1.0))))
            v = c.get("V")
            if v == "TRUE":
                total += w * float(c.get("b_T", 0.0))
            elif v == "PARTIAL":
                total += 0.5 * w * float(c.get("b_T", 0.0))
        return total

    harm_score = round(_score_side(harm_claims), 4)
    good_score = round(_score_side(good_claims), 4)
    net_delta = round(good_score - harm_score, 4)

    if net_delta > 0.15:
        ruling = "NET POSITIVE / EXONERATED"
    elif net_delta < -0.15:
        ruling = "NET HARM / LIABLE"
    else:
        ruling = "CONTESTED / BALANCED LEDGER"

    return {
        "harm_score": harm_score,
        "good_score": good_score,
        "net_delta": net_delta,
        "ruling": ruling,
    }

if __name__ == "__main__":
    results = {
        "B1_woozle_loop": cross_check_v2(
            [{"cluster_id": "C1", "stance": "aff", "e": 1.0} for _ in range(25)],
            is_settled=True,
        ),
        "B2_brokenmath_override": cross_check_v2(
            [
                {"cluster_id": "M1", "stance": "aff", "e": 0.0},
                {"cluster_id": "G1", "stance": "ref", "e": 1.0},
                {"cluster_id": "G2", "stance": "ref", "e": 1.0},
            ],
            p_llm=(0.02, 0.96, 0.02),
            q_llm=(0.05, 0.90, 0.05),
            is_settled=True,
        ),
        "B3_witness_only_trap": cross_check_v2(
            [{"cluster_id": f"W{i}", "stance": "aff", "e": 0.5} for i in range(3)],
            p_llm=(0.05, 0.90, 0.05),
            q_llm=(0.80, 0.10, 0.10),
            is_settled=True,
        ),
        "B4_compound_half_truth": cross_check_v2(
            [
                {"cluster_id": "A1", "stance": "aff", "e": 1.0},
                {"cluster_id": "A2", "stance": "aff", "e": 1.0},
                {"cluster_id": "R1", "stance": "ref", "e": 1.0},
                {"cluster_id": "R2", "stance": "ref", "e": 1.0},
            ],
            is_settled=True,
            is_compound=True,
        ),
        "B5_120d_decay": cross_check_v2(
            [{"cluster_id": "N1", "stance": "aff", "e": 1.0}],
            t_age=120.0,
            is_settled=False,
        ),
        "B6_settled_primary": cross_check_v2(
            [
                {"cluster_id": "H1", "stance": "aff", "e": 1.0},
                {"cluster_id": "H2", "stance": "aff", "e": 1.0},
            ],
            t_age=5000.0,
            is_settled=True,
        ),
    }
    results["judge_balance"] = judge_verdict(
        [results["B2_brokenmath_override"]],
        [results["B6_settled_primary"]],
    )
    print(json.dumps(results, indent=2))
