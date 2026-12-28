import copy
import json
import unittest
from datetime import datetime, timezone
from pathlib import Path

from silent_execution.audit import JournalError, audit_journal, open_document
from silent_execution.behavior import Behavior, Model, load_model
from silent_execution.benchmark import (
    TRAINING_SEED,
    UNSEEN_FAMILIES,
    evaluate,
    generate,
)
from silent_execution.detection import DEFENSES
from silent_execution.engine import simulate
from silent_execution.forgery import ForgeryImpossible, beginner, expert
from silent_execution.journal import fingerprint, seal_journal, to_csv
from silent_execution.scenario import ScenarioError, from_dict, load_scenario
from silent_execution.training import train

ROOT = Path(__file__).parent.parent
START = datetime(2026, 12, 28, 10, 0, tzinfo=timezone.utc)


def scenario(steps, files=("F01",), profile=None, **options):
    return from_dict({
        "id": "test",
        "profile": profile or {},
        "files": [f if isinstance(f, dict) else {"id": f} for f in files],
        "steps": steps,
        **options,
    })


def block(t, target):
    return {"t": t, "action": "block", "target": target}


class TestOfficialCase(unittest.TestCase):
    """Official test case: F01, two block attempts, then a restore."""

    def setUp(self):
        self.replay = simulate(load_scenario(ROOT / "scenarios/03_double_attempt.json"), defense="none", start=START)

    def test_two_attempts_one_unavailable_file(self):
        self.assertEqual(self.replay.counters["attempts"], 2)
        self.assertEqual(self.replay.counters["actual_blocks"], 1)
        self.assertEqual(self.replay.counters["blocked_peak"], 1)
        self.assertEqual(self.replay.counters["blocked_after"], 0)

    def test_states_after_each_event(self):
        steps = [(e["before"], e["after"], e["result"]) for e in self.replay.events[1:4]]
        self.assertEqual(steps, [
            ("available", "blocked", "success"),
            ("blocked", "blocked", "no effect"),
            ("blocked", "available", "success"),
        ])

    def test_auditor_refutes_two_files(self):
        report = audit_journal(self.replay.events, claim=2)
        self.assertEqual(report["claim"]["verdict"], "refuted")
        self.assertEqual(report["block_evidence"], {"F01": ["E0002"]})
        self.assertEqual(report["restore_evidence"], ["E0004"])
        self.assertTrue(report["initial_state_restored"])
        self.assertEqual(audit_journal(self.replay.events, 1)["claim"]["verdict"], "confirmed")


class TestProfile(unittest.TestCase):
    def test_missing_category_differs_from_empty(self):
        s = scenario([{"t": 0, "action": "read_profile"}], profile={"credentials": [{}, {}], "cookies": []})
        counters = simulate(s, defense="none").counters
        self.assertEqual(counters["entries_read"], {"credentials": 2, "cookies": 0, "history": None})

    def test_journal_does_not_contain_the_entries(self):
        s = scenario([{"t": 0, "action": "read_profile"}], profile={"credentials": [{"secret": "made-up-value"}]})
        self.assertNotIn("made-up-value", json.dumps(simulate(s, defense="simple").events))


class TestEngine(unittest.TestCase):
    def test_identical_replay(self):
        s = load_scenario(ROOT / "scenarios/01_flash_attack.json")
        self.assertEqual(simulate(s, defense="simple", start=START), simulate(s, defense="simple", start=START))

    def test_unknown_target_changes_nothing(self):
        replay = simulate(scenario([block(0, "F99")]), defense="none")
        self.assertEqual(replay.counters["blocked_peak"], 0)
        self.assertEqual(replay.events[1]["result"], "unknown")
        self.assertTrue(audit_journal(replay.events)["intact"])

    def test_initially_blocked_file_returns_to_its_initial_state(self):
        s = scenario([block(0, "F01"), {"t": 1, "action": "restore", "target": "*"}],
                     files=[{"id": "F01", "state": "blocked"}, "F02"])
        replay = simulate(s, defense="none")
        self.assertEqual((replay.counters["blocked_before"], replay.counters["blocked_after"]), (1, 1))
        self.assertEqual(replay.counters["actual_blocks"], 0)
        self.assertTrue(audit_journal(replay.events)["initial_state_restored"])

    def test_steps_are_sorted(self):
        replay = simulate(scenario([{"t": 5, "action": "restore", "target": "F01"}, block(1, "F01")]), defense="none")
        self.assertEqual(replay.counters["blocked_after"], 0)


