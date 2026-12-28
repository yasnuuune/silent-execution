"""Entry point: graphical interface by default, or command-line tools."""

import argparse
import json
import secrets
import sys
import webbrowser
from datetime import datetime
from pathlib import Path

from .audit import JournalError, audit_journal, open_document
from .benchmark import evaluate
from .calculator import CalculationError, calculate
from .detection import DEFENSES, NONE
from .engine import simulate
from .journal import seal_journal, to_csv, to_json
from .scenario import ScenarioError, load_scenario
from .server import LocalServer
from .training import save_model, train


class SealKeyError(ValueError):
    """The sealing key is missing or too short."""


def main(arguments: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        # The Windows console is not always UTF-8: a special character must not stop everything.
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    options = _parser().parse_args(arguments)
    try:
        return options.handler(options)
    except (ScenarioError, JournalError, CalculationError, SealKeyError) as error:
        print(f"Error: {error}", file=sys.stderr)
    except OSError as error:
        print(f"Error: {error}", file=sys.stderr)
    return 2


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="silent_execution", description=__doc__)
    parser.set_defaults(handler=_interface, port=8765, no_browser=False, key=None)
    commands = parser.add_subparsers(title="commands")

    interface = commands.add_parser("interface", help="open the interface (default)")
    interface.add_argument("--port", type=int, default=8765)
    interface.add_argument("--no-browser", action="store_true")
    interface.add_argument("--key", type=Path, help="key file, to check seals later")
    interface.set_defaults(handler=_interface)

    replay = commands.add_parser("replay", help="replay a scenario in the terminal")
    replay.add_argument("scenario", type=Path)
    replay.add_argument("--defense", choices=list(DEFENSES), default=NONE)
    replay.add_argument("--start", type=_date, help="start time, to get an identical journal")
    replay.add_argument("--export", type=Path, help="save the journal (.json or .csv)")
    replay.add_argument("--key", type=Path, help="key file, to seal the JSON export")
    replay.set_defaults(handler=_replay)

    audit = commands.add_parser("audit", help="check an exported JSON journal")
    audit.add_argument("journal", type=Path)
    audit.add_argument("--claim", type=int, help="number of unavailable files to check")
    audit.add_argument("--key", type=Path, help="key file, to check the seal")
    audit.set_defaults(handler=_audit)

    benchmark = commands.add_parser("benchmark", help="measure the defenses on randomly drawn scenarios")
    benchmark.add_argument("--count", type=int, default=300)
    benchmark.add_argument("--seed", type=int, default=2026)
    benchmark.set_defaults(handler=_benchmark)

    training = commands.add_parser("train", help="learn the weights of the learned defense again")
    training.add_argument("--save", action="store_true", help="replace model.json")
    training.set_defaults(handler=_train)

    key = commands.add_parser("create-key", help="create a sealing key")
    key.add_argument("file", type=Path)
    key.set_defaults(handler=_create_key)

    calculation = commands.add_parser("calculate", help="evaluate a calculation")
    calculation.add_argument("expression")
    calculation.set_defaults(handler=_calculate)
    return parser


def _date(text: str) -> datetime:
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError("expected format: 2026-12-28T10:00:00+01:00") from None


def _interface(options: argparse.Namespace) -> int:
    try:
        server = LocalServer(options.port, _read_key(options.key))
    except (OSError, OverflowError):
        print(f"Error: port {options.port} cannot be used. "
              "Try: python -m silent_execution interface --port 0", file=sys.stderr)
        return 2
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"Silent Execution: {url}\nCtrl+C to stop.")
    if not options.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()
    return 0


