import hashlib
import json
import math
import re
import sqlite3
import time
from cross_check import cross_check_v2, _clean_prob


def compute_source_hash(text):
    """Generates a deterministic SHA-256 fingerprint for a primary receipt."""
    normalized = " ".join(text.lower().split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _normalize_topic(topic):
    """Canonicalizes topic keys by stripping years/quarters and sorting root tokens to stop topic-slug hopping."""
    if not topic:
        return "general"
    tokens = [
        t for t in re.findall(r"[a-z0-9]+", str(topic).lower())
        if not re.match(r"^(?:19\d\d|20\d\d|fy\d\d|q[1-4])$", t)
    ]
    return "_".join(sorted(set(tokens))) or "_".join(str(topic).strip().lower().split())


def canonicalize_org(org):
    """Normalizes commercial subdomains to root domain while preserving distinct .gov/.mil agencies."""
    if not org:
        return "unknown"
    clean = str(org).strip().lower()
    if clean.startswith(("http://", "https://")):
        clean = clean.split("://", 1)[1].split("/", 1)[0]
    parts = [p for p in clean.split(".") if p]
    if len(parts) <= 2:
        return clean
    if parts[-1] in ("gov", "mil"):
        return clean
    return ".".join(parts[-2:])


def resolve_defeated_hashes(records):
    """
    Multi-hop grounded defeat closure (Dung-style grounded semantics).
    - Only e == 1.0 primary receipts can launch defeats; any record (e <= 1.0) can be defeated.
    - Self-attacks are ignored.
    - Iteratively accepts unattacked records and removes everything they defeat (including external stored hashes).
    - Cycles (mutual defeat) -> both pruned.
    - Chain C defeats B defeats A -> only B is pruned (A is reinstated).
    Strictly sanitizes 'defeats' to strings only (prevents TypeError on malformed JSON).
    """
    if not records:
        return set()

    all_hashes = set()
    attacks = dict()
    external_defeats = set()
    for r in records:
        if not isinstance(r, dict):
            continue
        h = r.get("source_hash")
        if not isinstance(h, str) or not h:
            continue
        all_hashes.add(h)
        if _clean_prob(r.get("e", 0.0)) == 1.0:
            raw_defeats = r.get("defeats")
            if not isinstance(raw_defeats, (list, tuple, set)):
                raw_defeats = list()
            clean_defeats = {d for d in raw_defeats if isinstance(d, str) and d and d != h}
            attacks[h] = clean_defeats
        else:
            attacks[h] = set()

    accepted = set()
    remaining = set(all_hashes)
    changed = True
    while changed:
        changed = False
        unattacked = {
            h for h in remaining
            if not any(h in attacks.get(ah, set()) for ah in remaining)
        }
        if not unattacked:
            break
        accepted.update(unattacked)
        defeated_now = set()
        for ah in unattacked:
            for target in attacks.get(ah, set()):
                if target in all_hashes:
                    defeated_now.add(target)
                else:
                    external_defeats.add(target)
        to_remove = unattacked | defeated_now
        if to_remove & remaining:
            remaining -= to_remove
            changed = True

    return (all_hashes - accepted) | external_defeats


class LivingFactCell:
    """
    Persistent SQLite Verification Graph with SHA-256 Lineage, Multi-Hop Defeat Pruning,
    and Historical Precedent + Acute Error Penalty Track-Record Memory.
    - Bonds molecules ONLY when V == 'TRUE' and at least one e == 1.0 receipt exists.
    - Resolves multi-hop 'defeats' chains via fixed-point grounded semantics.
    - Tracks per-receipt side ('aff' | 'ref') so stored anchors invert cleanly.
    - Penalizes defeated secondary claims permanently without statutory/judicial false positives.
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
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS org_precedent (
                    root_org TEXT NOT NULL,
                    topic TEXT NOT NULL,
                    w_hist REAL NOT NULL DEFAULT 0.0,
                    l_hist REAL NOT NULL DEFAULT 0.0,
                    l_recent REAL NOT NULL DEFAULT 0.0,
                    last_defeat_ts REAL NOT NULL DEFAULT 0.0,
                    PRIMARY KEY (root_org, topic)
                )
                """
            )
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS penalized_defeats (
                    defeated_hash TEXT NOT NULL,
                    topic TEXT NOT NULL,
                    PRIMARY KEY (defeated_hash, topic)
                )
                """
            )

    def _roll_recent_errors(self, now_ts=None, window_sec=30 * 86400):
        """Moves aged-out acute errors (>30 days) into permanent historical precedent without double-counting."""
        now_ts = now_ts if now_ts is not None else time.time()
        cutoff = now_ts - window_sec
        with self.conn:
            self.conn.execute(
                """
                UPDATE org_precedent
                SET l_hist = l_hist + l_recent,
                    l_recent = 0.0
                WHERE l_recent > 0.0 AND last_defeat_ts > 0.0 AND last_defeat_ts < ?
                """,
                (cutoff,),
            )

    def record_win(self, org, topic, weight=1.0):
        root_org = canonicalize_org(org)
        norm_topic = _normalize_topic(topic)
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO org_precedent (root_org, topic, w_hist, l_hist, l_recent, last_defeat_ts)
                VALUES (?, ?, ?, 0.0, 0.0, 0.0)
                ON CONFLICT(root_org, topic) DO UPDATE SET
                    w_hist = org_precedent.w_hist + excluded.w_hist
                """,
                (root_org, norm_topic, float(weight)),
            )

    def record_defeat_penalty(self, defeated_record, attacker_record, topic, now_ts=None):
        """
        Records a documented defeat against defeated_record's canonical org:
        - Exempts primary statutory/judicial repeals (both e == 1.0).
        - Applies a 0.25x self-correction discount when an outlet retracts/defeats its own prior claim.
        - Deduplicates by (defeated_hash, topic) so the same defeat is never double-penalized.
        """
        defeated_e = _clean_prob(defeated_record.get("e", 0.0))
        attacker_e = _clean_prob(attacker_record.get("e", 0.0))
        if defeated_e == 1.0 and attacker_e == 1.0:
            return

        defeated_org = canonicalize_org(defeated_record.get("parent_org") or defeated_record.get("cluster_id"))
        attacker_org = canonicalize_org(attacker_record.get("parent_org") or attacker_record.get("cluster_id"))
        if defeated_org == "unknown":
            return

        norm_topic = _normalize_topic(topic)
        d_hash = defeated_record["source_hash"]
        cur = self.conn.execute(
            "SELECT 1 FROM penalized_defeats WHERE defeated_hash = ? AND topic = ?",
            (d_hash, norm_topic),
        )
        if cur.fetchone():
            return

        penalty = 0.25 if defeated_org == attacker_org else 1.0
        now_ts = now_ts if now_ts is not None else time.time()
        with self.conn:
            self.conn.execute(
                "INSERT INTO penalized_defeats (defeated_hash, topic) VALUES (?, ?)",
                (d_hash, norm_topic),
            )
            self.conn.execute(
                """
                INSERT INTO org_precedent (root_org, topic, w_hist, l_hist, l_recent, last_defeat_ts)
                VALUES (?, ?, 0.0, 0.0, ?, ?)
                ON CONFLICT(root_org, topic) DO UPDATE SET
                    l_recent = org_precedent.l_recent + excluded.l_recent,
                    last_defeat_ts = excluded.last_defeat_ts
                """,
                (defeated_org, norm_topic, penalty, now_ts),
            )

    def get_effective_weight(self, org, base_e, topic, alpha=0.15, beta=0.35, now_ts=None):
        """
        Computes multiplicative track-record reliability e_eff(i) = e_i * P_topic * P_global
        using permanent historical defeats (l_hist) and acute recent defeats (l_recent),
        preventing topic-slug hopping from granting a 70% immunity floor.
        """
        clean_e = _clean_prob(base_e)
        if clean_e <= 0.0:
            return 0.0
        root_org = canonicalize_org(org)
        if root_org == "unknown":
            return clean_e

        self._roll_recent_errors(now_ts=now_ts)
        norm_topic = _normalize_topic(topic)

        cur_t = self.conn.execute(
            "SELECT l_hist, l_recent FROM org_precedent WHERE root_org = ? AND topic = ?",
            (root_org, norm_topic),
        )
        row_t = cur_t.fetchone()
        if row_t:
            p_topic = math.exp(-alpha * row_t[0] - beta * row_t[1])
        else:
            p_topic = 1.0

        cur_g = self.conn.execute(
            "SELECT COALESCE(SUM(l_hist), 0.0), COALESCE(SUM(l_recent), 0.0) FROM org_precedent WHERE root_org = ?",
            (root_org,),
        )
        row_g = cur_g.fetchone()
        p_global = math.exp(-0.10 * row_g[0] - 0.20 * row_g[1]) if row_g else 1.0

        return round(clean_e * p_topic * p_global, 6)

    def _apply_defeat_penalties(self, records_by_hash, defeated_hashes, topic):
        if not defeated_hashes:
            return
        for d_hash in defeated_hashes:
            defeated_rec = records_by_hash.get(d_hash)
            if not defeated_rec:
                continue
            for attacker_rec in records_by_hash.values():
                if _clean_prob(attacker_rec.get("e", 0.0)) == 1.0 and d_hash in attacker_rec.get("defeats", []):
                    self.record_defeat_penalty(defeated_rec, attacker_rec, topic)
                    break

    def bond_molecule(self, topic, claim, receipts, is_settled=True, impact=1.0):
        enriched = []
        for r in receipts:
            side = r.get("side", "aff")
            assert side in ("aff", "ref"), "Receipt side must be 'aff' or 'ref'"
            enriched.append({
                "cluster_id": r["cluster_id"],
                "parent_org": r.get("parent_org", r["cluster_id"]),
                "e": _clean_prob(r["e"]),
                "side": side,
                "text": r["text"],
                "source_hash": compute_source_hash(r["text"]),
                "defeats": [str(x) for x in r.get("defeats", []) if isinstance(x, str)],
            })

        deduped = {r["source_hash"]: r for r in enriched}
        unique_receipts = list(deduped.values())
        defeated = resolve_defeated_hashes(unique_receipts)
        self._apply_defeat_penalties(deduped, defeated, topic)

        active_receipts = [r for r in unique_receipts if r["source_hash"] not in defeated]

        aff = [
            (r["cluster_id"], self.get_effective_weight(r["parent_org"], r["e"], topic))
            for r in active_receipts
            if r["side"] == "aff"
        ]
        ref = [
            (r["cluster_id"], self.get_effective_weight(r["parent_org"], r["e"], topic))
            for r in active_receipts
            if r["side"] == "ref"
        ]

        verdict = cross_check_v2(aff, ref, is_settled=is_settled, impact=impact)
        has_primary = any(r["e"] == 1.0 and r["side"] == "aff" for r in active_receipts)

        if verdict["V"] == "TRUE" and has_primary:
            for r in active_receipts:
                if r["side"] == "aff" and r["e"] > 0.0:
                    self.record_win(r["parent_org"], topic, weight=1.0)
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
                    "parent_org": r.get("parent_org", r["cluster_id"]),
                    "e": _clean_prob(r["e"]),
                    "side": eff_side,
                    "defeats": [str(x) for x in r.get("defeats", []) if isinstance(x, str)],
                })

        for r in new_aff_receipts:
            all_records.append({
                "source_hash": compute_source_hash(r["text"]),
                "cluster_id": r["cluster_id"],
                "parent_org": r.get("parent_org", r["cluster_id"]),
                "e": _clean_prob(r["e"]),
                "side": "aff",
                "defeats": [str(x) for x in r.get("defeats", []) if isinstance(x, str)],
            })

        for r in new_ref_receipts:
            all_records.append({
                "source_hash": compute_source_hash(r["text"]),
                "cluster_id": r["cluster_id"],
                "parent_org": r.get("parent_org", r["cluster_id"]),
                "e": _clean_prob(r["e"]),
                "side": "ref",
                "defeats": [str(x) for x in r.get("defeats", []) if isinstance(x, str)],
            })

        deduped = {r["source_hash"]: r for r in all_records}
        defeated_hashes = resolve_defeated_hashes(list(deduped.values()))
        self._apply_defeat_penalties(deduped, defeated_hashes, topic)

        aff_map = {
            h: (r["cluster_id"], self.get_effective_weight(r["parent_org"], r["e"], topic))
            for h, r in deduped.items()
            if r["side"] == "aff" and h not in defeated_hashes
        }
        ref_map = {
            h: (r["cluster_id"], self.get_effective_weight(r["parent_org"], r["e"], topic))
            for h, r in deduped.items()
            if r["side"] == "ref" and h not in defeated_hashes
        }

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