class TestDefense(unittest.TestCase):
    def rules(self, s, defense="simple"):
        return [e["target"] for e in simulate(s, defense=defense).events if e["action"] == "alert"]

    def test_backup_cut_off_by_simple_defense_only(self):
        s = load_scenario(ROOT / "scenarios/04_legitimate_backup.json")
        self.assertEqual(self.rules(s, "simple"), ["BURST"])
        self.assertEqual(self.rules(s, "advanced"), [])

    def test_patient_attack_seen_by_advanced_defense_only(self):
        s = load_scenario(ROOT / "scenarios/05_patient_attack.json")
        self.assertEqual(self.rules(s, "simple"), [])
        self.assertEqual(self.rules(s, "advanced"), ["ACCUMULATION"])
        self.assertEqual(simulate(s, defense="advanced").counters["actual_blocks"], 5)

    def test_released_file_leaves_the_accumulation(self):
        steps = [block(0, "A"), block(1, "B"), {"t": 2, "action": "restore", "target": "A"}, block(60, "C")]
        settings = {"burst_threshold": 9, "accumulation_threshold": 2}
        self.assertEqual(self.rules(scenario(steps, "ABC", detection=settings), "advanced"), [])
        del steps[2]
        self.assertEqual(self.rules(scenario(steps, "ABC", detection=settings), "advanced"), ["ACCUMULATION"])

    def test_legitimate_activity_has_no_attack_technique(self):
        s = load_scenario(ROOT / "scenarios/04_legitimate_backup.json")
        self.assertTrue(all(e["technique"] is None for e in simulate(s).events))

    def test_burst_isolates_the_machine(self):
        s = scenario([block(i, f"F{i}") for i in range(5)], [f"F{i}" for i in range(5)])
        replay = simulate(s, defense="simple")
        self.assertEqual(replay.counters["blocked_peak"], 3)
        self.assertEqual([e["result"] for e in replay.events if e["action"] == "block"][-2:], ["denied"] * 2)

    def test_repeated_attempts_on_one_file_are_not_a_burst(self):
        self.assertEqual(self.rules(scenario([block(i, "F01") for i in range(6)])), [])

    def test_spaced_blocks_stay_under_the_burst_rule(self):
        s = scenario([block(20 * i, f"F{i}") for i in range(5)], [f"F{i}" for i in range(5)])
        self.assertEqual(self.rules(s), [])

    def test_window_edge(self):
        files = ["A", "B", "C"]
        self.assertEqual(self.rules(scenario([block(0, "A"), block(5, "B"), block(10, "C")], files)), ["BURST"])
        self.assertEqual(self.rules(scenario([block(0, "A"), block(5, "B"), block(10.1, "C")], files)), [])

    def test_decoy(self):
        s = scenario([block(0, "F01"), block(60, "F02")], [{"id": "F01", "decoy": True}, "F02"])
        self.assertEqual(self.rules(s), ["DECOY"])
        self.assertEqual(simulate(s, defense="simple").counters["blocked_peak"], 1)

    def test_reading_the_profile_alerts_without_isolating(self):
        s = scenario([{"t": 0, "action": "read_profile"}, block(1, "F01")],
                     profile={"credentials": [1], "cookies": [1]})
        self.assertEqual(self.rules(s), ["PROFILE"])
        self.assertEqual(simulate(s, defense="simple").counters["blocked_peak"], 1)


