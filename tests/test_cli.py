import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from silent_execution import __main__ as cli

FLASH = str(Path(__file__).parent.parent / "scenarios/01_flash_attack.json")


class TestCommandLine(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def run_cli(self, *arguments):
        output, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            code = cli.main([str(a) for a in arguments])
        return code, output.getvalue(), errors.getvalue()

    def test_calculate(self):
        self.assertEqual(self.run_cli("calculate", "12.5*4")[:2], (0, "50\n"))
        self.assertEqual(self.run_cli("calculate", "1/0")[0], 2)

    def test_sealed_replay_then_audit(self):
        key, journal = self.folder / "a.key", self.folder / "journal.json"
        self.assertEqual(self.run_cli("create-key", key)[0], 0)
        self.assertEqual(self.run_cli("replay", FLASH, "--defense", "advanced", "--key", key, "--export", journal)[0], 0)
        code, output, _ = self.run_cli("audit", journal, "--key", key, "--claim", 13)
        self.assertEqual(code, 0)
        self.assertIn("Seal: valid", output)
        self.assertIn("refuted", output)

    def test_modified_journal_rejected(self):
        journal = self.folder / "journal.json"
        self.run_cli("replay", FLASH, "--export", journal)
        document = json.loads(journal.read_text(encoding="utf-8"))
        document["events"][4]["message"] = "Nothing to report."
        journal.write_text(json.dumps(document), encoding="utf-8")
        self.assertEqual(self.run_cli("audit", journal)[0], 1)

    def test_csv_export(self):
        journal = self.folder / "journal.csv"
        self.assertEqual(self.run_cli("replay", FLASH, "--export", journal)[0], 0)
        self.assertTrue(journal.read_text(encoding="utf-8-sig").startswith("id,time,"))

    def test_benchmark(self):
        code, output, _ = self.run_cli("benchmark", "--count", 50, "--seed", 1)
        self.assertEqual(code, 0)
        self.assertIn("Disguised attack", output)
        self.assertEqual(self.run_cli("benchmark", "--count", 1)[0], 2)

    def test_train_saves_only_on_request(self):
        with mock.patch.object(cli, "train", return_value={}), mock.patch.object(cli, "save_model") as save:
            self.assertEqual(self.run_cli("train")[0], 0)
            save.assert_not_called()
            self.assertEqual(self.run_cli("train", "--save")[0], 0)
            save.assert_called_once()

    def test_interface_starts_and_stops(self):
        with mock.patch.object(cli.LocalServer, "serve_forever", side_effect=KeyboardInterrupt):
            code, output, _ = self.run_cli("interface", "--port", 0, "--no-browser")
        self.assertEqual(code, 0)
        self.assertIn("http://127.0.0.1:", output)

    def test_clear_errors(self):
        for arguments in (("replay", "missing.json"), ("replay", FLASH, "--export", "journal.txt"), ("audit", FLASH)):
            with self.subTest(arguments):
                code, _, errors = self.run_cli(*arguments)
                self.assertEqual(code, 2)
                self.assertIn("Error:", errors)


if __name__ == "__main__":
    unittest.main()
