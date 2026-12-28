"""Serveur local de l'interface. Il n'écoute que sur 127.0.0.1."""

import json
import os
import secrets
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .audit import ErreurJournal, auditer, ouvrir_document
from .calculatrice import ErreurCalcul, calculer
from .campagne import evaluer
from .detection import DEFENSES
from .falsification import FalsificationImpossible, debutant, expert
from .journal import en_csv, sceller
from .moteur import rejouer
from .scenario import ErreurScenario, Scenario, charger, depuis_dict

WEB = Path(__file__).parent / "web"
SCENARIOS = Path(__file__).parent.parent / "scenarios"
TAILLE_MAX = 20_000_000

# Liste fermée : aucun chemin reçu du navigateur ne sert à ouvrir un fichier.
PAGES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/polices/texte.woff2": ("polices/texte.woff2", "font/woff2"),
    "/polices/ruban.woff2": ("polices/ruban.woff2", "font/woff2"),
}


class ErreurRequete(ValueError):
    """Requête mal formée."""


def charger_scenarios(dossier: Path = SCENARIOS) -> dict[str, Scenario]:
    scenarios = (charger(chemin) for chemin in sorted(dossier.glob("*.json")))
    return {s.id: s for s in scenarios}


class ServeurLocal(ThreadingHTTPServer):
    # Sous Windows, cette option laisserait deux programmes partager le même port.
    allow_reuse_address = os.name != "nt"

    def __init__(self, port: int = 0, cle: bytes | None = None):
        # Sans clé fournie, les sceaux restent vérifiables jusqu'à l'arrêt du programme.
        self.cle = cle or secrets.token_bytes(32)
        self.scenarios = charger_scenarios()
        super().__init__(("127.0.0.1", port), _Gestionnaire)


