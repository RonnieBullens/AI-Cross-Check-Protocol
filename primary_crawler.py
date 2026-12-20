"""
primary_crawler.py — Zero-Dependency Primary-Receipt Crawler & Sovereign Indexer
Built under AI Cross-Check Protocol v2.0 (Rules 1, 3, & 6):
1. Strict Provenance Gate: Admits ONLY e >= 0.5 sources (.gov, .mil, courts, SEC, wire/academic).
   All e == 0.0 domains are rejected before network fetch or indexing.
2. Pure-Stdlib Feed & Sitemap Parser: Ingests RSS 2.0, Atom, and XML Sitemaps using
   xml.etree.ElementTree + urllib.request (zero pip dependencies).
3. Sovereign Local Memory: Cleans HTML/PDF payloads via auto_runner and indexes SHA-256
   deduplicated primary receipts directly into LivingFactCell + local JSONL archive.
"""

import argparse
import json
import pathlib
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

import auto_runner
from living_cell import LivingFactCell, compute_source_hash

DEFAULT_PRIMARY_FEEDS = {
    "federal_register": "https://federalregister.gov",
    "cisa_alerts": "https://cisa.gov",
    "scotus_opinions": "https://supremecourt.gov",
    "sec_litigation": "https://sec.gov",
}


def _strip_xml_ns(tag):
    """Strips XML namespace URI from an ElementTree tag."""
    return tag.split("}", 1)[-1] if "}" in tag else tag


def parse_feed_or_sitemap_urls(xml_bytes, max_urls=50):
    """
    Parses RSS 2.0 (<item><link>), Atom (<entry><link href=...>), or XML Sitemap (<url><loc>)
    entries using pure-Python stdlib ElementTree.
    """
    if not xml_bytes:
        return list()
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        return list()

    urls = list()
    seen = set()
    for elem in root.iter():
        tag = _strip_xml_ns(elem.tag).lower()
        candidate = ""
        if tag in ("loc", "link"):
            candidate = (elem.attrib.get("href") or elem.text or "").strip()
        if candidate.startswith(("http://", "https://")) and candidate not in seen:
            seen.add(candidate)
            urls.append(candidate)
            if len(urls) >= max_urls:
                break
    return urls


def filter_verified_primary_urls(urls, min_e=0.5):
    """
    Enforces Rule 3 Provenance Priority before fetching:
    Rejects any URL whose canonical provenance score is below `min_e` (blocks all e == 0.0 spam).
    """
    verified = list()
    for url in urls:
        e_score, org = auto_runner._infer_provenance(url)
        if e_score >= min_e:
            verified.append((url, e_score, org))
    verified.sort(key=lambda item: (-item[1], item[0]))
    return verified