class TestAudit(unittest.TestCase):
    def setUp(self):
        s = load_scenario(ROOT / "scenarios/01_flash_attack.json")
        self.events = simulate(s, defense="none", start=START).events

    def test_every_scenario_passes_the_audit(self):
        for path in sorted((ROOT / "scenarios").glob("*.json")):
            for defense in DEFENSES:
                with self.subTest(path.name, defense=defense):
                    report = audit_journal(simulate(load_scenario(path), defense=defense).events)
                    self.assertEqual(report["anomalies"], [])
                    self.assertTrue(report["initial_state_restored"])

    def test_provided_examples_are_valid(self):
        examples = sorted((ROOT / "examples").glob("*.json"))
        self.assertTrue(examples)
        for path in examples:
            with self.subTest(path.name):
                events, _ = open_document(json.loads(path.read_text(encoding="utf-8")))
                self.assertTrue(audit_journal(events)["intact"])

    def test_forgeries_detected(self):
        def modify(e): e[6]["message"] = "Nothing to report."
        def remove(e): del e[6]
        def swap(e): e[5], e[6] = e[6], e[5]
        def truncate(e): e.pop()
        for forge in (modify, remove, swap, truncate):
            with self.subTest(forge.__name__):
                forged = copy.deepcopy(self.events)
                forge(forged)
                report = audit_journal(forged, 12)
                self.assertFalse(report["intact"])
                self.assertEqual(report["claim"]["verdict"], "undetermined")

    def test_lie_with_recomputed_chain(self):
        """Even with recomputed fingerprints, an inconsistent state is caught."""
        forged = copy.deepcopy(self.events)
        forged[4].update(result="no effect", after="available")
        for previous, event in zip([None] + forged, forged):
            if previous:
                event["previous"] = previous["fingerprint"]
            event["fingerprint"] = fingerprint(event)
        self.assertFalse(audit_journal(forged)["intact"])

    def test_foreign_document(self):
        for document in (None, [], {}, [1], [{"id": 1}], "text"):
            with self.subTest(document), self.assertRaises(JournalError):
                audit_journal(document)


class TestSeal(unittest.TestCase):
    KEY = b"test-only-key-0123456789abcdefghi"

    def setUp(self):
        s = load_scenario(ROOT / "scenarios/01_flash_attack.json")
        self.events = simulate(s, defense="advanced", start=START).events
        self.seal = seal_journal(self.events, self.KEY)

    def state(self, events, seal, key=KEY):
        report = audit_journal(events, seal=seal, key=key)
        return report["intact"], report["seal"]

    def test_authentic_journal(self):
        self.assertEqual(self.state(self.events, self.seal), (True, "valid"))

    def test_missing_seal_or_other_key(self):
        self.assertEqual(self.state(self.events, None), (False, "absent"))
        self.assertEqual(self.state(self.events, "é"), (False, "invalid"))
        self.assertEqual(self.state(self.events, self.seal, b"another-key"), (False, "invalid"))

    def test_beginner_stopped_by_the_chain(self):
        forged, _ = beginner(self.events)
        self.assertFalse(audit_journal(forged)["intact"])

    def test_expert_fools_the_chain_but_not_the_seal(self):
        for path in sorted((ROOT / "scenarios").glob("*.json")):
            with self.subTest(path.name):
                events = simulate(load_scenario(path), start=START).events
                forged, _ = expert(events)
                self.assertEqual(audit_journal(forged)["anomalies"], [])
                self.assertEqual(self.state(forged, seal_journal(events, self.KEY)), (False, "invalid"))

    def test_original_untouched_by_forgery(self):
        beginner(self.events)
        expert(self.events)
        self.assertEqual(self.state(self.events, self.seal), (True, "valid"))

    def test_nothing_to_hide(self):
        events = simulate(scenario([block(0, "F99")])).events
        with self.assertRaises(ForgeryImpossible):
            expert(events)


class TestBenchmark(unittest.TestCase):
    def test_reproducible(self):
        self.assertEqual(generate(60, 7), generate(60, 7))
        self.assertNotEqual(generate(60, 7), generate(60, 8))

    def test_consistent_measurements(self):
        result = evaluate(60, 7)
        for points in result["curves"].values():
            for point in points:
                for measurement in (point["detection"], point["false_alarms"]):
                    self.assertEqual(measurement["n"], 30)
                    self.assertTrue(0 <= measurement["low"] <= measurement["rate"] <= measurement["high"] <= 1)
        families = {f["family"]: f for f in result["families"]}
        self.assertEqual(families["Sequential backup"]["advanced"]["rate"], 0)

    def test_training_seed_rejected(self):
        for seed in (-1, TRAINING_SEED):
            with self.subTest(seed), self.assertRaises(ValueError):
                evaluate(60, seed)

    def test_count_out_of_range(self):
        for count in (0, 49, 1001):
            with self.subTest(count), self.assertRaises(ValueError):
                evaluate(count, 1)


