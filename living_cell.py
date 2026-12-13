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


def resolve_defeated_hashes(records):
    """
    Multi-hop grounded defeat closure (Dung-style grounded semantics).
    - Self-attacks are ignored.
    - Iteratively accepts unattacked primaries and removes everything they defeat.
    - Anything not in the final grounded extension is defeated/pruned.
    - Cycles (mutual defeat) → both pruned.
    - Chain C defeats B defeats A → only B is pruned (A is reinstated).
    """
    primaries = [r for r in records if _clean_prob(r.get("e", 0.0)) == 1.0]
    if not primaries:
        return set()

    all_hashes = {r["source_hash"] for r in primaries}
    # attacks[h] = set of hashes that h defeats (self-attacks stripped, outsiders ignored)
    attacks = {}
    for r in primaries:
        h = r["source_hash"]
        attacks[h] = {d for d in r.get("defeats", []) if d != h and d in all_hashes}

    accepted = set()
    remaining = set(all_hashes)
    changed = True
    while changed:
        changed = False
        # Unattacked arguments inside the current remaining set
        unattacked = {
            h for h in remaining
            if not any(h in attacks.get(ah, set()) for ah in remaining)
        }
        if not unattacked:
            break
        accepted.update(unattacked)
        # Everything defeated by the newly accepted arguments
        defeated_now = set()
        for ah in unattacked:
            defeated_now.update(attacks.get(ah, set()))
        to_remove = unattacked | defeated_now
        if to_remove & remaining:
            remaining -= to_remove
            changed = True

    # Grounded extension = accepted; everything else is defeated
    return all_hashes - accepted


class LivingFactCell:
    """
    Persistent SQLite Verification Graph with SHA-256 Lineage & Multi-Hop Defeat Pruning.
    - Bonds molecules ONLY when V == 'TRUE' and at least one e == 1.0 receipt exists.
    - Resolves multi-hop 'defeats' chains via fixed-point grounded semantics.
    - Tracks per-receipt side ('aff' | 'ref') so stored anchors invert cleanly.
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
        defeated = resolve_defeated_hashes(unique_receipts)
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

        all_records = []
        for (r_json,) in stored_rows:
            for r in json.loads(r_json):
                orig_side = r.get("side", "aff")
                eff_side = orig_side if stored_polarity == "aff" else ("ref" if orig_side == "aff" else "aff")
                all_records.append({
                    "source_hash": r["source_hash"],
                    "cluster_id": r["cluster_id"],
                    "e": _clean_prob(r["e"]),
                    "side": eff_side,
                    "defeats": list(r.get("defeats", [])),
                })

        for r in new_aff_receipts:
            all_records.append({
                "source_hash": compute_source_hash(r["text"]),
                "cluster_id": r["cluster_id"],
                "e": _clean_prob(r["e"]),
                "side": "aff",
                "defeats": list(r.get("defeats", [])),
            })

        for r in new_ref_receipts:
            all_records.append({
                "source_hash": compute_source_hash(r["text"]),
                "cluster_id": r["cluster_id"],
                "e": _clean_prob(r["e"]),
                "side": "ref",
                "defeats": list(r.get("defeats", [])),
            })

        deduped = {r["source_hash"]: r for r in all_records}
        defeated_hashes = resolve_defeated_hashes(list(deduped.values()))

        aff_map = {h: (r["cluster_id"], r["e"]) for h, r in deduped.items() if r["side"] == "aff" and h not in defeated_hashes}
        ref_map = {h: (r["cluster_id"], r["e"]) for h, r in deduped.items() if r["side"] == "ref" and h not in defeated_hashes}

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


if __name__ == "__main__":
    cell = LivingFactCell(":memory:")
    d1 = {"cluster_id": "US_Const", "e": 1.0, "text": "Congress shall make no law abridging the freedom of speech."}
    print(json.dumps(cell.bond_molecule("first_amendment", "Speech protection.", [d1]), indent=2))
