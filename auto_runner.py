import argparse
import os
from collections import Counter
import html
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
        self.chunks = list()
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
    Best-effort only — many modern PDFs use encodings or structures this will miss.
    """
    chunks = list()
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
    words = full_text.split()
    if len(words) <= window_words:
        return [full_text] if full_text.strip() else list()

    windows = list()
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
    scored = list()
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
    low = source_label.lower().strip()
    if low.startswith(("http://", "https://")):
        parsed = urllib.parse.urlparse(low)
        host = (parsed.hostname or "").lower()
        org = host or low
        if host.endswith((".gov", ".mil")) or host in ("un.org", "worldbank.org", "imf.org"):
            return 1.0, org
        if host.endswith(".edu") or any(
            host == d or host.endswith("." + d)
            for d in ("reuters.com", "apnews.com", "courtlistener.com", "arxiv.org")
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


def build_dual_hypothesis_queries(question, model="llama3.1"):
    prompt = (
        f"Generate two neutral, keyword-focused web search queries to test both sides of: '{question}'.\n"
        f"Return JSON with keys:\n"
        f"- 'aff_query': search terms to find primary records supporting the claim\n"
        f"- 'ref_query': search terms to find primary records refuting or contradicting the claim"
    )
    raw = local_auditor.call_local_llm(prompt, model=model, json_mode=True)
    try:
        match = re.search(r"\{.*\}", raw, re.DOTALL)
        parsed = json.loads(match.group(0) if match else raw)
        aff_q = str(parsed.get("aff_query", "")).strip() or f"{question} official record"
        ref_q = str(parsed.get("ref_query", "")).strip() or f"{question} refuted contradicted"
    except Exception:
        aff_q = f"{question} primary record"
        ref_q = f"{question} contradiction refuted"
    return {"aff": aff_q, "ref": ref_q}


def _extract_core_keywords(query):
    """Extracts high-signal keywords and numbers for query-ladder fallback retries."""
    stop = {"the", "and", "for", "with", "that", "this", "from", "was", "were", "did", "does", "have", "has", "are"}
    tokens = [w for w in re.findall(r"[a-zA-Z0-9]+", query) if len(w) > 2 and w.lower() not in stop]
    return " ".join(tokens[:6]) or query.strip()


def _parse_search_links(page_html, seen):
    """Extracts and provenance-ranks external URLs from search result HTML."""
    candidates = list()
    for raw_href in re.findall(r'href=["\']([^"\']+)["\']', page_html, re.IGNORECASE):
        href = html.unescape(raw_href).strip()
        if "uddg=" in href:
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
            if "uddg" in qs and qs["uddg"]:
                href = urllib.parse.unquote(qs["uddg"][0])
        if not href.startswith(("http://", "https://")):
            continue
        parsed = urllib.parse.urlparse(href)
        host = (parsed.hostname or "").lower()
        if not host or "duckduckgo.com" in host or href in seen:
            continue
        seen.add(href)
        prov_e, _ = _infer_provenance(href)
        candidates.append((prov_e, len(candidates), href))
    candidates.sort(key=lambda item: (-item[0], item[1]))
    return [url for _, _, url in candidates]


def _query_commercial_search_api(search_query, max_urls=6):
    """
    Optional commercial / self-hosted search (zero external dependencies).
    Priority: BRAVE_API_KEY → SEARXNG_URL → SEARCH_API_URL.
    Results are provenance-ranked (.gov/.mil float to top) before return.
    Returns [] on any failure so DuckDuckGo HTML/Lite remains the zero-config fallback.
    """
    brave_key = os.environ.get("BRAVE_API_KEY", "").strip()
    searxng_url = os.environ.get("SEARXNG_URL", "").strip()
    generic_url = os.environ.get("SEARCH_API_URL", "").strip()
    generic_key = os.environ.get("SEARCH_API_KEY", "").strip()

    raw_urls = []
    headers = {"User-Agent": "AI-Cross-Check-Protocol/2.0", "Accept": "application/json"}

    # Brave Search API
    if brave_key:
        brave_endpoint = f"https://api.search.brave.com/res/v1/web/search?q={urllib.parse.quote_plus(search_query)}&count={max_urls}"
        req = urllib.request.Request(brave_endpoint, headers={**headers, "X-Subscription-Token": brave_key})
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            for item in data.get("web", {}).get("results", []):
                url = item.get("url")
                if url and url.startswith(("http://", "https://")) and url not in raw_urls:
                    raw_urls.append(url)
        except Exception:
            pass

    # SearXNG JSON endpoint
    if not raw_urls and searxng_url:
        sep = "&" if "?" in searxng_url else "?"
        full = f"{searxng_url.rstrip('/')}{sep}q={urllib.parse.quote_plus(search_query)}&format=json"
        req = urllib.request.Request(full, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            for item in data.get("results", []):
                url = item.get("url") or item.get("link")
                if url and url.startswith(("http://", "https://")) and url not in raw_urls:
                    raw_urls.append(url)
        except Exception:
            pass

    # Generic SEARCH_API_URL fallback
    if not raw_urls and generic_url:
        sep = "&" if "?" in generic_url else "?"
        full = f"{generic_url}{sep}q={urllib.parse.quote_plus(search_query)}&format=json"
        if generic_key and "api_key=" not in full and "key=" not in full:
            full += f"&api_key={urllib.parse.quote_plus(generic_key)}"
        req_headers = dict(headers)
        if generic_key:
            req_headers["Authorization"] = f"Bearer {generic_key}"
            req_headers["X-API-Key"] = generic_key
        req = urllib.request.Request(full, headers=req_headers)
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            results = data.get("results") or data.get("web", {}).get("results") or data.get("organic") or []
            for item in results:
                if isinstance(item, dict):
                    url = item.get("url") or item.get("link") or item.get("href")
                    if url and url.startswith(("http://", "https://")) and url not in raw_urls:
                        raw_urls.append(url)
        except Exception:
            pass

    if not raw_urls:
        return []

    # Provenance-rank exactly like _parse_search_links
    candidates = []
    for idx, url in enumerate(raw_urls):
        prov_e, _ = _infer_provenance(url)
        candidates.append((prov_e, idx, url))
    candidates.sort(key=lambda item: (-item[0], item[1]))
    return [url for _, _, url in candidates][:max_urls]


def _query_search_backends(search_query, max_urls=6):
    """
    Search ladder:
    1. Optional commercial / self-hosted API (BRAVE_API_KEY, SEARXNG_URL, or SEARCH_API_URL) with provenance ranking.
    2. DuckDuckGo HTML + Lite HTML failover (zero-config default).
    """
    commercial = _query_commercial_search_api(search_query, max_urls=max_urls)
    if commercial:
        return commercial[:max_urls]

    encoded_q = urllib.parse.quote_plus(search_query)
    ddg_host = "duckduckgo.com"
    endpoints = (
        f"https://html.{ddg_host}/html/?q={encoded_q}",
        f"https://lite.{ddg_host}/lite/?q={encoded_q}",
    )
    seen = set()
    collected = list()
    for endpoint in endpoints:
        req = urllib.request.Request(
            endpoint,
            headers={"User-Agent": "Mozilla/5.0 (compatible; AI-Cross-Check-Protocol/2.0)"},
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                page_html = resp.read().decode("utf-8", errors="ignore")
        except Exception:
            continue
        for url in _parse_search_links(page_html, seen):
            if url not in collected:
                collected.append(url)
        if len(collected) >= max_urls:
            break
    return collected[:max_urls]


def _fetch_ddg_urls(search_query, max_urls=6):
    """
    3-tier self-healing search ladder:
    1. Exact neutral hypothesis query
    2. Core keyword + number distillation
    3. Direct primary-domain fallback (site:gov OR site:courtlistener.com)
    """
    core_kw = _extract_core_keywords(search_query)
    ladder = [search_query]
    if core_kw and core_kw.lower() != search_query.lower():
        ladder.append(core_kw)
    if core_kw:
        ladder.append(f"site:gov OR site:courtlistener.com {core_kw}")

    merged = list()
    for attempt_q in ladder:
        for url in _query_search_backends(attempt_q, max_urls=max_urls):
            if url not in merged:
                merged.append(url)
        if len(merged) >= max_urls:
            break
    return merged[:max_urls]


def discover_receipt_urls(question, model="llama3.1", max_urls_per_stance=6):
    queries = build_dual_hypothesis_queries(question, model=model)
    aff_urls = _fetch_ddg_urls(queries["aff"], max_urls=max_urls_per_stance)
    ref_urls = _fetch_ddg_urls(queries["ref"], max_urls=max_urls_per_stance)

    merged = list()
    for url in aff_urls + ref_urls:
        if url not in merged:
            merged.append(url)
    return merged, queries


def ingest_raw_inputs(
    question,
    docs_dir=None,
    urls=None,
    auto_search=False,
    top_k_per_doc=2,
    max_live_docs=6,
    model="llama3.1",
):
    passages = list()
    queries_run = dict()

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

    target_urls = list(urls or list())
    if auto_search:
        discovered_urls, queries_run = discover_receipt_urls(question, model=model)
        for found_url in discovered_urls:
            if found_url not in target_urls:
                target_urls.append(found_url)

    successful_downloads = 0
    for url in target_urls:
        if successful_downloads >= max_live_docs:
            break
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "AI-Cross-Check-Protocol/2.0"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                raw_bytes = resp.read()
        except Exception:
            continue
        if url.lower().split("?")[0].endswith(".pdf") or raw_bytes[:5] == b"%PDF-":
            text = _extract_pdf_text(raw_bytes)
        else:
            text = _clean_text(raw_bytes.decode("utf-8", errors="ignore"), is_html=True)
        if text:
            successful_downloads += 1
            max_e, org = _infer_provenance(url)
            for w in extract_top_bm25_windows(question, text, top_k=top_k_per_doc):
                passages.append({"label": url, "text": w, "max_e": max_e, "parent_org": org})

    return passages, queries_run


def ai_extract_receipts(question, raw_items, model="llama3.1"):
    structured_sources = list()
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

        src_low = item["text"].lower()
        q_low = quote.lower()
        boundary_pattern = (
            r"(?:^|[.!?:\"']\s+)"
            + re.escape(q_low)
            + r"(?:$|(?<=[.!?:\"'])\s+)"
        )

        if not re.search(boundary_pattern, src_low):
            continue
        if local_auditor.has_stance_polarity_conflict(question, quote, stance):
            continue

        structured_sources.append({
            "id": f"DOC_{idx}",
            "parent_org": item["parent_org"],
            "stance": stance,
            "e": local_auditor.cap_quoted_hearsay_weight(quote, item["max_e"]),
            "text": quote,
        })

    return structured_sources


def ask_protocol(
    question,
    docs_dir=None,
    urls=None,
    auto_search=False,
    topic="general",
    db_path="living_facts.db",
    model="llama3.1",
):
    cell = LivingFactCell(db_path)
    raw_items, queries_run = ingest_raw_inputs(
        question,
        docs_dir=docs_dir,
        urls=urls,
        auto_search=auto_search,
        model=model,
    )
    sources = ai_extract_receipts(question, raw_items, model=model)
    dual_ok = (not auto_search) or bool(queries_run.get("aff") and queries_run.get("ref"))

    verdict = local_auditor.audit_claim_local(
        claim=question,
        sources=sources,
        model=model,
        fact_cell=cell,
        topic=topic,
        auto_bond=True,
        dual_search_verified=dual_ok,
    )

    verdict["retrieval_audit"] = {
        "dual_search_executed": bool(auto_search),
        "dual_search_verified": dual_ok,
        "queries_run": queries_run,
        "aff_receipts_found": sum(1 for s in sources if s["stance"] == "aff"),
        "ref_receipts_found": sum(1 for s in sources if s["stance"] == "ref"),
    }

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


def re_audit_bonded_molecules(db_path="living_facts.db", auto_search=True, model="llama3.1"):
    """
    Autonomous self-advancement loop:
    Iterates through every bonded molecule in LivingFactCell, runs a fresh symmetric dual-hypothesis
    search (Q_aff vs. Q_ref), and invokes immune_check() so any newly discovered primary defeats
    prune obsolete claims and update domain track-record penalties automatically.
    """
    cell = LivingFactCell(db_path)
    cur = cell.conn.cursor()
    cur.execute("SELECT DISTINCT topic, canonical_claim FROM molecules")
    rows = cur.fetchall()

    audit_log = []
    for topic, canonical_claim in rows:
        result = ask_protocol(
            question=canonical_claim,
            auto_search=auto_search,
            topic=topic,
            db_path=db_path,
            model=model,
        )
        receipt = result["audit_receipt"]
        audit_log.append({
            "topic": topic,
            "claim": canonical_claim,
            "new_V": receipt["V"],
            "b_T": receipt["b_T"],
            "b_F": receipt["b_F"],
            "defeated_sources_pruned": receipt.get("defeated_sources_pruned", 0),
        })
    return audit_log


# Optional CLI entry point (matches README usage)
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="AI Cross-Check Protocol autonomous runner")
    parser.add_argument("question", help="Plain-English claim or question")
    parser.add_argument("--docs", default=None, help="Local folder of primary documents")
    parser.add_argument("--urls", nargs="*", default=None, help="Explicit URLs to ingest")
    parser.add_argument("--auto-search", action="store_true", help="Enable dual-hypothesis web search")
    parser.add_argument("--topic", default="general")
    parser.add_argument("--db", default="living_facts.db")
    parser.add_argument("--model", default="llama3.1")
    args = parser.parse_args()

    result = ask_protocol(
        args.question,
        docs_dir=args.docs,
        urls=args.urls,
        auto_search=args.auto_search,
        topic=args.topic,
        db_path=args.db,
        model=args.model,
    )
    print(json.dumps(result, indent=2))
import os
from collections import Counter
import html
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
        self.chunks = list()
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
    Best-effort only — many modern PDFs use encodings or structures this will miss.
    """
    chunks = list()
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
    words = full_text.split()
    if len(words) <= window_words:
        return [full_text] if full_text.strip() else list()

    windows = list()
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
    scored = list()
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
    low = source_label.lower().strip()
    if low.startswith(("http://", "https://")):
        parsed = urllib.parse.urlparse(low)
        host = (parsed.hostname or "").lower()
        org = host or low
        if host.endswith((".gov", ".mil")) or host in ("un.org", "worldbank.org", "imf.org"):
            return 1.0, org
        if host.endswith(".edu") or any(
            host == d or host.endswith("." + d)
            for d in ("reuters.com", "apnews.com", "courtlistener.com", "arxiv.org")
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


def build_dual_hypothesis_queries(question, model="llama3.1"):
    prompt = (
        f"Generate two neutral, keyword-focused web search queries to test both sides of: '{question}'.\n"
        f"Return JSON with keys:\n"
        f"- 'aff_query': search terms to find primary records supporting the claim\n"
        f"- 'ref_query': search terms to find primary records refuting or contradicting the claim"
    )
    raw = local_auditor.call_local_llm(prompt, model=model, json_mode=True)
    try:
        match = re.search(r"\{.*\}", raw, re.DOTALL)
        parsed = json.loads(match.group(0) if match else raw)
        aff_q = str(parsed.get("aff_query", "")).strip() or f"{question} official record"
        ref_q = str(parsed.get("ref_query", "")).strip() or f"{question} refuted contradicted"
    except Exception:
        aff_q = f"{question} primary record"
        ref_q = f"{question} contradiction refuted"
    return {"aff": aff_q, "ref": ref_q}


def _extract_core_keywords(query):
    """Extracts high-signal keywords and numbers for query-ladder fallback retries."""
    stop = {"the", "and", "for", "with", "that", "this", "from", "was", "were", "did", "does", "have", "has", "are"}
    tokens = [w for w in re.findall(r"[a-zA-Z0-9]+", query) if len(w) > 2 and w.lower() not in stop]
    return " ".join(tokens[:6]) or query.strip()


def _parse_search_links(page_html, seen):
    """Extracts and provenance-ranks external URLs from search result HTML."""
    candidates = list()
    for raw_href in re.findall(r'href=["\']([^"\']+)["\']', page_html, re.IGNORECASE):
        href = html.unescape(raw_href).strip()
        if "uddg=" in href:
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
            if "uddg" in qs and qs["uddg"]:
                href = urllib.parse.unquote(qs["uddg"][0])
        if not href.startswith(("http://", "https://")):
            continue
        parsed = urllib.parse.urlparse(href)
        host = (parsed.hostname or "").lower()
        if not host or "duckduckgo.com" in host or href in seen:
            continue
        seen.add(href)
        prov_e, _ = _infer_provenance(href)
        candidates.append((prov_e, len(candidates), href))
    candidates.sort(key=lambda item: (-item[0], item[1]))
    return [url for _, _, url in candidates]


def _query_commercial_search_api(search_query, max_urls=6):
    """
    Optional commercial / self-hosted search (zero external dependencies).
    Priority: BRAVE_API_KEY → SEARXNG_URL → SEARCH_API_URL.
    Results are provenance-ranked (.gov/.mil float to top) before return.
    Returns [] on any failure so DuckDuckGo HTML/Lite remains the zero-config fallback.
    """
    brave_key = os.environ.get("BRAVE_API_KEY", "").strip()
    searxng_url = os.environ.get("SEARXNG_URL", "").strip()
    generic_url = os.environ.get("SEARCH_API_URL", "").strip()
    generic_key = os.environ.get("SEARCH_API_KEY", "").strip()

    raw_urls = []
    headers = {"User-Agent": "AI-Cross-Check-Protocol/2.0", "Accept": "application/json"}

    # Brave Search API
    if brave_key:
        brave_endpoint = f"https://api.search.brave.com/res/v1/web/search?q={urllib.parse.quote_plus(search_query)}&count={max_urls}"
        req = urllib.request.Request(brave_endpoint, headers={**headers, "X-Subscription-Token": brave_key})
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            for item in data.get("web", {}).get("results", []):
                url = item.get("url")
                if url and url.startswith(("http://", "https://")) and url not in raw_urls:
                    raw_urls.append(url)
        except Exception:
            pass

    # SearXNG JSON endpoint
    if not raw_urls and searxng_url:
        sep = "&" if "?" in searxng_url else "?"
        full = f"{searxng_url.rstrip('/')}{sep}q={urllib.parse.quote_plus(search_query)}&format=json"
        req = urllib.request.Request(full, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            for item in data.get("results", []):
                url = item.get("url") or item.get("link")
                if url and url.startswith(("http://", "https://")) and url not in raw_urls:
                    raw_urls.append(url)
        except Exception:
            pass

    # Generic SEARCH_API_URL fallback
    if not raw_urls and generic_url:
        sep = "&" if "?" in generic_url else "?"
        full = f"{generic_url}{sep}q={urllib.parse.quote_plus(search_query)}&format=json"
        if generic_key and "api_key=" not in full and "key=" not in full:
            full += f"&api_key={urllib.parse.quote_plus(generic_key)}"
        req_headers = dict(headers)
        if generic_key:
            req_headers["Authorization"] = f"Bearer {generic_key}"
            req_headers["X-API-Key"] = generic_key
        req = urllib.request.Request(full, headers=req_headers)
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            results = data.get("results") or data.get("web", {}).get("results") or data.get("organic") or []
            for item in results:
                if isinstance(item, dict):
                    url = item.get("url") or item.get("link") or item.get("href")
                    if url and url.startswith(("http://", "https://")) and url not in raw_urls:
                        raw_urls.append(url)
        except Exception:
            pass

    if not raw_urls:
        return []

    # Provenance-rank exactly like _parse_search_links
    candidates = []
    for idx, url in enumerate(raw_urls):
        prov_e, _ = _infer_provenance(url)
        candidates.append((prov_e, idx, url))
    candidates.sort(key=lambda item: (-item[0], item[1]))
    return [url for _, _, url in candidates][:max_urls]


def _query_search_backends(search_query, max_urls=6):
    """
    Search ladder:
    1. Optional commercial / self-hosted API (BRAVE_API_KEY, SEARXNG_URL, or SEARCH_API_URL) with provenance ranking.
    2. DuckDuckGo HTML + Lite HTML failover (zero-config default).
    """
    commercial = _query_commercial_search_api(search_query, max_urls=max_urls)
    if commercial:
        return commercial[:max_urls]

    encoded_q = urllib.parse.quote_plus(search_query)
    ddg_host = "duckduckgo.com"
    endpoints = (
        f"https://html.{ddg_host}/html/?q={encoded_q}",
        f"https://lite.{ddg_host}/lite/?q={encoded_q}",
    )
    seen = set()
    collected = list()
    for endpoint in endpoints:
        req = urllib.request.Request(
            endpoint,
            headers={"User-Agent": "Mozilla/5.0 (compatible; AI-Cross-Check-Protocol/2.0)"},
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                page_html = resp.read().decode("utf-8", errors="ignore")
        except Exception:
            continue
        for url in _parse_search_links(page_html, seen):
            if url not in collected:
                collected.append(url)
        if len(collected) >= max_urls:
            break
    return collected[:max_urls]


def _fetch_ddg_urls(search_query, max_urls=6):
    """
    3-tier self-healing search ladder:
    1. Exact neutral hypothesis query
    2. Core keyword + number distillation
    3. Direct primary-domain fallback (site:gov OR site:courtlistener.com)
    """
    core_kw = _extract_core_keywords(search_query)
    ladder = [search_query]
    if core_kw and core_kw.lower() != search_query.lower():
        ladder.append(core_kw)
    if core_kw:
        ladder.append(f"site:gov OR site:courtlistener.com {core_kw}")

    merged = list()
    for attempt_q in ladder:
        for url in _query_search_backends(attempt_q, max_urls=max_urls):
            if url not in merged:
                merged.append(url)
        if len(merged) >= max_urls:
            break
    return merged[:max_urls]


def discover_receipt_urls(question, model="llama3.1", max_urls_per_stance=6):
    queries = build_dual_hypothesis_queries(question, model=model)
    aff_urls = _fetch_ddg_urls(queries["aff"], max_urls=max_urls_per_stance)
    ref_urls = _fetch_ddg_urls(queries["ref"], max_urls=max_urls_per_stance)

    merged = list()
    for url in aff_urls + ref_urls:
        if url not in merged:
            merged.append(url)
    return merged, queries


def ingest_raw_inputs(
    question,
    docs_dir=None,
    urls=None,
    auto_search=False,
    top_k_per_doc=2,
    max_live_docs=6,
    model="llama3.1",
):
    passages = list()
    queries_run = dict()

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

    target_urls = list(urls or list())
    if auto_search:
        discovered_urls, queries_run = discover_receipt_urls(question, model=model)
        for found_url in discovered_urls:
            if found_url not in target_urls:
                target_urls.append(found_url)

    successful_downloads = 0
    for url in target_urls:
        if successful_downloads >= max_live_docs:
            break
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "AI-Cross-Check-Protocol/2.0"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                raw_bytes = resp.read()
        except Exception:
            continue
        if url.lower().split("?")[0].endswith(".pdf") or raw_bytes[:5] == b"%PDF-":
            text = _extract_pdf_text(raw_bytes)
        else:
            text = _clean_text(raw_bytes.decode("utf-8", errors="ignore"), is_html=True)
        if text:
            successful_downloads += 1
            max_e, org = _infer_provenance(url)
            for w in extract_top_bm25_windows(question, text, top_k=top_k_per_doc):
                passages.append({"label": url, "text": w, "max_e": max_e, "parent_org": org})

    return passages, queries_run


def ai_extract_receipts(question, raw_items, model="llama3.1"):
    structured_sources = list()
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

        src_low = item["text"].lower()
        q_low = quote.lower()
        boundary_pattern = (
            r"(?:^|[.!?:\"']\s+)"
            + re.escape(q_low)
            + r"(?:$|(?<=[.!?:\"'])\s+)"
        )

        if not re.search(boundary_pattern, src_low):
            continue
        if local_auditor.has_stance_polarity_conflict(question, quote, stance):
            continue

        structured_sources.append({
            "id": f"DOC_{idx}",
            "parent_org": item["parent_org"],
            "stance": stance,
            "e": local_auditor.cap_quoted_hearsay_weight(quote, item["max_e"]),
            "text": quote,
        })

    return structured_sources


def ask_protocol(
    question,
    docs_dir=None,
    urls=None,
    auto_search=False,
    topic="general",
    db_path="living_facts.db",
    model="llama3.1",
):
    cell = LivingFactCell(db_path)
    raw_items, queries_run = ingest_raw_inputs(
        question,
        docs_dir=docs_dir,
        urls=urls,
        auto_search=auto_search,
        model=model,
    )
    sources = ai_extract_receipts(question, raw_items, model=model)
    dual_ok = (not auto_search) or bool(queries_run.get("aff") and queries_run.get("ref"))

    verdict = local_auditor.audit_claim_local(
        claim=question,
        sources=sources,
        model=model,
        fact_cell=cell,
        topic=topic,
        auto_bond=True,
        dual_search_verified=dual_ok,
    )

    verdict["retrieval_audit"] = {
        "dual_search_executed": bool(auto_search),
        "dual_search_verified": dual_ok,
        "queries_run": queries_run,
        "aff_receipts_found": sum(1 for s in sources if s["stance"] == "aff"),
        "ref_receipts_found": sum(1 for s in sources if s["stance"] == "ref"),
    }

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


# Optional CLI entry point (matches README usage)
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="AI Cross-Check Protocol autonomous runner")
    parser.add_argument("question", help="Plain-English claim or question")
    parser.add_argument("--docs", default=None, help="Local folder of primary documents")
    parser.add_argument("--urls", nargs="*", default=None, help="Explicit URLs to ingest")
    parser.add_argument("--auto-search", action="store_true", help="Enable dual-hypothesis web search")
    parser.add_argument("--topic", default="general")
    parser.add_argument("--db", default="living_facts.db")
    parser.add_argument("--model", default="llama3.1")
    args = parser.parse_args()

    result = ask_protocol(
        args.question,
        docs_dir=args.docs,
        urls=args.urls,
        auto_search=args.auto_search,
        topic=args.topic,
        db_path=args.db,
        model=args.model,
    )
    print(json.dumps(result, indent=2))
