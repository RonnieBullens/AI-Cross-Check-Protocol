import json
import re
import urllib.request
from cross_check import cross_check_v2


def jaccard_sim(text_a, text_b):
    """Word-level Jaccard similarity for syndication/PR-script detection."""
    wa = set(re.findall(r"\w+", text_a.lower()))
    wb = set(re.findall(r"\w+", text_b.lower()))
    if not wa or not wb:
        return 0.0
    return len(wa & wb) / len(wa | wb)


def auto_cluster_sources(sources, sim_threshold=0.70):
    """
    Groups sources by shared parent_org or >=70% text overlap into single cluster_ids.
    Each source dict requires: id, parent_org, stance ('aff'|'ref'), e (0|0.5|1.0), text.
    """
    clusters = []
    tagged = []
    for src in sources:
        assigned = None
        for idx, rep in enumerate(clusters):
            if src.get("parent_org") and src["parent_org"] == rep.get("parent_org"):
                assigned = f"cluster_{idx}"
                break
            if jaccard_sim(src["text"], rep["text"]) >= sim_threshold:
                assigned = f"cluster_{idx}"
                break
        if assigned is None:
            assigned = f"cluster_{len(clusters)}"
            clusters.append(src)
        tagged.append((assigned, src["e"], src["stance"], src["id"], src["text"]))
    return tagged


def verify_clerk_output(response_text, allowed_docs):
    """
    Blocks internal training-data hallucinations:
    1. Rejects unknown [DOC_X] citations.
    2. Rejects any numeric figure in the output not found verbatim in retrieved docs.
    """
    cited = set(re.findall(r"\[(DOC_\d+)\]", response_text))
    valid_ids = {d["id"] for d in allowed_docs}
    if not cited.issubset(valid_ids):
        return False, f"Invalid citation IDs: {cited - valid_ids}"

    allowed_corpus = " ".join(d["text"] for d in allowed_docs)
    allowed_nums = set(re.findall(r"\b\d+(?:\.\d+)?\b", allowed_corpus))
    cleaned_resp = re.sub(r"\[DOC_\d+\]", "", response_text)
    resp_nums = set(re.findall(r"\b\d+(?:\.\d+)?\b", cleaned_resp))

    hallucinated_nums = resp_nums - allowed_nums
    if hallucinated_nums:
        return False, f"Unverified numbers detected: {hallucinated_nums}"
    return True, "VERIFIED"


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


def audit_claim_local(claim, sources, model="llama3.1", is_settled=True, t_age=0.0):
    """Full 4-layer local audit: Cluster -> Dual-Pass -> Math Gate -> Context-Only Clerk."""
    clustered = auto_cluster_sources(sources)
    aff = [(cid, e) for cid, e, stance, _, _ in clustered if stance == "aff"]
    ref = [(cid, e) for cid, e, stance, _, _ in clustered if stance == "ref"]

    receipt_block = "\n".join(f"[{d['id']}] (e={d['e']}): {d['text']}" for d in sources)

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

    p_obj, q_obj = json.loads(p_raw), json.loads(q_raw)
    pass_p = (p_obj.get("p_false", 0.0), p_obj.get("p_true", 0.0), p_obj.get("p_uncertain", 1.0))
    pass_q = (q_obj.get("p_false", 0.0), q_obj.get("p_true", 0.0), q_obj.get("p_uncertain", 1.0))

    verdict = cross_check_v2(
        aff, ref, t_age=t_age, is_settled=is_settled, pass_p=pass_p, pass_q=pass_q
    )

    if verdict["V"] == "UNPROVEN":
        verdict["summary"] = (
            f"Verdict: UNPROVEN (b_T={verdict['b_T']}, b_F={verdict['b_F']}, "
            f"u={verdict['u']}, JSD={verdict['JSD']}). Insufficient independent primary receipts."
        )
        return verdict

    clerk_prompt = (
        f"SYSTEM RULE: You are a locked court clerk. The deterministic verdict is {verdict['V']}. "
        f"Summarize ONLY using <PRIMARY_RECEIPTS>. Do NOT use outside training memory. "
        f"End every factual sentence with [DOC_X].\n\n<PRIMARY_RECEIPTS>\n{receipt_block}"
    )
    clerk_text = call_local_llm(clerk_prompt, model=model, json_mode=False)
    ok, status = verify_clerk_output(clerk_text, sources)
    verdict["summary"] = clerk_text if ok else f"BLOCKED BY HALLUCINATION GUARD ({status})"
    return verdict
