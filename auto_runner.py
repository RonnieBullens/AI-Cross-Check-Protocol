import argparse
from collections import Counter
import html.parser
import json
import math
import pathlib
import re
import urllib.parse
import urllib.request
import zlib
from living_cell import LivingFactCell
import local_auditor

class _HTMLStripper(html.parser.HTMLParser):
    def __init__(self):
        super().__init__()
        self.chunks = []
        self._skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag.lower() in ("script", "style", "noscript"):
            self._skip_depth += 1

    def handle_endtag(self, tag):
        if tag.lower() in ("script", "style", "noscript") and self._skip_depth > 0:
            self._skip_depth -= 1

    def handle_data(self, data):
        if self._skip_depth == 0 and data.strip():
            self.chunks.append(data.strip())

def _extract_pdf_text(raw_bytes):
    """
    Pure-Python PDF text extractor (zero external libraries).
    Decompresses FlateDecode streams via zlib and extracts literal text operators.
    """
    chunks = []
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", raw_bytes, re.DOTALL):
        stream_data = match.group(1)
        try:
            decoded = zlib.decompress(stream_data)
        except Exception:
            decoded = stream_data
        text_block = decoded.decode("latin-1", errors="ignore")
        for lit in re.findall(r"\(([^()\\]*(?:\\.[^()\\]*)*)\)\s*(?:Tj|'|\"|TJ)", text_block):
            cleaned = lit.replace(r"\(", "(").replace(r"\)", ")").replace(r"\\", "\\")
            if cleaned.strip():
                chunks.append(cleaned.strip())
    return " ".join(" ".join(chunks).split())

def _clean_text(raw_text, is_html=False):
    if is_html:
        parser = _HTMLStripper()
        parser.feed(raw_text)
        raw_text = " ".join(parser.chunks)
    return " ".join(raw_text.split())

def _tokenize(text):
    return [w for w in re.findall(r"\w+", text.lower()) if len(w) > 2]

def extract_top_bm25_windows(query, full_text, window_words=180, stride=90, top_k=2):
    """
    Pure-Python Okapi BM25 sliding-window passage retriever.
    Scans arbitrarily large documents in milliseconds and returns the top_k most
    relevant passages matching the user's question without losing verbatim substrings.
    """
    words = full_text.split()
    if len(words) <= window_words:
        return [full_text] if full_text.strip() else []

    windows = []
    for start in range(0, len(words), stride):
        chunk = " ".join(words[start : start + window_words])
        if chunk.strip():
            windows.append(chunk)
        if start + window_words >= len(words):
            break

    q_tokens = _tokenize(query)
    if not q_tokens or not windows:
        return windows[:top_k]

    tokenized_docs = [_tokenize(w) for w in windows]
    N = len(tokenized_docs)
    avgdl = sum(len(d) for d in tokenized_docs) / max(1, N)
    df = Counter(tok for doc in tokenized_docs for tok in set(doc))

    k1, b = 1.5, 0.75
    scored = []
    for idx, doc_tokens in enumerate(tokenized_docs):
        tf = Counter(doc_tokens)
        dl = len(doc_tokens)
        score = 0.0
        for qt in q_tokens:
            if qt not in tf:
                continue
            idf = math.log(1.0 + (N - df[qt] + 0.5) / (df[qt] + 0.5))
            num = tf[qt] * (k1 + 1.0)
            den = tf[qt] + k1 * (1.0 - b + b * (dl / max(1.0, avgdl)))
            score += idf * (num / den)
        scored.append((score, idx, windows[idx]))

    scored.sort(key=lambda x: (-x[0], x[1]))
    top = [w for s, _, w in scored[:top_k] if s > 0.0]
    return top if top else windows[:1]

def _infer_provenance(source_label):
    """
    Deterministically caps max credibility 'e' from path/URL provenance,
    using exact hostname suffix verification for URLs so spoofed domains
    (e.g. fake-congress-news.com) cannot claim e = 1.0.
    """
    low = source_label.lower().strip()
    if low.startswith(("http://", "https://")):
        parsed = urllib.parse.urlparse(low)
        host = (parsed.hostname or "").lower()
        org = host or low
        if host.endswith((".gov", ".mil")) or host in ("un.org", "worldbank.org", "imf.org"):
            return 1.0, org
        if host.endswith(".edu") or any(
            host == d or host.endswith("." + d)
            for d in ("reuters.com", "apnews.com", "courtlistener.com")
        ):
            return 0.5, org
        return 0.0, org

    norm_path = low.replace(chr(92), "/")
    org = pathlib.Path(source_label).stem.lower()
    if any(k in norm_path for k in ("/primary/", "statute", "docket", "sec.gov", "doj.gov", "uscourts")):
        return 1.0, org
    if any(k in norm_path for k in ("/wire/", "reuters", "apnews", "witness", "transcript")):
        return 0.5, org
    return 0.0, org

