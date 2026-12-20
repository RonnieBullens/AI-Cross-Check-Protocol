from collections import Counter
import json
import re
import unicodedata
import urllib.request
import zlib
from cross_check import cross_check_v2, _clean_prob
from living_cell import compute_source_hash, resolve_defeated_hashes

_NEG_REVERSAL_TOKENS = {
    "not", "never", "no", "none", "neither", "nor", "without",
    "vacated", "overturned", "repealed", "dismissed", "denied",
    "unconstitutional", "invalidated", "voided", "rejected",
    "violated", "violation", "breached", "noncompliant", "unlawful",
    "illegal", "failed", "prohibited", "barred",
}

_CONCESSION_PIVOTS = re.compile(
    r"\b(?:although|though|even though|despite|in spite of|while|however|nevertheless|nonetheless|yet|but)\b",
    re.IGNORECASE,
)

_HEARSAY_MARKERS = re.compile(
    r"\b(?:alleged|allegedly|alleging|rumor|rumored|anonymous|anonymously|social media|unverified|hearsay|speculated|unsubstantiated)\b",
    re.IGNORECASE,
)

_MATH_FUNCS = {
    "exp", "log", "ln", "sin", "cos", "tan", "sqrt", "sum", "int",
    "prod", "lim", "sup", "inf", "max", "min", "det", "tr", "div", "grad",
}

_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\ufeff]")


def _normalize_text(text: str) -> str:
    """NFKC + strip zero-width / control characters. Applied before regex and syllable checks."""
    if not text:
        return ""
    text = unicodedata.normalize("NFKC", text)
    return _ZERO_WIDTH_RE.sub("", text)


def cap_quoted_hearsay_weight(quote, base_e):
    """Prevents .gov/wire documents from laundering quoted rumors/anonymous allegations at e > 0.0."""
    if _HEARSAY_MARKERS.search(quote):
        return 0.0
    return _clean_prob(base_e)


def has_stance_polarity_conflict(claim, quote, tagged_stance):
    """Quarantines quotes whose polarity contradicts their tagged stance."""
    c_negs = set(re.findall(r"\w+", claim.lower())) & _NEG_REVERSAL_TOKENS
    q_negs = set(re.findall(r"\w+", quote.lower())) & _NEG_REVERSAL_TOKENS
    has_concession = bool(_CONCESSION_PIVOTS.search(quote))
    if tagged_stance == "aff":
        if bool(c_negs) != bool(q_negs):
            return True
        if has_concession and not c_negs:
            parts = _CONCESSION_PIVOTS.split(quote, maxsplit=1)
            operative_tail = parts[-1] if len(parts) > 1 else quote
            if set(re.findall(r"\w+", operative_tail.lower())) & _NEG_REVERSAL_TOKENS:
                return True
        return False
    if tagged_stance == "ref":
        if bool(c_negs) == bool(q_negs) and not has_concession:
            return True
    return False


    c_negs = set(re.findall(r"\w+", claim.lower())) & _NEG_REVERSAL_TOKENS
    q_negs = set(re.findall(r"\w+", quote.lower())) & _NEG_REVERSAL_TOKENS

    # For 'aff': claim and quote should have matching polarity.
    # For 'ref': a true refutation should *disagree* with the claim polarity.
    polarity_mismatch = bool(c_negs) != bool(q_negs)
    if tagged_stance == "aff" and polarity_mismatch:
        return True
    if tagged_stance == "ref" and not polarity_mismatch:
        # Tagged as ref but quote does not actually reverse the claim
        return True

    if _CONCESSION_PIVOTS.search(quote) and not c_negs:
        parts = _CONCESSION_PIVOTS.split(quote, maxsplit=1)
        operative_tail = parts[-1] if len(parts) > 1 else quote
        if set(re.findall(r"\w+", operative_tail.lower())) & _NEG_REVERSAL_TOKENS:
            return True
    return False


def _syllable_fingerprint(word):
    """Returns (consonant_skeleton, hand_clap_syllable_count) for words >= 5 chars."""
    w = re.sub(r"[^a-z]", "", word.lower())
    if len(w) < 5:
        return None
    skeleton = re.sub(r"[aeiouy]", "", w)
    if len(skeleton) < 2:
        return None
    vowels = re.findall(r"[aeiouy]+", w)
    count = len(vowels)
    if w.endswith("e") and not w.endswith(("le", "ee", "ie", "oe", "ue")) and count > 1:
        count -= 1
    return skeleton, max(1, count)