class TestLearnedDefense(unittest.TestCase):
    def test_variables(self):
        s = scenario([block(0, "A"), block(4, "B"), {"t": 5, "action": "restore", "target": "A"}, block(12, "B")], "ABCD")
        tracker = Behavior(4)
        for event in simulate(s).events:
            tracker.record(event)
        measurements = tracker.measure(12)
        self.assertEqual((measurements["held"], measurements["speed"]), (0.1, 0.1))
        self.assertEqual((measurements["released"], measurements["spread"]), (0.5, 0.5))

    def test_training_finds_the_main_idea(self):
        """A little data is enough: holding files raises the risk, releasing them lowers it."""
        model = train(count=60, iterations=200)
        self.assertGreater(model["weights"]["held"], 0)
        self.assertLess(model["weights"]["released"], 0)

    def test_alert_is_explained(self):
        events = simulate(load_scenario(ROOT / "scenarios/05_patient_attack.json"), defense="learned").events
        alert = next(e for e in events if e["action"] == "alert")
        self.assertEqual(alert["target"], "RISK")
        self.assertIn("files blocked right now", alert["message"])

    def test_backup_left_alone(self):
        replay = simulate(load_scenario(ROOT / "scenarios/04_legitimate_backup.json"), defense="learned")
        self.assertFalse([e for e in replay.events if e["action"] == "isolate"])

    def test_decoy_still_active(self):
        s = scenario([block(0, "F01")], [{"id": "F01", "decoy": True}, "F02"])
        self.assertIn("DECOY", [e["target"] for e in simulate(s, defense="learned").events if e["action"] == "alert"])

    def test_probability_is_bounded(self):
        model = Model(dict.fromkeys(load_model().weights, 1e6), 0, 0.5)
        self.assertLessEqual(model.probability(dict.fromkeys(model.weights, 1.0)), 1)

    def test_disguised_attack_is_left_out_of_training(self):
        families = {e.family for e in generate(60, TRAINING_SEED)}
        self.assertTrue(families.isdisjoint(UNSEEN_FAMILIES))


class TestInvalidScenario(unittest.TestCase):
    def test_clear_messages(self):
        base = {"id": "x", "files": [{"id": "F01"}], "steps": [block(0, "F01")]}
        cases = [
            [], {**base, "id": ""}, {**base, "files": []}, {**base, "files": [{"id": "A"}, {"id": "A"}]},
            {**base, "steps": []}, {**base, "steps": [{"t": -1, "action": "block", "target": "F01"}]},
            {**base, "steps": [{"t": True, "action": "block", "target": "F01"}]},
            {**base, "steps": [{"t": float("nan"), "action": "block", "target": "F01"}]},
            {**base, "steps": [{"t": 0, "action": "encrypt", "target": "F01"}]},
            {**base, "steps": [{"t": 0, "action": ["block"], "target": "F01"}]},
            {**base, "steps": [{"t": 0, "action": "block"}]},
            {**base, "profile": {"bookmarks": []}}, {**base, "profile": {"cookies": 3}},
            {**base, "detection": {"burst_threshold": 0}}, {**base, "detection": {"hold_s": 0}}, {**base, "kind": "other"}, {**base, "title": "\ud800"},
        ]
        for data in cases:
            with self.subTest(data), self.assertRaises(ScenarioError):
                from_dict(data)


class TestCsv(unittest.TestCase):
    def test_formula_neutralized(self):
        replay = simulate(scenario([block(0, "=1+1")]), defense="none")
        self.assertIn(",'=1+1,", to_csv(replay.events))


if __name__ == "__main__":
    unittest.main()
