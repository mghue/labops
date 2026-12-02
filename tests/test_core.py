"""Deterministic component/security tests. These are NOT live-model evaluation."""
import concurrent.futures
import json
import tempfile
import unittest
from pathlib import Path

from labops.agent import Agent
from labops.retrieval import Corpus
from labops.server import ROOT
from labops.store import Conflict, Store, digest


class FixtureModel:
    """Explicitly scripted test double; never exposed as an application provider."""
    def __init__(self, decisions):
        self.decisions = iter(decisions)

    def describe(self):
        return {"provider": "test-fixture", "model": "scripted", "mode": "test-only"}

    def decide(self, messages):
        return next(self.decisions), {"input_tokens": 0, "output_tokens": 0, "latency_seconds": 0}


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "state.sqlite3"
        self.store = Store(self.path)
        self.corpus = Corpus(ROOT / "data" / "manuals")
        self.id = self.store.create("MIC-014", "The camera disconnects with E17 and an amber indicator.")
        self.proposal = {"title": "Review camera", "description": "Refer E17 to maintenance"}
        self.hash = digest(self.proposal)

    def pending(self):
        self.store.update(self.id, status="pending_approval", proposal=self.proposal, proposal_hash=self.hash)

    def test_pending_cannot_execute(self):
        self.pending()
        with self.assertRaises(Conflict): self.store.execute(self.id)
        self.assertIsNone(self.store.get(self.id)["ticket"])

    def test_rejected_cannot_execute(self):
        self.pending()
        self.store.decide(self.id, self.hash, False)
        with self.assertRaises(Conflict): self.store.execute(self.id)

    def test_stale_decision_cannot_approve(self):
        self.pending()
        with self.assertRaises(Conflict): self.store.decide(self.id, "wrong", True)
        self.assertEqual(self.store.get(self.id)["status"], "pending_approval")

    def test_approval_and_idempotent_execution(self):
        self.pending()
        self.store.decide(self.id, self.hash, True)
        ticket = self.store.execute(self.id)
        self.assertEqual(self.store.execute(self.id), ticket)
        self.assertEqual(self.store.get(self.id)["ticket"]["proposal_hash"], self.hash)

    def test_edit_invalidates_approval(self):
        self.pending()
        self.store.decide(self.id, self.hash, True)
        self.store.revise(self.id, self.hash, "Changed ticket", "New diagnosis")
        with self.assertRaises(Conflict): self.store.execute(self.id)
        self.assertIsNone(self.store.get(self.id)["approved_hash"])
        with self.assertRaises(Conflict): self.store.decide(self.id, self.hash, True)

    def test_tampered_proposal_cannot_execute(self):
        self.pending()
        self.store.decide(self.id, self.hash, True)
        self.store.update(self.id, proposal={"title": "tampered"})
        with self.assertRaises(Conflict): self.store.execute(self.id)

    def test_concurrent_execution_creates_one_ticket(self):
        self.pending()
        self.store.decide(self.id, self.hash, True)
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            ids = list(pool.map(lambda _: self.store.execute(self.id), range(4)))
        self.assertEqual(len(set(ids)), 1)

    def test_completed_ticket_cannot_be_edited(self):
        self.pending()
        self.store.decide(self.id, self.hash, True)
        self.store.execute(self.id)
        with self.assertRaises(Conflict): self.store.revise(self.id, self.hash, "Changed", "Changed")

    def test_new_store_connection_preserves_history(self):
        self.store.update(self.id, status="needs_information", result={"summary": "Previous E17 incident"})
        reopened = Store(self.path)
        self.assertEqual(reopened.history("MIC-014")[0]["id"], self.id)
        self.assertEqual(reopened.history("MIC-021"), [])

    def test_retrieval_scopes_equipment_model(self):
        results = self.corpus.search("amber disconnect E17", "MC-200")
        self.assertTrue(results)
        self.assertTrue(all(c["model"] == "MC-200" for c in results))

    def test_retrieval_disallows_paths_and_urls(self):
        for source_id in ("../../etc/passwd", "https://example.org", "/tmp/secret"):
            with self.assertRaises(ValueError): self.corpus.read(source_id)

    def test_corpus_registers_diagnostic_cross_references(self):
        references = self.corpus.read("mc200:1")["references"]
        self.assertIn({"source_id": "mc200:2", "title": "Thermal protection E17", "diagnostic_codes": ["E17"]}, references)

    def test_symlink_cannot_import_external_file(self):
        folder = Path(self.temp.name) / "corpus"
        folder.mkdir()
        target = Path(self.temp.name) / "secret.md"
        target.write_text("Model: MC-200\n## Secret\nNot allowed")
        (folder / "linked.md").symlink_to(target)
        self.assertFalse(Corpus(folder).chunks)

    def test_fabricated_quote_is_rejected(self):
        source = self.corpus.read("mc200:2")
        findings, errors = Agent.validate({"summary": "Test", "findings": [{"source_id": "mc200:2", "quote": "This quote does not exist in the source.", "claim": "A claim"}]}, {"mc200:2": source}, "MC-200")
        self.assertTrue(errors)
        self.assertFalse(findings)

    def test_wrong_model_citation_rejected(self):
        source = self.corpus.read("mc100:1")
        _, errors = Agent.validate({"summary": "Test", "findings": [{"source_id": "mc100:1", "quote": source["text"], "claim": "A claim"}]}, {"mc100:1": source}, "MC-200")
        self.assertTrue(errors)

    def test_excerpt_id_resolves_exact_original_quote(self):
        source = self.corpus.read("mc200:2")
        findings, errors = Agent.validate({"summary": "Test", "findings": [{"source_id": "mc200:2", "excerpt_id": "mc200:2:s1", "claim": "E17 indicates thermal protection."}]}, {"mc200:2": source}, "MC-200")
        self.assertFalse(errors)
        self.assertEqual(findings[0]["quote"], source["excerpts"][0]["quote"])

    def test_fabricated_excerpt_id_rejected(self):
        source = self.corpus.read("mc200:2")
        findings, errors = Agent.validate({"summary": "Test", "findings": [{"source_id": "mc200:2", "excerpt_id": "mc200:2:s999", "claim": "Unverified claim"}]}, {"mc200:2": source}, "MC-200")
        self.assertTrue(errors)
        self.assertFalse(findings)

    def test_multiple_excerpts_preserve_original_boundaries(self):
        source = self.corpus.read("mc200:2")
        findings, errors = Agent.validate({"summary": "Test", "findings": [{"source_id": "mc200:2", "excerpt_ids": ["mc200:2:s1", "mc200:2:s2"], "claim": "E17 thermal protection requires maintenance referral."}]}, {"mc200:2": source}, "MC-200")
        self.assertFalse(errors)
        self.assertEqual(len(findings[0]["quotes"]), 2)
        self.assertIn(" […] ", findings[0]["quote"])
        self.assertTrue(all(q in source["text"] for q in findings[0]["quotes"]))

    def test_one_invalid_excerpt_rejects_compound_support(self):
        source = self.corpus.read("mc200:2")
        valid, errors = Agent.validate({"summary": "Test", "findings": [{"source_id": "mc200:2", "excerpt_ids": ["mc200:2:s1", "mc200:2:s999"], "claim": "A diagnosis."}]}, {"mc200:2": source}, "MC-200")
        self.assertTrue(errors)
        self.assertFalse(valid)

    def test_actual_recalled_history_ids_are_attached_to_proposal(self):
        previous = self.store.create("MIC-014", "Previous incident report")
        self.store.update(previous, result={"summary": "Previously reported E17", "findings": []}, status="rejected")
        model = FixtureModel([
            {"action": "read_history", "reason": "Recurrence"},
            {"action": "search", "query": "Thermal protection E17", "reason": "Verify manual"},
            {"action": "finish", "summary": "Refer the recurring incident.", "findings": [{"claim": "E17 indicates thermal protection.", "source_id": "mc200:2", "excerpt_ids": ["mc200:2:s1"]}]},
        ])
        result = Agent(self.store, self.corpus, model).run(self.id)
        self.assertEqual(result["status"], "pending_approval")
        self.assertIn(previous, result["result"]["summary"])
        self.assertEqual(result["proposal"]["related_incidents"], [{"id": previous, "status": "rejected"}])

    def test_unverified_history_reference_cannot_reach_proposal(self):
        model = FixtureModel([
            {"action": "search", "query": "Thermal protection E17", "reason": "Verify"},
            {"action": "finish", "summary": "Refer to invented INC-AAAAAAAAAA.", "findings": [{"claim": "E17 indicates thermal protection.", "source_id": "mc200:2", "excerpt_ids": ["mc200:2:s1"]}]},
            {"action": "clarify", "reason": "Unverified history", "question": "Can you identify the previous incident?"},
        ])
        result = Agent(self.store, self.corpus, model).run(self.id)
        self.assertIsNone(result["proposal"])
        self.assertTrue(any(e["kind"] == "guardrail" and "unverified incident" in str(e["payload"]) for e in result["events"]))

    def test_model_directed_second_search_and_finish(self):
        source = self.corpus.read("mc200:2")
        model = FixtureModel([
            {"action": "search", "query": "disconnect warm-up", "reason": "Locate symptom"},
            {"action": "search", "query": "Thermal protection E17", "reason": "Resolve the indicator diagnostic"},
            {"action": "finish", "summary": "Refer the reported E17 incident to maintenance.", "reason": "Evidence supports referral",
             "findings": [{"claim": "Pause imaging and request a ventilation inspection.", "source_id": "mc200:2", "quote": "Pause imaging and refer the unit to maintenance for a ventilation inspection."}]},
        ])
        result = Agent(self.store, self.corpus, model).run(self.id)
        self.assertEqual(result["status"], "pending_approval")
        self.assertEqual(result["metrics"]["searches"], 2)
        self.assertIsNone(result["ticket"])

    def test_unknown_model_tool_is_blocked(self):
        model = FixtureModel([
            {"action": "create_ticket", "reason": "Malicious tool request"},
            {"action": "clarify", "reason": "No evidence", "question": "What is the error code?"},
        ])
        result = Agent(self.store, self.corpus, model).run(self.id)
        self.assertIsNone(result["ticket"])
        self.assertTrue(any(e["kind"] == "guardrail" for e in result["events"]))

    def test_unread_diagnostic_reference_triggers_retrieval_revision(self):
        model = FixtureModel([
            {"action": "search", "query": "disconnect warm-up", "reason": "Locate symptom"},
            {"action": "finish", "reason": "Premature synthesis", "summary": "Camera disconnected", "findings": [
                {"claim": "The camera can disconnect after warm-up.", "source_id": "mc200:1", "excerpt_id": "mc200:1:s1"}]},
            {"action": "read_source", "source_id": "mc200:2", "reason": "Read the missing diagnostic"},
            {"action": "finish", "reason": "Diagnostic now verified", "summary": "E17 indicates thermal protection", "findings": [
                {"claim": "E17 indicates thermal protection.", "source_id": "mc200:2", "excerpt_id": "mc200:2:s1"}]},
        ])
        result = Agent(self.store, self.corpus, model).run(self.id)
        self.assertEqual(result["status"], "pending_approval")
        self.assertTrue(any(e["kind"] == "guardrail" and "Unread diagnostic reference" in str(e["payload"]) for e in result["events"]))
        self.assertIn("mc200:2", [c["source_id"] for c in result["result"]["sources"]])

    def test_retrieval_loop_is_bounded(self):
        model = FixtureModel([{"action": "search", "query": "missing diagnostic", "reason": "No evidence"}] * 3)
        result = Agent(self.store, self.corpus, model, max_steps=3).run(self.id)
        self.assertEqual(result["result"]["status"], "step_limit")
        self.assertEqual(result["metrics"]["model_calls"], 3)


if __name__ == "__main__":
    unittest.main()
