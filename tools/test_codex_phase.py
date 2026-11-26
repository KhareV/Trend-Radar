"""Local, no-model-call tests for phase routing and prompt resolution."""
import importlib.machinery
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

SCRIPT = Path(__file__).with_name("codex-phase")
loader = importlib.machinery.SourceFileLoader("codex_phase", str(SCRIPT))
spec = importlib.util.spec_from_loader(loader.name, loader)
router = importlib.util.module_from_spec(spec)
loader.exec_module(router)


class RoutingTests(unittest.TestCase):
    def test_all_manifest_prompts_resolve_once(self):
        _, phases = router.read_manifest()
        self.assertEqual(len(phases), 22)
        self.assertEqual(set(router.read_policy()["phases"]), set(phases))
        for phase, record in phases.items():
            self.assertTrue(router.prompt_for(phase, record).is_file())

    def test_representative_efforts(self):
        policy = router.read_policy()
        catalog = {"gpt-6.1-sol": {"medium", "high"}, "gpt-6-sol": {"medium", "high"}}
        for phase, effort in {"P00": "medium", "P04": "high", "P09": "high", "P15": "high", "P19": "high", "P21": "high"}.items():
            self.assertEqual(router.route(phase, policy, catalog)[:2], ("gpt-6.1-sol", effort))

    def test_unavailable_primary_falls_back(self):
        policy = router.read_policy()
        self.assertEqual(router.route("P04", policy, {"gpt-6-sol": {"high"}})[0], "gpt-6-sol")
        with self.assertRaises(router.RoutingError):
            router.route("P04", policy, {"gpt-6-luna": {"high"}})

    def test_p12_astra_review_is_phase_specific_and_falls_back(self):
        policy = router.read_policy()
        available = {"gpt-6-astra": {"high"}}
        self.assertEqual(router.reviewer_for("P12", policy, available), "tr_critical_reviewer")
        self.assertEqual(router.reviewer_for("P11", policy, available), "tr_critical_reviewer_sol")
        self.assertEqual(router.reviewer_for("P12", policy, {}), "tr_critical_reviewer_sol")

    def test_missing_and_ambiguous_prompt_fail(self):
        with tempfile.TemporaryDirectory() as directory:
            package = Path(directory)
            prompts = package / "CODEX_PHASE_PROMPTS"
            prompts.mkdir()
            record = {"prompt_file": "CODEX_PHASE_PROMPTS/P04_TEST.md"}
            with self.assertRaises(router.RoutingError):
                router.prompt_for("P04", record, package)
            (prompts / "P04_TEST.md").write_text("prompt")
            (prompts / "P04_OTHER.md").write_text("prompt")
            with self.assertRaises(router.RoutingError):
                router.prompt_for("P04", record, package)

    def test_acceptance_gate_blocks_unaccepted_predecessor(self):
        _, phases = router.read_manifest()
        rows = {**router.progress_rows(), "P00": ("NOT_STARTED", "NO"), "P01": ("NOT_STARTED", "NO")}
        self.assertTrue(router.gate("P01", phases["P01"], rows))
        self.assertEqual(router.gate("P01", phases["P01"], {**rows, "P00": ("ACCEPTED", "YES")}), [])

    def test_p12_waits_for_p11_owner_acceptance(self):
        _, phases = router.read_manifest()
        rows = router.progress_rows()
        self.assertTrue(router.gate("P12", phases["P12"], rows))
        accepted_rows = {**rows, "P11": ("OWNER_ACCEPTED (technical/synthetic-fixture scope); BLOCKED_FOR_REAL_DATA", "YES for technical scope; NO for public release")}
        self.assertEqual(router.gate("P12", phases["P12"], accepted_rows), [])


if __name__ == "__main__":
    unittest.main()
