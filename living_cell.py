import hashlib
import json
import sqlite3
from cross_check import cross_check_v2, _clean_prob

def compute_source_hash(text):
    """Generates a deterministic SHA-256 fingerprint for a primary receipt."""
    normalized = " ".join(text.lower().split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()

def _normalize_topic(topic):
    """Normalizes topic keys to prevent substring or wildcard SQL collisions."""
    return "_".join(topic.strip().lower().split())

class LivingFactCell:
    """
    Persistent SQLite Verification Graph with SHA-256 Lineage & Directed Defeat Pruning.
    - Bonds molecules ONLY when V == 'TRUE' and at least one e == 1.0 receipt exists.
    - Supports 'defeats_hashes' on e == 1.0 receipts so superseding laws/filings
      prune invalidated records instead of creating false CONTESTED ties.
    """

    def __init__(self, db_path="living_facts.db"):
        self.conn = sqlite3.connect(db_path)
        self._init_schema()

    def _init_schema(self):
        with self.conn:
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS molecules (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    topic TEXT NOT NULL,
                    claim TEXT NOT NULL,
                    verdict TEXT NOT NULL,
                    b_T REAL NOT NULL,
                    receipts_json TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(topic, claim)
                )
                """
            )
            self.conn.execute("CREATE INDEX IF NOT EXISTS idx_molecules_topic ON molecules(topic)")

    def bond_molecule(self, topic, claim, receipts, is_settled=True, impact=1.0):
        enriched = []
        for r in receipts:
            side = r.get("side", "aff")
            assert side in ("aff", "ref"), "Receipt side must be 'aff' or 'ref'"
            enriched.append({
                "cluster_id": r["cluster_id"],
                "e": _clean_prob(r["e"]),
                "side": side,
                "text": r["text"],
                "source_hash": compute_source_hash(r["text"]),
                "defeats": list(r.get("defeats", [])),
            })

        unique_receipts = list({r["source_hash"]: r for r in enriched}.values())
        defeated = {
            h for r in unique_receipts if r["e"] == 1.0 for h in r.get("defeats", [])
        }
        active_receipts = [r for r in unique_receipts if r["source_hash"] not in defeated]

        aff = [(r["cluster_id"], r["e"]) for r in active_receipts if r["side"] == "aff"]
        ref = [(r["cluster_id"], r["e"]) for r in active_receipts if r["side"] == "ref"]

        verdict = cross_check_v2(aff, ref, is_settled=is_settled, impact=impact)
        has_primary = any(r["e"] == 1.0 and r["side"] == "aff" for r in active_receipts)

        if verdict["V"] == "TRUE" and has_primary:
            norm_topic = _normalize_topic(topic)
            with self.conn:
                self.conn.execute(
                    """
                    INSERT INTO molecules (topic, claim, verdict, b_T, receipts_json)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(topic, claim) DO UPDATE SET
                        verdict = excluded.verdict,
                        b_T = excluded.b_T,
                        receipts_json = excluded.receipts_json
                    """,
                    (norm_topic, claim.strip(), verdict["V"], verdict["b_T"], json.dumps(unique_receipts)),
                )
        return verdict

    def immune_check(
        self,
        topic,
        new_aff_receipts=None,
        new_ref_receipts=None,
        stored_polarity="aff",
        is_settled=False,
        impact=1.0,
    ):
        assert stored_polarity in ("aff", "ref"), "stored_polarity must be 'aff' or 'ref'"
        new_aff_receipts = new_aff_receipts or []
        new_ref_receipts = new_ref_receipts or []

        norm_topic = _normalize_topic(topic)
        cur = self.conn.execute(
            "SELECT receipts_json FROM molecules WHERE topic = ?",
            (norm_topic,),
        )
        stored_rows = cur.fetchall()

        aff_map = {}
        ref_map = {}
        defeated_hashes = set()

        for (r_json,) in stored_rows:
            for r in json.loads(r_json):
                e_val = _clean_prob(r["e"])
                if e_val == 1.0:
                    defeated_hashes.update(r.get("defeats", []))
                orig_side = r.get("side", "aff")
                effective_side = orig_side if stored_polarity == "aff" else ("ref" if orig_side == "aff" else "aff")
                target = aff_map if effective_side == "aff" else ref_map
                target[r["source_hash"]] = (r["cluster_id"], e_val)

        for r in new_aff_receipts:
            h = compute_source_hash(r["text"])
            e_val = _clean_prob(r["e"])
            if e_val == 1.0:
                defeated_hashes.update(r.get("defeats", []))
            aff_map[h] = (r["cluster_id"], e_val)

        for r in new_ref_receipts:
            h = compute_source_hash(r["text"])
            e_val = _clean_prob(r["e"])
            if e_val == 1.0:
                defeated_hashes.update(r.get("defeats", []))
            ref_map[h] = (r["cluster_id"], e_val)

        # Prune any superseded receipt defeated by a verified e == 1.0 primary record
        aff_map = {h: v for h, v in aff_map.items() if h not in defeated_hashes}
        ref_map = {h: v for h, v in ref_map.items() if h not in defeated_hashes}

        verdict = cross_check_v2(
            list(aff_map.values()),
            list(ref_map.values()),
            is_settled=is_settled,
            impact=impact,
        )
        verdict["unique_aff_sources"] = len(aff_map)
        verdict["unique_ref_sources"] = len(ref_map)
        verdict["defeated_sources_pruned"] = len(defeated_hashes)
        verdict["bonded_molecules_recalled"] = len(stored_rows)
        verdict["aff_map"] = aff_map
        verdict["ref_map"] = ref_map
        return verdict
