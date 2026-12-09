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
    - Supports polarity ('aff' or 'ref') so stored anchors apply cleanly to inverted claims.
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

        unique_receipts = list({r["source_hash"]: r for r in enriched}.values())
        aff = [(r["cluster_id"], r["e"]) for r in unique_receipts]

        verdict = cross_check_v2(aff, [], is_settled=is_settled, impact=impact)
        if verdict["V"] == "TRUE":
            with self.conn:
                self.conn.execute(
                    """
                    INSERT INTO molecules (topic, claim, verdict, b_T, receipts_json)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (topic.lower(), claim, verdict["V"], verdict["b_T"], json.dumps(unique_receipts)),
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
        """
        Cross-checks a new claim against the accumulated web of bonded molecules.
        - stored_polarity: 'aff' when stored molecules support the new claim,
          or 'ref' when the new claim inverts/contradicts the stored anchor.
        """
        assert stored_polarity in ("aff", "ref"), "stored_polarity must be 'aff' or 'ref'"
        new_aff_receipts = new_aff_receipts or []
        new_ref_receipts = new_ref_receipts or []

        cur = self.conn.execute(
            "SELECT receipts_json FROM molecules WHERE topic LIKE ?",
            (f"%{topic.lower()}%",),
        )
        stored_rows = cur.fetchall()

        aff_map = {}
        ref_map = {}

        for (r_json,) in stored_rows:
            for r in json.loads(r_json):
                target = aff_map if stored_polarity == "aff" else ref_map
                target[r["source_hash"]] = (r["cluster_id"], float(r["e"]))

        for r in new_aff_receipts:
            h = compute_source_hash(r["text"])
            aff_map[h] = (r["cluster_id"], float(r["e"]))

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
    """Verifies persistence, zero circular double-counting, and inverted-query polarity."""
    cell = LivingFactCell(":memory:")

    doc_1 = {"cluster_id": "US_Constitution", "e": 1.0, "text": "Congress shall make no law abridging the freedom of speech."}
    doc_2 = {"cluster_id": "SCOTUS_Stanley", "e": 1.0, "text": "The State has no business telling a man in his own house what books he may read."}

    # Step 1: Bond Molecule 1 into the Living Cell
    v1 = cell.bond_molecule("first_amendment", "Private expressive files are protected at home.", [doc_1, doc_2])
    assert v1["V"] == "TRUE" and v1["b_T"] == 0.8996

    # Step 2: Re-query supporting claim using duplicate Doc 1 + 1 genuinely new receipt (Doc 3)
    doc_3 = {"cluster_id": "9th_Cir_Bernstein", "e": 1.0, "text": "Computer source code is protected speech under the First Amendment."}
    v2 = cell.immune_check("first_amendment", new_aff_receipts=[doc_1, doc_3], stored_polarity="aff", is_settled=True)
    assert v2["unique_aff_sources"] == 3 and v2["b_T"] == 0.9570

    # Step 3: Query an inverted claim ("Congress can ban private speech at home") with stored_polarity='ref'
    v3 = cell.immune_check("first_amendment", stored_polarity="ref", is_settled=True)
    assert v3["V"] == "FALSE" and v3["b_F"] == 0.8996

    return {"step_1_bonded": v1, "step_2_deduped_growth": v2, "step_3_inverted_refute": v3}


if __name__ == "__main__":
    print(json.dumps(run_self_test(), indent=2))
