"""Draft the one permitted repair, show its evidence, and let a named person decide."""
import hashlib
import json
import re

from .importer import DELIVERED_FIELDS
from .store import get_run, now, to_json, transaction


class Refused(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def propose(db, source, run_id):
    """A fixed rule, not a model: one field vanished, one known field appeared, and an active document says so."""
    run = get_run(db, run_id)
    reason = (run and run["reason"]) or {}
    new = DELIVERED_FIELDS[1]
    if reason.get("unknown_fields") != [new] or reason["missing_fields"] != [run["delivered_field"]]:
        raise Refused("NOT_REPAIRABLE", "Only the known rename of the delivery field can be repaired here.")
    old = run["delivered_field"]
    documents = {ref: text for ref, text in source.docs(run["revision"]).items()
                 if all(re.search(rf"\b{name}\b", text) for name in (old, new))}
    if not documents:
        raise Refused("DOC_EVIDENCE_MISSING", f"No carrier document mentions both {old} and {new}, so nothing says they mean the same. Ask the carrier.")
    with transaction(db):
        if db.execute("SELECT 1 FROM proposal WHERE run_id = ? AND status IN ('open', 'approved')", (run_id,)).fetchone():
            raise Refused("ALREADY_PROPOSED", "This run already has a repair that is open or approved.")
        proposal_id = db.execute("INSERT INTO proposal (run_id, old, new, documents, digest, at) VALUES (?,?,?,?,?,?)",
                                 (run_id, old, new, to_json(documents), _digest(source, run, old, new), now())).lastrowid
    return get_proposal(db, proposal_id)


def get_proposal(db, proposal_id):
    row = db.execute("SELECT * FROM proposal WHERE id = ?", (proposal_id,)).fetchone()
    return {**dict(row), "documents": json.loads(row["documents"])} if row else None


def _digest(source, run, old, new):
    """Covers the change, the carrier's list and its documents. If any of them moves, the proposal no longer fits."""
    context = [run["id"], old, new, source.index(run["revision"]), source.docs(run["revision"])]
    return hashlib.sha256(to_json(context).encode("utf-8")).hexdigest()


def decide(db, source, proposal_id, digest, decision, reviewer):
    """Record one final decision. Approving does not import anything."""
    if decision not in ("approve", "reject"):
        raise Refused("UNKNOWN_DECISION", "Choose approve or reject.")
    if not isinstance(reviewer, str) or not reviewer.strip():
        raise Refused("REVIEWER_REQUIRED", "Enter your name to record the decision.")
    with transaction(db):
        proposal = get_proposal(db, proposal_id)
        if proposal is None:
            raise Refused("UNKNOWN_PROPOSAL", "There is no such proposal.")
        if proposal["status"] != "open":
            raise Refused("ALREADY_DECIDED", f"This proposal is already {proposal['status']}. Draft a new one.")
        if digest != proposal["digest"]:
            raise Refused("DIGEST_MISMATCH", "This is not the proposal that was shown. Reload and review it again.")
        status = {"approve": "approved", "reject": "rejected"}[decision]
        if status == "approved" and _digest(source, get_run(db, proposal["run_id"]), proposal["old"], proposal["new"]) != digest:
            status = "expired"
        db.execute("UPDATE proposal SET status = ?, reviewer = ?, decided_at = ? WHERE id = ?",
                   (status, reviewer.strip(), now(), proposal_id))
    if status == "expired":  # raised after the commit, so the expiry is kept
        raise Refused("STALE_CONTEXT", "The documents or shipment list changed after this was drafted. Draft a new one.")
    return get_proposal(db, proposal_id)
