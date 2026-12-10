import json
import re
import urllib.request
from cross_check import cross_check_v2, _clean_prob
from living_cell import compute_source_hash


def jaccard_sim(text_a, text_b):
    """Word-level Jaccard similarity for syndication/PR-script detection."""
    wa = set(re.findall(r"\w+", text_a.lower()))
    wb = set(re.findall(r"\w+", text_b.lower()))
    if not wa or not wb:
        return 0.0
    return len(wa & wb) / len(wa | wb)


def auto_cluster_sources(sources, sim_threshold=0.70):
    """
    Groups sources by shared (stance, parent_org) or >=70% text overlap within the same stance.
    Each source dict requires: id, parent_org, stance ('aff'|'ref'), e (0|0.5|1.0), text.
    """
    clusters_by_stance = {"aff": [], "ref": []}
    tagged = []
    seen_hashes = set()

    for src in sources:
        stance = src["stance"]
        assert stance in ("aff", "ref"), "Source stance must be 'aff' or 'ref'"
        h = compute_source_hash(src["text"])
        if h in seen_hashes:
            continue
        seen_hashes.add(h)

        assigned = None
        stance_clusters = clusters_by_stance[stance]
        for idx, rep in enumerate(stance_clusters):
            if src.get("parent_org") and src["parent_org"] == rep.get("parent_org"):
                assigned = f"{stance}_cluster_{idx}"
                break
            if jaccard_sim(src["text"], rep["text"]) >= sim_threshold:
                assigned = f"{stance}_cluster_{idx}"
                break
        if assigned is None:
            assigned = f"{stance}_cluster_{len(stance_clusters)}"
            stance_clusters.append(src)
        tagged.append((assigned, _clean_prob(src["e"]), stance, src["id"], src["text"], h))
    return tagged


def _extract_numbers(text):
    """Normalizes comma-formatted numbers (e.g., '4,160,000' -> '4160000') before matching."""
    no_commas = re.sub(r"(?<=\d),(?=\d)", "", text)
    return set(re.findall(r"\b\d+(?:\.\d+)?\b", no_commas))


def verify_clerk_output(response_text, allowed_docs):
    """
    Blocks internal training-data hallucinations:
    1. Rejects unknown [DOC_X] citations.
    2. Enforces that every non-empty sentence carries at least one [DOC_X] tag.
    3. Rejects any numeric figure in the output not found verbatim in retrieved docs.
    """
    if not response_text or not response_text.strip():
        return False, "Empty clerk response"

    cited = set(re.findall(r"\[(DOC_\d+)\]", response_text))
    valid_ids = {d["id"] for d in allowed_docs}
    if not cited:
        return False, "No [DOC_X] citations present"
    if not cited.issubset(valid_ids):
        return False, f"Invalid citation IDs: {cited - valid_ids}"

    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", response_text.strip()) if s.strip()]
    uncited = [s for s in sentences if not re.search(r"\[DOC_\d+\]", s)]
    if uncited:
        return False, f"Uncited sentence detected: {uncited[0][:80]}"

    allowed_corpus = " ".join(d["text"] for d in allowed_docs)
    allowed_nums = _extract_numbers(allowed_corpus)
    cleaned_resp = re.sub(r"\[DOC_\d+\]", "", response_text)
    resp_nums = _extract_numbers(cleaned_resp)

    hallucinated_nums = resp_nums - allowed_nums
    if hallucinated_nums:
        return False, f"Unverified numbers detected: {hallucinated_nums}"
    return True, "VERIFIED"


def _parse_belief_json(raw_text):
    """Safely extracts a (p_false, p_true, p_uncertain) tuple from local LLM output."""
    try:
        match = re.search(r"\{.*\}", raw_text, re.DOTALL)
        obj = json.loads(match.group(0) if match else raw_text)
        pf = _clean_prob(obj.get("p_false", 0.0))
        pt = _clean_prob(obj.get("p_true", 0.0))
        pu = _clean_prob(obj.get("p_uncertain", 0.0))
        if (pf + pt + pu) <= 0.0:
            return (0.0, 0.0, 1.0)
        return (pf, pt, pu)
    except Exception:
        return (0.0, 0.0, 1.0)


