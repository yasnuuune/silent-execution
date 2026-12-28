"""Défense apprise : décrit un comportement en cinq nombres et calcule un risque.

Le modèle est une régression logistique. Chaque nombre est multiplié par un poids
appris, le tout est additionné, puis converti en probabilité entre 0 et 1. Ce choix
est moins puissant qu'un réseau de neurones, mais chaque décision s'explique.
"""

import json
import math
from collections import deque
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from .registre import REUSSI

MODELE = Path(__file__).parent / "modele.json"
FENETRE_S = 10

VARIABLES = {
    "retenus": "fichiers bloqués en ce moment",
    "vitesse": "fichiers bloqués en 10 s",
    "liberes": "part de fichiers libérés",
    "anciennete": "durée des blocages en cours",
    "etendue": "part du parc déjà touchée",
}


class Comportement:
    """Résume ce qui s'est passé jusqu'ici. Ne regarde jamais les événements futurs."""

    def __init__(self, nombre_fichiers: int):
        self.nombre_fichiers = nombre_fichiers
        self._depuis: dict[str, float] = {}
        self._touches: set[str] = set()
        self._recents: deque[tuple[float, str]] = deque()
        self._blocages = 0
        self._liberations = 0

    def noter(self, evenement: dict) -> None:
        if evenement["resultat"] != REUSSI:
            return
        t, cible = evenement["t"], evenement["cible"]
        if evenement["action"] == "bloquer":
            self._blocages += 1
            self._depuis[cible] = t
            self._touches.add(cible)
            self._recents.append((t, cible))
        elif evenement["action"] == "restaurer" and self._depuis.pop(cible, None) is not None:
            self._liberations += 1

    def mesurer(self, t: float) -> dict[str, float]:
        """Les cinq variables, ramenées à peu près entre 0 et 1."""
        while self._recents and t - self._recents[0][0] > FENETRE_S:
            self._recents.popleft()
        durees = [t - debut for debut in self._depuis.values()]
        moyenne = sum(durees) / len(durees) if durees else 0
        return {
            "retenus": len(self._depuis) / 10,
            "vitesse": len({cible for _, cible in self._recents}) / 10,
            "liberes": self._liberations / self._blocages if self._blocages else 0,
            "anciennete": min(1.0, math.log1p(moyenne) / math.log1p(300)),
            "etendue": len(self._touches) / self.nombre_fichiers,
        }


@dataclass(frozen=True)
class Modele:
    poids: dict[str, float]
    biais: float
    seuil: float

    def probabilite(self, variables: dict[str, float]) -> float:
        return sigmoide(self.biais + sum(self.poids[nom] * variables[nom] for nom in VARIABLES))

    def raisons(self, variables: dict[str, float], nombre: int = 2) -> list[str]:
        """Les variables qui ont le plus augmenté le risque."""
        apports = {nom: self.poids[nom] * variables[nom] for nom in VARIABLES}
        principales = sorted(apports, key=apports.get, reverse=True)[:nombre]
        return [VARIABLES[nom] for nom in principales if apports[nom] > 0]


@cache
def charger_modele() -> Modele:
    donnees = json.loads(MODELE.read_text(encoding="utf-8"))
    return Modele(donnees["poids"], donnees["biais"], donnees["seuil"])


def sigmoide(z: float) -> float:
    return 1 / (1 + math.exp(-max(-60.0, min(60.0, z))))