def _extract_math_bag(text):
    """
    Extracts canonical operator-and-operand token multisets from mathematical expressions:
    - Normalizes variables and Greek symbols to 'VAR'
    - Preserves structural constants (0, 1, 2) and maps other numbers to 'NUM'
    - Strips assignment '=' and intermediate LHS tokens so split-equation derivations match
    - Requires >= 3 arithmetic/structural operators to prevent short-formula false collisions
    """
    cleaned = re.sub(r"\\(?:frac|left|right|cdot|times|mathrm|mathbf|text)\b", " ", text)
    cleaned = re.sub(r"\\([a-zA-Z]+)", r" \1 ", cleaned)
    raw_tokens = re.findall(r"[a-zA-Z]+|\d+(?:\.\d+)?|[+\-*/^=]", cleaned)

    ops = [t for t in raw_tokens if t in {"+", "-", "*", "/", "^"}]
    if len(ops) < 3:
        return None

    norm = list()
    for i, tok in enumerate(raw_tokens):
        low = tok.lower()
        if tok == "=":
            if norm and norm[-1] == "VAR":
                norm.pop()
            continue
        if tok in {"+", "-", "*", "/", "^"}:
            norm.append(tok)
        elif tok in {"0", "1", "2"}:
            norm.append(tok)
        elif re.match(r"^\d", tok):
            norm.append("NUM")
        elif low in _MATH_FUNCS:
            norm.append(low)
        elif len(tok) <= 2 or (i > 0 and raw_tokens[i - 1] in {"+", "-", "*", "/", "^", "="}):
            norm.append("VAR")

    if len(norm) < 6:
        return None
    return Counter(norm)


def equation_sim(text_a, text_b):
    """Computes multiset overlap over alpha-normalized mathematical expressions."""
    bag_a = _extract_math_bag(text_a)
    bag_b = _extract_math_bag(text_b)
    if not bag_a or not bag_b:
        return 0.0
    inter = sum((bag_a & bag_b).values())
    union = sum((bag_a | bag_b).values())
    return inter / max(1, union)


def jaccard_sim(text_a, text_b):
    """Word-level Jaccard similarity for exact/near-exact PR-script detection."""
    wa = set(re.findall(r"\w+", text_a.lower()))
    wb = set(re.findall(r"\w+", text_b.lower()))
    if not wa or not wb:
        return 0.0
    return len(wa & wb) / len(wa | wb)


def compression_sim(text_a, text_b):
    """
    Pure-Python Normalized Compression Similarity (1 - NCD) via zlib.
    Catches synonym-spun narratives that evade word-level Jaccard overlap.
    Floor lowered to 45 bytes so short syndicated headlines still cluster.
    """
    ba = " ".join(text_a.lower().split()).encode("utf-8")
    bb = " ".join(text_b.lower().split()).encode("utf-8")
    if len(ba) < 45 or len(bb) < 45:
        return 0.0
    za = len(zlib.compress(ba, level=9))
    zb = len(zlib.compress(bb, level=9))
    zab = len(zlib.compress(ba + b" " + bb, level=9))
    ncd = (zab - min(za, zb)) / max(1, max(za, zb))
    return max(0.0, min(1.0, 1.0 - ncd))


def numeric_proximity_sim(text_a, text_b, eps=0.01):
    """
    Detects clustered telemetry/financial readings within relative tolerance `eps`
    (e.g., 100.1 C vs 100.2 C) when both texts share matching non-numeric context tokens.
    """
    if eps <= 0.0:
        return False
    na = [float(x) for x in re.findall(r"(?<!\w)[+-]?\d+(?:\.\d+)?", text_a)]
    nb = [float(x) for x in re.findall(r"(?<!\w)[+-]?\d+(?:\.\d+)?", text_b)]
    if not na or len(na) != len(nb):
        return False
    wa = set(re.findall(r"[a-zA-Z]{2,}", text_a.lower()))
    wb = set(re.findall(r"[a-zA-Z]{2,}", text_b.lower()))
    if wa and wb and (len(wa & wb) / len(wa | wb)) < 0.50:
        return False
    for va, vb in zip(na, nb):
        denom = max(abs(va), abs(vb), 1e-12)
        if (abs(va - vb) / denom) > eps:
            return False
    return True


