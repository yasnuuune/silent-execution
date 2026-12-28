"""Local server for the interface. It only listens on 127.0.0.1."""

import json
import os
import secrets
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .audit import JournalError, audit_journal, open_document
from .benchmark import evaluate
from .calculator import CalculationError, calculate
from .detection import DEFENSES
from .engine import simulate
from .forgery import ForgeryImpossible, beginner, expert
from .journal import seal_journal, to_csv
from .scenario import Scenario, ScenarioError, from_dict, load_scenario

WEB = Path(__file__).parent / "web"
SCENARIOS = Path(__file__).parent.parent / "scenarios"
MAX_SIZE = 20_000_000

# Closed list: no path received from the browser is used to open a file.
PAGES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/fonts/text.woff2": ("fonts/text.woff2", "font/woff2"),
    "/fonts/tape.woff2": ("fonts/tape.woff2", "font/woff2"),
}


class RequestError(ValueError):
    """Malformed request."""


def load_scenarios(folder: Path = SCENARIOS) -> dict[str, Scenario]:
    scenarios = (load_scenario(path) for path in sorted(folder.glob("*.json")))
    return {s.id: s for s in scenarios}


class LocalServer(ThreadingHTTPServer):
    # On Windows, this option would let two programs share the same port.
    allow_reuse_address = os.name != "nt"

    def __init__(self, port: int = 0, key: bytes | None = None):
        # Without a key, the seals can be checked until the program stops.
        self.key = key or secrets.token_bytes(32)
        self.scenarios = load_scenarios()
        super().__init__(("127.0.0.1", port), _Handler)


class _Handler(BaseHTTPRequestHandler):
    server: LocalServer

    def do_GET(self) -> None:
        if not self._is_local_host():
            return
        if self.path == "/api/scenarios":
            self._reply_json([_summary(s) for s in self.server.scenarios.values()])
        elif self.path in PAGES:
            name, content_type = PAGES[self.path]
            self._reply((WEB / name).read_bytes(), content_type)
        else:
            self._error(HTTPStatus.NOT_FOUND, "Page not found.")

    def do_POST(self) -> None:
        if not self._is_local_host():
            return
        routes = {
            "/api/calculate": self._calculate,
            "/api/simulate": self._simulate,
            "/api/audit": self._audit,
            "/api/csv": self._csv,
            "/api/forge": self._forge,
            "/api/benchmark": self._benchmark,
        }
        if self.path not in routes:
            self._error(HTTPStatus.NOT_FOUND, "Page not found.")
            return
        try:
            self._reply_json(routes[self.path](self._body()))
        except (CalculationError, ScenarioError, JournalError, RequestError, ForgeryImpossible) as error:
            self._error(HTTPStatus.BAD_REQUEST, str(error))

    def _calculate(self, body: dict) -> dict:
        expression = body.get("expression")
        if not isinstance(expression, str):
            raise RequestError("Missing expression.")
        return {"result": calculate(expression)}

    def _simulate(self, body: dict) -> dict:
        if "scenario" in body:
            scenario = from_dict(body["scenario"])
        elif isinstance(body.get("id"), str) and body["id"] in self.server.scenarios:
            scenario = self.server.scenarios[body["id"]]
        else:
            raise RequestError("Scenario not found.")
        return {"scenario": _summary(scenario), "replays": _compare(scenario, self.server.key)}

    def _audit(self, body: dict) -> dict:
        claim = body.get("claim")
        if claim is not None and (type(claim) is not int or claim < 0):
            raise RequestError("The number of files must be zero or a positive integer.")
        events, seal = open_document(body.get("journal"))
        return audit_journal(events, claim, seal=seal, key=self.server.key)

    def _csv(self, body: dict) -> dict:
        audit_journal(body.get("events"))
        return {"csv": to_csv(body["events"])}

    def _forge(self, body: dict) -> dict:
        """Forges a copy, then submits it to an audit without the key and one with it."""
        forger = {"beginner": beginner, "expert": expert}.get(str(body.get("forger")))
        if forger is None:
            raise RequestError("Unknown forger.")
        events, seal = open_document(body.get("journal"))
        if not audit_journal(events)["intact"]:
            raise RequestError("This journal is already inconsistent.")
        forged, explanation = forger(events)
        return {
            "explanation": explanation,
            "chain_only": audit_journal(forged),
            "chain_and_seal": audit_journal(forged, seal=seal, key=self.server.key),
        }

    def _benchmark(self, body: dict) -> dict:
        count, seed = body.get("count"), body.get("seed")
        if type(count) is not int or type(seed) is not int:
            raise RequestError("The number of scenarios and the seed must be integers.")
        try:
            return evaluate(count, seed)
        except ValueError as error:
            raise RequestError(str(error)) from None

    def _body(self) -> dict:
        # Requiring JSON stops a form on another site from reaching the API.
        if self.headers.get_content_type() != "application/json":
            raise RequestError("The body must be JSON.")
        try:
            size = int(self.headers.get("Content-Length", ""))
        except ValueError:
            raise RequestError("Missing body size.") from None
        if not 0 < size <= MAX_SIZE:
            self.close_connection = True
            raise RequestError("Empty or oversized file.")
        try:
            body = json.loads(self.rfile.read(size))
        except (ValueError, RecursionError):
            raise RequestError("Invalid JSON.") from None
        if not isinstance(body, dict):
            raise RequestError("The body must be a JSON object.")
        return body

    def _is_local_host(self) -> bool:
        # Against DNS rebinding: an external domain name can point to 127.0.0.1.
        port = self.server.server_address[1]
        if self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return True
        self.close_connection = True
        self._error(HTTPStatus.FORBIDDEN, "Local access only.")
        return False

    def _reply_json(self, data: object, status: HTTPStatus = HTTPStatus.OK) -> None:
        content = json.dumps(data).encode("ascii")
        self._reply(content, "application/json; charset=utf-8", status)

    def _error(self, status: HTTPStatus, message: str) -> None:
        self._reply_json({"error": message}, status)

    def _reply(self, content: bytes, content_type: str, status: HTTPStatus = HTTPStatus.OK) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'",
        )
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, format: str, *args: object) -> None:
        """Keeps the terminal readable: only server errors are shown."""


def _compare(scenario: Scenario, key: bytes) -> dict:
    """Replays the same incident with each defense."""
    result = {}
    for defense in DEFENSES:
        replay = simulate(scenario, defense=defense)
        result[defense] = {
            "events": replay.events,
            "seal": seal_journal(replay.events, key),
            "counters": replay.counters,
            "audit": audit_journal(replay.events),
        }
    return result


def _summary(scenario: Scenario) -> dict:
    return {
        "id": scenario.id,
        "title": scenario.title,
        "kind": scenario.kind,
        "description": scenario.description,
        "files": [
            {"id": f.id, "name": f.name, "state": f.initial_state, "decoy": f.decoy}
            for f in scenario.files
        ],
    }
