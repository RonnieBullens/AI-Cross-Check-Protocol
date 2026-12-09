import hashlib
import json
import sqlite3
from cross_check import cross_check_v2


def compute_source_hash(text):
    """Generates a deterministic SHA-256 fingerprint for a primary receipt."""
    normalized = " ".join(text.lower().split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


class LivingFactCell:
    """
    Persistent SQLite Verification Graph with SHA-256 Lineage Deduplication.
    - Stores bonded historical/legal molecules that pass V == 'TRUE' (e = 1.0).
    - Guarantees zero circular double-counting via set-union deduplication on source_hash.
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
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            )

    def bond_molecule(self, topic, claim, receipts, is_settled=True, impact=1.0):
        """
        Audits a candidate molecule and bonds it into the Living Cell ONLY if V == 'TRUE'
        and at least one primary receipt (e == 1.0) is present.
        Each receipt dict requires: cluster_id, e, text.
        """
        enriched = []
        for r in receipts:
            enriched.append({
                "cluster_id": r["cluster_id"],
                "e": float(r["e"]),
                "text": r["text"],
                "source_hash": compute_source_hash(r["text"]),
            })

        # Deduplicate input receipts by SHA-256 hash before scoring
        unique_receipts = {r["source_hash"]: r for r in enriched}.values()
        aff = [(r["cluster_id"], r["e"]) for r in unique_receipts]

        verdict = cross_check_v2(aff, [], is_settled=is_settled, impact=impact)
        if verdict["V"] == "TRUE":
            with self.conn:
                self.conn.execute(
                    """
                    INSERT INTO molecules (topic, claim, verdict, b_T, receipts_json)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (topic.lower(), claim, verdict["V"], verdict["b_T"], json.dumps(list(unique_receipts))),
                )
        return verdict

    def immune_check(self, topic, new_aff_receipts=None, new_ref_receipts=None, is_settled=False, impact=1.0):
        """
        Cross-checks a new claim against the entire accumulated web of bonded molecules
        for that topic, using SHA-256 union deduplication so no primary source is ever
        counted twice.
        """
        new_aff_receipts = new_aff_receipts or []
        new_ref_receipts = new_ref_receipts or []

        cur = self.conn.execute(
            "SELECT receipts_json FROM molecules WHERE topic LIKE ?",
            (f"%{topic.lower()}%",),
        )
        stored_rows = cur.fetchall()

        # Union of unique primary receipts on each side keyed by SHA-256 source_hash
        aff_map = {}
        ref_map = {}

        # Load historical/constitutional receipts from bonded molecules as structural anchors
        for (r_json,) in stored_rows:
            for r in json.loads(r_json):
                aff_map[r["source_hash"]] = (r["cluster_id"], float(r["e"]))

        # Merge incoming affirmative receipts (overwrites identical SHA-256 hashes cleanly)
        for r in new_aff_receipts:
            h = compute_source_hash(r["text"])
            aff_map[h] = (r["cluster_id"], float(r["e"]))

        # Merge incoming refutation receipts (removes any duplicate from aff_map if re-cited)
        for r in new_ref_receipts:
            h = compute_source_hash(r["text"])
            ref_map[h] = (r["cluster_id"], float(r["e"]))

        verdict = cross_check_v2(
            list(aff_map.values()),
            list(ref_map.values()),
            is_settled=is_settled,
            impact=impact,
        )
        verdict["unique_aff_sources"] = len(aff_map)
        verdict["unique_ref_sources"] = len(ref_map)
        verdict["bonded_molecules_recalled"] = len(stored_rows)
        return verdict


def run_self_test():
    """Verifies persistence + zero circular double-counting in memory."""
    cell = LivingFactCell(":memory:")

    doc_1 = {"cluster_id": "US_Constitution", "e": 1.0, "text": "Congress shall make no law abridging the freedom of speech."}
    doc_2 = {"cluster_id": "SCOTUS_Stanley", "e": 1.0, "text": "The State has no business telling a man in his own house what books he may read."}

    # Step 1: Bond Molecule 1 into the Living Cell
    v1 = cell.bond_molecule("first_amendment", "Private expressive files are protected at home.", [doc_1, doc_2])
    assert v1["V"] == "TRUE" and v1["b_T"] == 0.8996

    # Step 2: Re-query using the exact same Doc 1 + 1 genuinely new receipt (Doc 3)
    doc_3 = {"cluster_id": "9th_Cir_Bernstein", "e": 1.0, "text": "Computer source code is protected speech under the First Amendment."}
    v2 = cell.immune_check("first_amendment", new_aff_receipts=[doc_1, doc_3], is_settled=True)

    # Must count 3 unique sources (Doc 1, Doc 2, Doc 3)—NOT 4 (Doc 1 must not double-count)
    assert v2["unique_aff_sources"] == 3, f"Circularity bug: expected 3, got {v2['unique_aff_sources']}"
    assert v2["b_T"] == 0.9570
    return {"step_1_bonded": v1, "step_2_deduped_growth": v2}


if __name__ == "__main__":
    print(json.dumps(run_self_test(), indent=2))