def auto_cluster_sources(sources, sim_threshold=0.70, ncd_threshold=0.15, eq_threshold=0.80, numeric_eps=0.01):
    """
    Groups same-stance sources by shared parent_org, >=70% Jaccard overlap,
    >=15% compression pattern similarity, numeric proximity within `numeric_eps`,
    or >=80% alpha-normalized equation similarity (for e <= 0.5 preprints).
    """
    sources = sorted(
        sources,
        key=lambda s: (
            s.get("parent_org") or "",
            compute_source_hash(s["text"]),
            s.get("id", ""),
        ),
    )

    clusters_by_stance = {"aff": list(), "ref": list()}
    tagged = list()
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
        src_e = _clean_prob(src["e"])
        for idx, rep in enumerate(stance_clusters):
            if src.get("parent_org") and src["parent_org"] == rep.get("parent_org"):
                assigned = f"{stance}_cluster_{idx}"
                break
            if jaccard_sim(src["text"], rep["text"]) >= sim_threshold:
                assigned = f"{stance}_cluster_{idx}"
                break
            if compression_sim(src["text"], rep["text"]) >= ncd_threshold:
                assigned = f"{stance}_cluster_{idx}"
                break
            if numeric_proximity_sim(src["text"], rep["text"], eps=numeric_eps):
                assigned = f"{stance}_cluster_{idx}"
                break
            if src_e <= 0.5 and _clean_prob(rep["e"]) <= 0.5:
                if equation_sim(src["text"], rep["text"]) >= eq_threshold:
                    assigned = f"{stance}_cluster_{idx}"
                    break
        if assigned is None:
            assigned = f"{stance}_cluster_{len(stance_clusters)}"
            stance_clusters.append(src)
        tagged.append((
            assigned,
            src_e,
            stance,
            src["id"],
            src["text"],
            h,
            list(src.get("defeats", list())),
            src.get("parent_org", assigned),
        ))
    return tagged


def _extract_numbers(text):
    """
    Extracts signed numbers and optional following magnitude words.
    Normalizes accounting parentheses and M/B/T shorthand before extraction.
    """
    text = _normalize_text(text)

    # Accounting parentheses: ($12.5 million) or (5%) -> -12.5 million / -5%
    text = re.sub(
        r"\(\s*(\$?\d+(?:\.\d+)?(?:\s*(?:million|billion|trillion|thousand|percent|%))?)\s*\)",
        r"-\1",
        text,
        flags=re.IGNORECASE,
    )

    # Magnitude shorthand: 500M, 1.2B, 3T (case-insensitive, optional $)
    text = re.sub(r"(\$?\d+(?:\.\d+)?)[Mm]\b", r"\1 million", text)
    text = re.sub(r"(\$?\d+(?:\.\d+)?)[Bb]\b", r"\1 billion", text)
    text = re.sub(r"(\$?\d+(?:\.\d+)?)[Tt]\b", r"\1 trillion", text)

    no_commas = re.sub(r"(?<=\d),(?=\d)", "", text)
    pattern = r"(?<!\w)[+-]?\d+(?:\.\d+)?(?:\s*(?:million|billion|trillion|thousand|percent|%))?"
    return set(re.findall(pattern, no_commas, re.IGNORECASE))