class _Gestionnaire(BaseHTTPRequestHandler):
    server: ServeurLocal

    def do_GET(self) -> None:
        if not self._hote_local():
            return
        if self.path == "/api/scenarios":
            self._repondre_json([_resume(s) for s in self.server.scenarios.values()])
        elif self.path in PAGES:
            nom, type_contenu = PAGES[self.path]
            self._repondre((WEB / nom).read_bytes(), type_contenu)
        else:
            self._erreur(HTTPStatus.NOT_FOUND, "Page introuvable.")

    def do_POST(self) -> None:
        if not self._hote_local():
            return
        routes = {
            "/api/calculer": self._calculer,
            "/api/simuler": self._simuler,
            "/api/auditer": self._auditer,
            "/api/csv": self._csv,
            "/api/falsifier": self._falsifier,
            "/api/campagne": self._campagne,
        }
        if self.path not in routes:
            self._erreur(HTTPStatus.NOT_FOUND, "Page introuvable.")
            return
        try:
            self._repondre_json(routes[self.path](self._corps()))
        except (ErreurCalcul, ErreurScenario, ErreurJournal, ErreurRequete, FalsificationImpossible) as erreur:
            self._erreur(HTTPStatus.BAD_REQUEST, str(erreur))

    def _calculer(self, corps: dict) -> dict:
        expression = corps.get("expression")
        if not isinstance(expression, str):
            raise ErreurRequete("Expression manquante.")
        return {"resultat": calculer(expression)}

    def _simuler(self, corps: dict) -> dict:
        if "scenario" in corps:
            scenario = depuis_dict(corps["scenario"])
        elif isinstance(corps.get("id"), str) and corps["id"] in self.server.scenarios:
            scenario = self.server.scenarios[corps["id"]]
        else:
            raise ErreurRequete("Scénario introuvable.")
        return {"scenario": _resume(scenario), "rejeux": _comparer(scenario, self.server.cle)}

    def _auditer(self, corps: dict) -> dict:
        affirmation = corps.get("affirmation")
        if affirmation is not None and (type(affirmation) is not int or affirmation < 0):
            raise ErreurRequete("Le nombre de fichiers doit être un entier positif ou nul.")
        evenements, sceau = ouvrir_document(corps.get("journal"))
        return auditer(evenements, affirmation, sceau=sceau, cle=self.server.cle)

    def _csv(self, corps: dict) -> dict:
        auditer(corps.get("evenements"))
        return {"csv": en_csv(corps["evenements"])}

    def _falsifier(self, corps: dict) -> dict:
        """Falsifie une copie, puis la soumet à un audit sans clé et à un audit avec clé."""
        faussaire = {"debutant": debutant, "expert": expert}.get(str(corps.get("faussaire")))
        if faussaire is None:
            raise ErreurRequete("Faussaire inconnu.")
        evenements, sceau = ouvrir_document(corps.get("journal"))
        if not auditer(evenements)["integre"]:
            raise ErreurRequete("Ce journal est déjà incohérent.")
        copie, explication = faussaire(evenements)
        return {
            "explication": explication,
            "chaine_seule": auditer(copie),
            "chaine_et_sceau": auditer(copie, sceau=sceau, cle=self.server.cle),
        }

    def _campagne(self, corps: dict) -> dict:
        nombre, graine = corps.get("nombre"), corps.get("graine")
        if type(nombre) is not int or type(graine) is not int:
            raise ErreurRequete("Le nombre de scénarios et la graine doivent être des entiers.")
        try:
            return evaluer(nombre, graine)
        except ValueError as erreur:
            raise ErreurRequete(str(erreur)) from None

    def _corps(self) -> dict:
        # Exiger du JSON empêche un formulaire d'un autre site d'atteindre l'API.
        if self.headers.get_content_type() != "application/json":
            raise ErreurRequete("Le corps doit être en JSON.")
        try:
            taille = int(self.headers.get("Content-Length", ""))
        except ValueError:
            raise ErreurRequete("Taille du corps manquante.") from None
        if not 0 < taille <= TAILLE_MAX:
            self.close_connection = True
            raise ErreurRequete("Fichier vide ou trop volumineux.")
        try:
            corps = json.loads(self.rfile.read(taille))
        except (ValueError, RecursionError):
            raise ErreurRequete("JSON invalide.") from None
        if not isinstance(corps, dict):
            raise ErreurRequete("Le corps doit être un objet JSON.")
        return corps

    def _hote_local(self) -> bool:
        # Contre le DNS rebinding : un nom de domaine externe peut pointer vers 127.0.0.1.
        port = self.server.server_address[1]
        if self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return True
        self.close_connection = True
        self._erreur(HTTPStatus.FORBIDDEN, "Accès local uniquement.")
        return False

    def _repondre_json(self, donnees: object, statut: HTTPStatus = HTTPStatus.OK) -> None:
        contenu = json.dumps(donnees).encode("ascii")
        self._repondre(contenu, "application/json; charset=utf-8", statut)

    def _erreur(self, statut: HTTPStatus, message: str) -> None:
        self._repondre_json({"erreur": message}, statut)

    def _repondre(self, contenu: bytes, type_contenu: str, statut: HTTPStatus = HTTPStatus.OK) -> None:
        self.send_response(statut)
        self.send_header("Content-Type", type_contenu)
        self.send_header("Content-Length", str(len(contenu)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'",
        )
        self.end_headers()
        self.wfile.write(contenu)

    def log_message(self, format: str, *args: object) -> None:
        """Le terminal reste lisible : seules les erreurs du serveur s'affichent."""


def _comparer(scenario: Scenario, cle: bytes) -> dict:
    """Rejoue le même incident avec chaque défense."""
    resultat = {}
    for defense in DEFENSES:
        rejeu = rejouer(scenario, defense=defense)
        resultat[defense] = {
            "evenements": rejeu.evenements,
            "sceau": sceller(rejeu.evenements, cle),
            "compteurs": rejeu.compteurs,
            "audit": auditer(rejeu.evenements),
        }
    return resultat


def _resume(scenario: Scenario) -> dict:
    return {
        "id": scenario.id,
        "titre": scenario.titre,
        "nature": scenario.nature,
        "description": scenario.description,
        "fichiers": [
            {"id": f.id, "nom": f.nom, "etat": f.etat_initial, "leurre": f.leurre}
            for f in scenario.fichiers
        ],
    }
