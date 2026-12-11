import argparse
import html.parser
import json
import pathlib
import re
import urllib.request
from living_cell import LivingFactCell
import local_auditor


class _HTMLStripper(html.parser.HTMLParser):
    def __init__(self):
        super().__init__()
        self.chunks = []

    def handle_data(self, data):
        if data.strip():
            self.chunks.append(data.strip())


def _clean_text(raw_text, is_html=False):
    if is_html:
        parser = _HTMLStripper()
        parser.feed(raw_text)
        raw_text = " ".join(parser.chunks)
    return " ".join(raw_text.split())


def _infer_provenance(source_label):
    """Deterministically caps max credibility 'e' from path/URL provenance (AI cannot override)."""
    low = source_label.lower()
    if any(k in low for k in ("/primary/", "\\primary\\", ".gov", "congress", "uscourts", "sec.gov", "doj.gov", "statute", "docket")):
        return 1.0, "Primary_Official"
    if any(k in low for k in ("/wire/", "\\wire\\", "reuters", "apnews", "witness", "transcript", ".edu")):
        return 0.5, "Corroborated_Secondary"
    return 0.0, "Unverified_Commentary"


def ingest_raw_inputs(docs_dir=None, urls=None, max_chars=2500):
    """Loads raw local files and/or URLs into normalized text chunks with provenance caps."""
    raw_items = []
    if docs_dir:
        root = pathlib.Path(docs_dir)
        for path in sorted(root.rglob("*")):
            if path.is_file() and path.suffix.lower() in (".txt", ".md", ".json", ".csv", ".html", ".htm"):
                text = _clean_text(path.read_text(encoding="utf-8", errors="ignore"), is_html=path.suffix.lower() in (".html", ".htm"))
                if text:
                    max_e, org = _infer_provenance(str(path))
                    raw_items.append({"label": str(path), "text": text[:max_chars], "max_e": max_e, "parent_org": org})

    for url in (urls or []):
        req = urllib.request.Request(url, headers={"User-Agent": "AI-Cross-Check-Protocol/2.0"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            html_body = resp.read().decode("utf-8", errors="ignore")
        text = _clean_text(html_body, is_html=True)
        if text:
            max_e, org = _infer_provenance(url)
            raw_items.append({"label": url, "text": text[:max_chars], "max_e": max_e, "parent_org": org})

    return raw_items


def ai_extract_receipts(question, raw_items, model="llama3.1"):
    """
    Lets the local LLM do the reading & stance classification, but enforces a strict
    substring check so the AI cannot fabricate quotes or inflate credibility weights.
    """
    structured_sources = []
    for idx, item in enumerate(raw_items, start=1):
        prompt = (
            f"Read the <SOURCE> below and determine if it directly supports ('aff') or refutes ('ref') "
            f"the question/claim: '{question}'.\n"
            f"Return JSON with keys:\n"
            f"- 'relevant': boolean\n"
            f"- 'stance': 'aff' or 'ref'\n"
            f"- 'exact_quote': copy a verbatim 1-2 sentence quote from <SOURCE> (must match word-for-word)\n\n"
            f"<SOURCE>\n{item['text']}"
        )
        raw_json = local_auditor.call_local_llm(prompt, model=model, json_mode=True)
        try:
            match = re.search(r"\{.*\}", raw_json, re.DOTALL)
            parsed = json.loads(match.group(0) if match else raw_json)
        except Exception:
            continue

        if not parsed.get("relevant"):
            continue
        stance = parsed.get("stance")
        quote = " ".join(str(parsed.get("exact_quote", "")).split())
        if stance not in ("aff", "ref") or len(quote) < 15:
            continue

        # Substring Lock: discard if the LLM altered or hallucinated the quote
        if quote.lower() not in item["text"].lower():
            continue

        structured_sources.append({
            "id": f"DOC_{idx}",
            "parent_org": item["parent_org"],
            "stance": stance,
            "e": item["max_e"],
            "text": quote,
        })
    return structured_sources


def ask_protocol(question, docs_dir=None, urls=None, topic="general", db_path="living_facts.db", model="llama3.1"):
    """End-to-end autonomous pipeline: Ingest -> AI Extract -> Math Gate -> Plain-English Answer."""
    cell = LivingFactCell(db_path)
    raw_items = ingest_raw_inputs(docs_dir=docs_dir, urls=urls)
    sources = ai_extract_receipts(question, raw_items, model=model)

    verdict = local_auditor.audit_claim_local(
        claim=question,
        sources=sources,
        model=model,
        fact_cell=cell,
        topic=topic,
        auto_bond=True,
    )

    # Translate deterministic verdict into plain English for the end user
    v_label = verdict["V"]
    if v_label == "TRUE":
        headline = f"Yes — the verified primary records confirm this ({verdict['b_T']*100:.1f}% belief confidence)."
    elif v_label == "FALSE":
        headline = f"No — the verified primary records refute this ({verdict['b_F']*100:.1f}% refutation confidence)."
    elif v_label in ("PARTIAL", "CONTESTED"):
        headline = f"It's mixed — credible records exist on both sides (True: {verdict['b_T']*100:.1f}%, False: {verdict['b_F']*100:.1f}%)."
    else:
        headline = f"Unproven — there aren't enough independent primary records yet to confirm or deny this (Uncertainty: {verdict['u']*100:.1f}%)."

    clean_summary = re.sub(r"\[DOC_\d+\]", "", verdict["summary"]).strip()
    return {
        "plain_english_answer": f"{headline}\n\n{clean_summary}",
        "audit_receipt": verdict,
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Autonomous AI Cross-Check Protocol v2.0 Runner")
    ap.add_argument("question", help="Plain-English question or claim to audit")
    ap.add_argument("--docs", default=None, help="Path to folder of local documents")
    ap.add_argument("--url", action="append", default=[], help="Optional URL(s) to fetch and audit")
    ap.add_argument("--topic", default="general", help="Topic key for LivingFactCell memory")
    ap.add_argument("--model", default="llama3.1", help="Local Ollama model name")
    args = ap.parse_args()

    result = ask_protocol(args.question, docs_dir=args.docs, urls=args.url, topic=args.topic, model=args.model)
    print(result["plain_english_answer"])
    print("\n--- AUDIT RECEIPT ---")
    print(json.dumps(result["audit_receipt"], indent=2))