def crawl_primary_urls(
    urls,
    topic="general_primary",
    db_path="sovereign_facts.db",
    archive_jsonl="primary_corpus.jsonl",
    min_e=0.5,
    delay_sec=0.25,
    timeout=20,
    fetcher=None,
):
    """
    Fetches verified primary URLs (e >= min_e), cleans HTML/PDF text, deduplicates via SHA-256,
    and indexes primary receipts into LivingFactCell + an append-only JSONL corpus.
    """
    admitted = filter_verified_primary_urls(urls, min_e=min_e)
    cell = LivingFactCell(db_path)
    out_jsonl = pathlib.Path(archive_jsonl)
    existing_hashes = set()
    if out_jsonl.exists():
        for line in out_jsonl.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.strip():
                try:
                    existing_hashes.add(json.loads(line).get("source_hash", ""))
                except json.JSONDecodeError:
                    continue

    ingested = list()
    skipped_unverified = len(urls) - len(admitted)
    skipped_duplicate = 0

    for idx, (url, e_score, org) in enumerate(admitted):
        if idx > 0 and delay_sec > 0.0:
            time.sleep(delay_sec)
        try:
            if fetcher is not None:
                raw_bytes, content_type = fetcher(url)
            else:
                req = urllib.request.Request(
                    url,
                    headers={"User-Agent": "AI-Cross-Check-Protocol-Crawler/2.0 (AGPLv3)"},
                )
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    content_type = resp.headers.get("Content-Type", "")
                    raw_bytes = resp.read(2_000_000)
        except Exception:
            continue

        is_pdf = "pdf" in content_type.lower() or url.lower().endswith(".pdf")
        if is_pdf:
            clean_text = auto_runner._extract_pdf_text(raw_bytes)
        else:
            decoded = raw_bytes.decode("utf-8", errors="ignore")
            clean_text = auto_runner._clean_text(decoded, is_html=True)

        clean_text = re.sub(r"\s+", " ", clean_text).strip()
        if len(clean_text) < 80:
            continue

        src_hash = compute_source_hash(clean_text)
        if src_hash in existing_hashes:
            skipped_duplicate += 1
            continue
        existing_hashes.add(src_hash)

        record = {
            "source_hash": src_hash,
            "topic": topic,
            "url": url,
            "parent_org": org,
            "e": e_score,
            "text": clean_text[:12000],
        }
        with out_jsonl.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

        ingested.append(record)

    bonded_status = "INSUFFICIENT_PRIMARY_PAIR"
    primary_docs = [
        {"cluster_id": r["parent_org"], "parent_org": r["parent_org"], "e": r["e"], "text": r["text"]}
        for r in ingested
        if r["e"] == 1.0
    ]
    if len(primary_docs) >= 2:
        bond_res = cell.bond_molecule(topic, f"Verified primary records for {topic}", primary_docs[:6])
        bonded_status = bond_res["V"]

    return {
        "topic": topic,
        "urls_submitted": len(urls),
        "urls_admitted_provenance": len(admitted),
        "urls_rejected_low_provenance": skipped_unverified,
        "records_ingested": len(ingested),
        "duplicates_skipped": skipped_duplicate,
        "living_cell_bond_status": bonded_status,
        "archive_path": str(out_jsonl),
        "db_path": db_path,
    }


def crawl_feed_and_index(
    feed_url,
    topic="general_primary",
    max_urls=25,
    db_path="sovereign_facts.db",
    archive_jsonl="primary_corpus.jsonl",
    fetcher=None,
):
    """Fetches an official RSS/Atom/Sitemap XML feed and crawls its admitted primary links."""
    if fetcher is not None:
        xml_bytes, _ = fetcher(feed_url)
    else:
        req = urllib.request.Request(
            feed_url,
            headers={"User-Agent": "AI-Cross-Check-Protocol-Crawler/2.0 (AGPLv3)"},
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            xml_bytes = resp.read(2_000_000)

    extracted_urls = parse_feed_or_sitemap_urls(xml_bytes, max_urls=max_urls)
    return crawl_primary_urls(
        extracted_urls,
        topic=topic,
        db_path=db_path,
        archive_jsonl=archive_jsonl,
        fetcher=fetcher,
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="AI Cross-Check Protocol v2.0 Primary-Receipt Crawler")
    ap.add_argument("--feed", default="federal_register", help="Feed preset key or custom XML/RSS/Sitemap URL")
    ap.add_argument("--topic", default="federal_policy", help="Topic slug for LivingFactCell indexing")
    ap.add_argument("--max-urls", type=int, default=15, help="Maximum URLs to crawl from feed")
    ap.add_argument("--db", default="sovereign_facts.db", help="SQLite LivingFactCell database path")
    ap.add_argument("--archive", default="primary_corpus.jsonl", help="Append-only JSONL archive path")
    args = ap.parse_args()

    target_feed = DEFAULT_PRIMARY_FEEDS.get(args.feed, args.feed)
    summary = crawl_feed_and_index(
        target_feed,
        topic=args.topic,
        max_urls=args.max_urls,
        db_path=args.db,
        archive_jsonl=args.archive,
    )
    print(json.dumps(summary, indent=2))