def ingest_raw_inputs(question, docs_dir=None, urls=None, top_k_per_doc=2):
    """Loads local files (.txt/.md/.json/.csv/.html/.pdf) and/or URLs and extracts top BM25 passages."""
    passages = []
    if docs_dir:
        root = pathlib.Path(docs_dir)
        for path in sorted(root.rglob("*")):
            if not path.is_file():
                continue
            ext = path.suffix.lower()
            if ext == ".pdf":
                text = _extract_pdf_text(path.read_bytes())
            elif ext in (".txt", ".md", ".json", ".csv", ".html", ".htm"):
                text = _clean_text(
                    path.read_text(encoding="utf-8", errors="ignore"),
                    is_html=ext in (".html", ".htm"),
                )
            else:
                continue
            if text:
                max_e, org = _infer_provenance(str(path))
                for w in extract_top_bm25_windows(question, text, top_k=top_k_per_doc):
                    passages.append({"label": str(path), "text": w, "max_e": max_e, "parent_org": org})

    for url in (urls or []):
        req = urllib.request.Request(url, headers={"User-Agent": "AI-Cross-Check-Protocol/2.0"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw_bytes = resp.read()
        if url.lower().split("?")[0].endswith(".pdf") or raw_bytes[:5] == b"%PDF-":
            text = _extract_pdf_text(raw_bytes)
        else:
            text = _clean_text(raw_bytes.decode("utf-8", errors="ignore"), is_html=True)
        if text:
            max_e, org = _infer_provenance(url)
            for w in extract_top_bm25_windows(question, text, top_k=top_k_per_doc):
                passages.append({"label": url, "text": w, "max_e": max_e, "parent_org": org})

    return passages

def ai_extract_receipts(question, raw_items, model="llama3.1"):
    """
    Lets the local LLM read retrieved passages, tag 'aff'/'ref' stance, and pull verbatim quotes,
    enforcing a sentence-boundary substring lock so the AI cannot fabricate or truncate evidence.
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

        # Sentence-Boundary Substring Lock: rejects mid-sentence truncation or fabricated quotes
        src_low = item["text"].lower()
        q_low = quote.lower()
        idx_pos = src_low.find(q_low)
        if idx_pos == -1:
            continue
        before_ok = idx_pos == 0 or (
            idx_pos >= 2 and src_low[idx_pos - 1] == " " and src_low[idx_pos - 2] in ".!?\"'"
        )
        end_pos = idx_pos + len(q_low)
        after_ok = end_pos == len(src_low) or src_low[end_pos] in ".!?\"'"
        if not (before_ok and after_ok):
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
    """End-to-end autonomous pipeline: BM25 Retrieve -> AI Extract -> Math Gate -> Plain-English Answer."""
    cell = LivingFactCell(db_path)
    raw_items = ingest_raw_inputs(question, docs_dir=docs_dir, urls=urls)
    sources = ai_extract_receipts(question, raw_items, model=model)

    verdict = local_auditor.audit_claim_local(
        claim=question,
        sources=sources,
        model=model,
        fact_cell=cell,
        topic=topic,
        auto_bond=True,
    )

    v_label = verdict["V"]
    if v_label == "TRUE":
        headline = f"Yes - verified primary records confirm this ({verdict['b_T']*100:.1f}% belief confidence)."
    elif v_label == "FALSE":
        headline = f"No - verified primary records refute this ({verdict['b_F']*100:.1f}% refutation confidence)."
    elif v_label in ("PARTIAL", "CONTESTED"):
        headline = f"It's mixed - credible records exist on both sides (True: {verdict['b_T']*100:.1f}%, False: {verdict['b_F']*100:.1f}%)."
    else:
        headline = f"Unproven - there aren't enough independent primary records yet to confirm or deny this (Uncertainty: {verdict['u']*100:.1f}%)."

    clean_summary = re.sub(r"\[DOC_\d+\]", "", verdict["summary"]).strip()
    return {
        "plain_english_answer": f"{headline}\n\n{clean_summary}",
        "audit_receipt": verdict,
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Autonomous AI Cross-Check Protocol v2.0 Runner")
    ap.add_argument("question", help="Plain-English question or claim to audit")
    ap.add_argument("--docs", default=None, help="Directory of local .txt/.md/.html/.csv/.json/.pdf files")
    ap.add_argument("--url", action="append", default=list(), help="URL to fetch and audit (repeatable)")
    ap.add_argument("--topic", default="general", help="Exact topic key in LivingFactCell")
    ap.add_argument("--db", default="living_facts.db", help="SQLite database path")
    ap.add_argument("--model", default="llama3.1", help="Local Ollama / OpenAI-compatible model name")
    args = ap.parse_args()

    out = ask_protocol(args.question, docs_dir=args.docs, urls=args.url, topic=args.topic, db_path=args.db, model=args.model)
    print(out["plain_english_answer"])
    print("\n--- DETERMINISTIC RECEIPT ---")
    print(json.dumps(out["audit_receipt"], indent=2))
