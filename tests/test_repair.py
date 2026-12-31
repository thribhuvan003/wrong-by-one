"""F4: one permitted repair, bound to its evidence, decided by a named person. Includes E01."""
import unittest

from feedcheck.report import report
from feedcheck.repair import Refused, decide, propose
from tests.helpers import DAY, LABELS, REVIEWER, Case, items, source


class Repair(Case):
    def setUp(self):
        super().setUp()
        self.run_import("S1")
        self.blocked = self.run_import("S2")["id"]

    def refuse(self, code, action):
        with self.assertRaises(Refused) as caught:
            action()
        self.assertEqual(caught.exception.code, code)

    def propose(self, edit=None):
        return propose(self.db, source(edit), self.blocked)

    def decide(self, proposal, decision, edit=None, digest=None, reviewer=REVIEWER):
        return decide(self.db, source(edit), proposal["id"], digest or proposal["digest"], decision, reviewer)

    def assert_still_blocked(self):
        run = self.run_import("S2")
        self.assertEqual((run["state"], run["reason"]["code"]), ("blocked", "SCHEMA_DRIFT"))

    def test_proposal_shows_change_and_evidence_but_approves_nothing(self):
        proposal = self.propose()
        self.assertEqual((proposal["old"], proposal["new"]), ("actual", "delivered_at"))
        self.assertEqual(set(proposal["documents"]), {"D2.delivery"})
        self.assert_still_blocked()

    def test_c05_no_proposal_without_a_document_that_states_the_change(self):
        for active in (["D1.transport", "D1.delivery"], ["D1.transport", "D2.transport"]):
            self.refuse(LABELS["C05"]["code"], lambda: self.propose(lambda d: d["docs"]["active"].update(S2=active)))
        self.assertEqual(self.count("proposal"), LABELS["C05"]["proposals_created"])

    def test_only_the_known_rename_can_be_proposed(self):
        def edit(d):
            for page in (0, 1):
                for item in items(d, "S2", page):
                    item["arrived"] = item.pop("delivered_at")
        self.refuse("NOT_REPAIRABLE", lambda: propose(self.db, source(edit), self.run_import("S2", edit)["id"]))
        self.refuse("NOT_REPAIRABLE", lambda: propose(self.db, source(), self.run_import("S1")["id"]))

    def test_both_names_at_once_is_not_a_rename(self):
        def edit(d):
            for page in (0, 1):
                for item in items(d, "S2", page):
                    item["actual"] = item["delivered_at"]
        run = self.run_import("S2", edit)
        self.assertEqual((run["state"], run["reason"]["code"]), ("blocked", "SCHEMA_DRIFT"))
        self.refuse("NOT_REPAIRABLE", lambda: propose(self.db, source(edit), run["id"]))

    def test_rejection_changes_nothing_and_is_final(self):
        proposal = self.propose()
        self.decide(proposal, "reject")
        self.refuse("ALREADY_DECIDED", lambda: self.decide(proposal, "approve"))
        self.assert_still_blocked()

    def test_approval_needs_the_reviewed_digest_and_a_name(self):
        proposal = self.propose()
        self.refuse("DIGEST_MISMATCH", lambda: self.decide(proposal, "approve", digest="0" * 64))
        self.refuse("REVIEWER_REQUIRED", lambda: self.decide(proposal, "approve", reviewer=" "))
        self.refuse("UNKNOWN_DECISION", lambda: self.decide(proposal, "yes"))
        self.assert_still_blocked()

    def test_one_undecided_or_approved_proposal_at_a_time(self):
        proposal = self.propose()
        self.refuse("ALREADY_PROPOSED", self.propose)
        self.decide(proposal, "approve")
        self.refuse("ALREADY_PROPOSED", self.propose)

    def test_approval_stops_applying_when_its_document_changes_or_goes(self):
        self.decide(self.propose(), "approve")
        for edit in (lambda d: d["docs"]["sections"].update({"D2.delivery": "delivered_at is an estimate. It is not the same as actual."}),
                     lambda d: d["docs"]["active"].update(S2=["D1.transport", "D1.delivery"])):
            run = self.run_import("S2", edit)
            self.assertEqual((run["state"], run["reason"]["code"]), ("blocked", "SCHEMA_DRIFT"))

    def test_approval_carries_to_a_later_export_only_with_the_same_document(self):
        self.decide(self.propose(), "approve")
        self.run_import("S2")

        def later(refs):
            def edit(d):
                d["index"]["S3"] = {**d["index"]["S2"], "revision": "S3", "exported_at": "2026-12-16T12:00:00Z"}
                d["pages"]["S3"] = [{**p, "body": {**p["body"], "revision": "S3"}} for p in d["pages"]["S2"]]
                d["docs"]["active"]["S3"] = refs
            return edit
        self.assertEqual(self.run_import("S3", later(["D1.transport", "D1.delivery"]))["reason"]["code"], "SCHEMA_DRIFT")
        self.assertEqual(self.run_import("S3", later(["D1.transport", "D2.delivery"]))["state"], "published")

    def test_file_changed_after_the_review_blocks(self):
        self.decide(self.propose(), "approve")
        run = self.run_import("S2", lambda d: items(d, "S2", 0)[0].update(delivered_at="2026-12-15T10:30:00Z"))
        self.assertEqual((run["state"], run["reason"]["code"]), ("blocked", "CHANGED_SINCE_REVIEW"))

    def test_changed_document_or_inventory_expires_the_proposal(self):
        for edit in (lambda d: d["docs"]["sections"].update({"D2.delivery": d["docs"]["sections"]["D2.delivery"] + " Edited."}),
                     lambda d: d["index"]["S2"]["advertised_ids"].pop()):
            proposal = self.propose()
            self.refuse("STALE_CONTEXT", lambda: self.decide(proposal, "approve", edit))
            self.refuse("ALREADY_DECIDED", lambda: self.decide(proposal, "approve"))
        self.assert_still_blocked()

    def test_e01_reject_then_approve_a_fresh_proposal_then_trace_the_answer(self):
        def q1():
            return report(self.path, source(), DAY)
        self.assertEqual(q1()["status"], "unavailable")
        first = self.propose()
        self.decide(first, "reject")
        second = self.propose()
        self.assertNotEqual(first["id"], second["id"])
        self.decide(second, "approve")
        self.assertEqual(q1()["status"], "unavailable")  # approving is not importing
        run = self.run_import("S2")
        answer = q1()
        for key, value in LABELS["S2_M2"]["q1"].items():
            self.assertEqual(answer[key], value, key)
        self.assertEqual((answer["run_id"], answer["parent_id"], answer["reviewer"]), (run["id"], self.blocked, REVIEWER))
        self.assertEqual(self.rows("SELECT state FROM run WHERE id = ?", self.blocked), [("blocked",)])


if __name__ == "__main__":
    unittest.main()