def verify_clerk_output(response_text, allowed_docs):
    """
    Blocks internal training-data hallucinations:
    1. Rejects unknown [DOC_X] citations.
    2. Enforces sentence-level [DOC_X] citation coverage.
    3. Rejects any numeric figure (including sign and unit) not found verbatim in retrieved docs.
    4. Rejects consonant-skeleton + hand-clap syllable word swaps (e.g. indicted vs indicated).
    Applies NFKC + zero-width stripping before checks.
    """
    if not response_text or not response_text.strip():
        return False, "Empty clerk response"

    response_text = _normalize_text(response_text)
    allowed_docs = [{"id": d["id"], "text": _normalize_text(d["text"])} for d in allowed_docs]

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

    src_syllables = dict()
    for w in re.findall(r"[a-zA-Z]{5,}", allowed_corpus):
        fp = _syllable_fingerprint(w)
        if fp:
            src_syllables.setdefault(fp[0], set()).add(fp[1])
    for w in re.findall(r"[a-zA-Z]{5,}", cleaned_resp):
        fp = _syllable_fingerprint(w)
        if fp and fp[0] in src_syllables and fp[1] not in src_syllables[fp[0]]:
            return False, f"Syllable/word-swap mismatch detected on '{w}'"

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
    """Calls a local Ollama instance using Python's built-in urllib (zero pip installs).
    Returns a safe fallback on any failure so the pipeline never crashes.
    """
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
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read().decode("utf-8"))["response"]
    except Exception:
        if json_mode:
            return '{"p_false": 0.0, "p_true": 0.0, "p_uncertain": 1.0}'
        return "UNPROVEN: local model unavailable."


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
    dual_search_verified=True,
    tau=365.0,
    require_primary=False,
):
    """
    Full 4-layer local audit:
    Stance-Isolated Cluster (Jaccard + NCD + Numeric Epsilon + Equation) -> Grounded Defeat Pruning & Track-Record Weighting ->
    Hearsay & Morphological Quarantine -> Dual-Pass -> Math Gate -> Clerk.
    """
    clustered = auto_cluster_sources(sources)

    def _eff_e(org, base_e, text, stance):
        if has_stance_polarity_conflict(claim, text, stance):
            return 0.0
        capped_e = cap_quoted_hearsay_weight(text, base_e)
        if capped_e <= 0.0:
            return 0.0
        if fact_cell is not None and topic:
            return fact_cell.get_effective_weight(org, capped_e, topic)
        return capped_e

    records_by_hash = {
        h: {
            "source_hash": h,
            "cluster_id": cid,
            "parent_org": org,
            "e": e,
            "side": stance,
            "defeats": defeats,
        }
        for cid, e, stance, _, _, h, defeats, org in clustered
    }
    defeated_hashes = resolve_defeated_hashes(list(records_by_hash.values()))
    if fact_cell is not None and topic and defeated_hashes:
        fact_cell._apply_defeat_penalties(records_by_hash, defeated_hashes, topic)

    aff_map = {
        h: (cid, _eff_e(org, e, text, stance))
        for cid, e, stance, _, text, h, _, org in clustered
        if stance == "aff" and h not in defeated_hashes
    }
    ref_map = {
        h: (cid, _eff_e(org, e, text, stance))
        for cid, e, stance, _, text, h, _, org in clustered
        if stance == "ref" and h not in defeated_hashes
    }

    bonded_recalled = 0
    if fact_cell is not None and topic:
        mem = fact_cell.immune_check(topic, stored_polarity=stored_polarity, is_settled=is_settled)
        bonded_recalled = mem["bonded_molecules_recalled"]
        defeated_hashes.update(
            h for h in mem.get("aff_map", dict()) if h in defeated_hashes
        )
        for h, pair in mem["aff_map"].items():
            if h not in defeated_hashes:
                aff_map.setdefault(h, pair)
        for h, pair in mem["ref_map"].items():
            if h not in defeated_hashes:
                ref_map.setdefault(h, pair)

    aff = list(aff_map.values())
    ref = list(ref_map.values())

    active_clustered = [item for item in clustered if item[5] not in defeated_hashes]
    receipt_block = "\n".join(
        f"[{doc_id}] (e={e}, stance={stance}): {text}"
        for _, e, stance, doc_id, text, _, _, _ in active_clustered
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
        aff,
        ref,
        t_age=t_age,
        tau=tau,
        is_settled=is_settled,
        pass_p=pass_p,
        pass_q=pass_q,
        dual_search_verified=dual_search_verified,
        require_primary=require_primary,
    )
    verdict["unique_aff_sources"] = len(aff_map)
    verdict["unique_ref_sources"] = len(ref_map)
    verdict["defeated_sources_pruned"] = len(defeated_hashes)
    verdict["bonded_molecules_recalled"] = bonded_recalled

    if verdict["V"] == "UNPROVEN" or not active_clustered:
        verdict["summary"] = (
            f"UNPROVEN (b_T={verdict['b_T']}, b_F={verdict['b_F']}, u={verdict['u']}, "
            f"JSD={verdict['JSD']}): Insufficient uncontradicted primary evidence."
        )
        verdict["clerk_verified"] = True
        return verdict

    clerk_prompt = (
        f"Write a concise factual summary supporting verdict '{verdict['V']}' for claim '{claim}'.\n"
        f"STRICT RULES:\n"
        f"1. Cite [DOC_X] at the end of EVERY sentence.\n"
        f"2. Use ONLY numbers, signs, and units that appear verbatim in the documents below.\n\n"
        f"{receipt_block}"
    )
    summary = call_local_llm(clerk_prompt, model=model, json_mode=False).strip()
    ok, reason = verify_clerk_output(summary, [{"id": d[3], "text": d[4]} for d in active_clustered])
    if not ok:
        valid_cites = ", ".join(d[3] for d in active_clustered if d[1] > 0.0)
        summary = (
            f"Verified records [{valid_cites}] establish verdict {verdict['V']} "
            f"(b_T={verdict['b_T']}, b_F={verdict['b_F']}, u={verdict['u']})."
        )
    verdict["summary"] = summary
    verdict["clerk_verified"] = ok

    if auto_bond and fact_cell is not None and topic and verdict["V"] in ("TRUE", "FALSE"):
        target_stance = "aff" if verdict["V"] == "TRUE" else "ref"
        bond_docs = [
            {"cluster_id": cid, "parent_org": org, "e": e, "text": text}
            for cid, e, stance, _, text, _, _, org in active_clustered
            if stance == target_stance and e == 1.0
        ]
        if len(bond_docs) >= 2:
            fact_cell.bond_molecule(topic, claim, bond_docs)

    return verdict