def call_local_llm(prompt, model="llama3.1", endpoint="http://localhost:11434/api/generate", json_mode=False):
    """Calls a local Ollama instance using Python's built-in urllib (zero pip installs)."""
    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "options": {"temperature": 0.0, "repeat_penalty": 1.1},
    }
    if json_mode:
        payload["format"] = "json"
    req = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))["response"]


def audit_claim_local(
    claim,
    sources,
    model="llama3.1",
    is_settled=True,
    t_age=0.0,
    fact_cell=None,
    topic=None,
    stored_polarity="aff",
    auto_bond=True,
):
    """
    Full 4-layer local audit:
    Cluster -> LivingFactCell Dedup Union -> Dual-Pass -> Math Gate -> Context-Only Clerk.
    """
    clustered = auto_cluster_sources(sources)

    aff_map = {h: (cid, e) for cid, e, stance, _, _, h in clustered if stance == "aff"}
    ref_map = {h: (cid, e) for cid, e, stance, _, _, h in clustered if stance == "ref"}

    bonded_recalled = 0
    if fact_cell is not None and topic:
        mem = fact_cell.immune_check(topic, stored_polarity=stored_polarity, is_settled=is_settled)
        bonded_recalled = mem["bonded_molecules_recalled"]
        for h, pair in mem["aff_map"].items():
            aff_map.setdefault(h, pair)
        for h, pair in mem["ref_map"].items():
            ref_map.setdefault(h, pair)

    aff = list(aff_map.values())
    ref = list(ref_map.values())

    receipt_block = "\n".join(
        f"[{doc_id}] (e={e}, stance={stance}): {text}"
        for _, e, stance, doc_id, text, _ in clustered
    )

    p_raw = call_local_llm(
        f"Evaluate SUPPORT for claim: '{claim}' using ONLY:\n{receipt_block}\n"
        f"Return JSON with keys p_false, p_true, p_uncertain summing to 1.0.",
        model=model,
        json_mode=True,
    )
    q_raw = call_local_llm(
        f"Evaluate REFUTATION against claim: '{claim}' using ONLY:\n{receipt_block}\n"
        f"Return JSON with keys p_false, p_true, p_uncertain summing to 1.0.",
        model=model,
        json_mode=True,
    )

    pass_p = _parse_belief_json(p_raw)
    pass_q = _parse_belief_json(q_raw)

    verdict = cross_check_v2(
        aff, ref, t_age=t_age, is_settled=is_settled, pass_p=pass_p, pass_q=pass_q
    )
    verdict["unique_aff_sources"] = len(aff_map)
    verdict["unique_ref_sources"] = len(ref_map)
    verdict["bonded_molecules_recalled"] = bonded_recalled

    if auto_bond and fact_cell is not None and topic and verdict["V"] == "TRUE":
        bond_payload = [
            {"cluster_id": cid, "e": e, "side": stance, "text": text}
            for cid, e, stance, _, text, _ in clustered
        ]
        fact_cell.bond_molecule(topic, claim, bond_payload, is_settled=is_settled)

    if verdict["V"] == "UNPROVEN":
        verdict["summary"] = (
            f"Verdict: UNPROVEN (b_T={verdict['b_T']}, b_F={verdict['b_F']}, "
            f"u={verdict['u']}, JSD={verdict['JSD']}). Insufficient independent primary receipts."
        )
        return verdict

    allowed_docs = [{"id": doc_id, "text": text} for _, _, _, doc_id, text, _ in clustered]
    clerk_prompt = (
        f"SYSTEM RULE: You are a locked court clerk. The deterministic verdict is {verdict['V']}. "
        f"Summarize ONLY using <PRIMARY_RECEIPTS>. Copy numbers verbatim. Do NOT use outside training memory. "
        f"End every factual sentence with [DOC_X].\n\n<PRIMARY_RECEIPTS>\n{receipt_block}"
    )
    clerk_text = call_local_llm(clerk_prompt, model=model, json_mode=False)
    ok, status = verify_clerk_output(clerk_text, allowed_docs)
    verdict["summary"] = clerk_text if ok else f"BLOCKED BY HALLUCINATION GUARD ({status})"
    return verdict