def _replay(options: argparse.Namespace) -> int:
    if options.export and options.export.suffix.lower() not in (".json", ".csv"):
        print("Error: the export must end with .json or .csv.", file=sys.stderr)
        return 2
    key = _read_key(options.key)
    scenario = load_scenario(options.scenario)
    replay = simulate(scenario, defense=options.defense, start=options.start)

    print(f"{scenario.title} (defense: {options.defense})\n")
    for e in replay.events:
        time = datetime.fromisoformat(e["time"]).strftime("%H:%M:%S")
        print(f"{e['id']}  {time}  {e['action']:<11}  {e['target']:<14}  {e['result']:<10}  {e['message']}")

    c = replay.counters
    print("\nProfile entries read")
    for category, count in c["entries_read"].items():
        print(f"  {category:<13} {'missing' if count is None else count}")
    print("\nUnavailable files")
    print(f"  before {c['blocked_before']}, at peak {c['blocked_peak']}, after {c['blocked_after']}")
    print(f"  block attempts: {c['attempts']}, actual state changes: {c['actual_blocks']}")

    if options.export:
        if options.export.suffix.lower() == ".csv":
            # Excel only recognizes a UTF-8 CSV if the file starts with a BOM.
            options.export.write_text(to_csv(replay.events), encoding="utf-8-sig", newline="\n")
        else:
            seal = seal_journal(replay.events, key) if key else None
            options.export.write_text(to_json(replay.events, seal), encoding="utf-8", newline="\n")
        print(f"\nJournal saved: {options.export}")
    return 0


def _audit(options: argparse.Namespace) -> int:
    try:
        document = json.loads(options.journal.read_text(encoding="utf-8-sig"))
    except ValueError:
        raise JournalError("The journal is not a valid JSON file.") from None
    events, seal = open_document(document)
    report = audit_journal(events, options.claim, seal=seal, key=_read_key(options.key))

    print("Journal is consistent." if report["intact"] else "Journal rejected:")
    for anomaly in report["anomalies"]:
        print(f"  {anomaly}")
    print(f"Seal: {report['seal']}")
    print(f"Block attempts: {report['attempts']} ({', '.join(report['attempt_ids']) or 'none'})")
    print(f"Distinct files actually blocked: {report['files_affected']}")
    for file, evidence in report["block_evidence"].items():
        print(f"  {file}: {', '.join(evidence)}")
    print(f"Back to the initial state: {'yes' if report['initial_state_restored'] else 'no'}"
          f" ({', '.join(report['restore_evidence']) or 'no effective restore'})")
    if "claim" in report:
        judgment = report["claim"]
        print(f"Claim \"{options.claim} unavailable files\": {judgment['verdict']}."
              f"\n  {judgment['explanation']}")
    return 0 if report["intact"] else 1


def _benchmark(options: argparse.Namespace) -> int:
    try:
        result = evaluate(options.count, options.seed)
    except ValueError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2
    print(f"{result['count']} generated scenarios, seed {result['seed']}\n")
    print(f"{'Defense':<10}{'Threshold':>10}{'Attacks detected':>18}{'False alarms':>14}{'Files lost':>12}")
    for defense, points in result["curves"].items():
        for p in points:
            print(f"{defense:<10}{p['threshold']:>10g}{p['detection']['rate']:>18.1%}"
                  f"{p['false_alarms']['rate']:>14.1%}{p['files_lost']:>12.1%}")
    settings = result["settings"]
    print("\nShare of scenarios isolated, with " + ", ".join(f"{d} at {s:g}" for d, s in settings.items()))
    for f in result["families"]:
        print(f"  {f['family']:<25}" + "".join(f"  {d} {f[d]['rate']:>6.1%}" for d in settings)
              + ("  (never seen in training)" if f["unseen"] else ""))
    return 0


def _train(options: argparse.Namespace) -> int:
    print("Training…")
    model = train()
    print(json.dumps(model, ensure_ascii=False, indent=2))
    if options.save_model:
        save_model(model)
        print("Model saved.")
    return 0


def _create_key(options: argparse.Namespace) -> int:
    # Mode "x" refuses to overwrite an existing key: its seals could no longer be checked.
    with options.file.open("x", encoding="ascii") as file:
        file.write(secrets.token_hex(32))
    print(f"Key created: {options.file}. Keep it out of the Git repository and away from the journals.")
    return 0


def _read_key(path: Path | None) -> bytes | None:
    if path is None:
        return None
    key = path.read_bytes().strip()
    if len(key) < 32:
        raise SealKeyError("The key is too short. Create one with the create-key command.")
    return key


def _calculate(options: argparse.Namespace) -> int:
    print(calculate(options.expression))
    return 0


if __name__ == "__main__":
    sys.exit(main())
