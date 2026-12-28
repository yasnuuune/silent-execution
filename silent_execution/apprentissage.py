"""Entraînement de la défense apprise, par descente de gradient.

Trois jeux de scénarios séparés, pour ne pas noter le modèle sur ce qu'il a déjà vu :
entraînement (apprendre les poids), validation (choisir le seuil), test (le banc d'essai).
"""

import json

from .campagne import GRAINE_ENTRAINEMENT, GRAINE_VALIDATION, SEUILS_RISQUE, Essai, generer, resumer
from .comportement import MODELE, VARIABLES, Comportement, Modele, sigmoide
from .detection import APPRISE, AUCUNE
from .moteur import rejouer
from .scenario import ATTAQUE

NOMBRE = 600
ITERATIONS = 1500
PAS = 2.0
REGULARISATION = 1e-4
FAUSSES_ALERTES_MAX = 0.05


def entrainer(nombre: int = NOMBRE, iterations: int = ITERATIONS) -> dict:
    exemples = _preparer(generer(nombre, GRAINE_ENTRAINEMENT))
    poids, biais = _descendre(exemples, iterations)
    modele = Modele(poids, biais, seuil=0.5)

    validation = generer(nombre, GRAINE_VALIDATION)
    points = [resumer(validation, APPRISE, seuil, modele) for seuil in SEUILS_RISQUE]
    acceptables = [p for p in points if p["fausses_alertes"]["taux"] <= FAUSSES_ALERTES_MAX]
    # Parmi les seuils qui dérangent peu, on garde celui qui perd le moins de fichiers.
    choisi = min(acceptables or points[-1:], key=lambda p: p["fichiers_perdus"])
    return {
        "poids": {nom: round(valeur, 4) for nom, valeur in poids.items()},
        "biais": round(biais, 4),
        "seuil": choisi["seuil"],
        "scenarios_entrainement": nombre,
        "graine_entrainement": GRAINE_ENTRAINEMENT,
        "graine_validation": GRAINE_VALIDATION,
    }


def enregistrer(modele: dict) -> None:
    MODELE.write_text(json.dumps(modele, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _preparer(essais: list[Essai]) -> list[tuple[list[float], int, float]]:
    """Un exemple par blocage : (variables, 1 si attaque, importance)."""
    exemples = []
    for essai in essais:
        suivi = Comportement(len(essai.scenario.fichiers))
        mesures = []
        for evenement in rejouer(essai.scenario, defense=AUCUNE).evenements:
            suivi.noter(evenement)
            if evenement["action"] == "bloquer":
                mesures.append(list(suivi.mesurer(evenement["t"]).values()))
        attaque = int(essai.scenario.nature == ATTAQUE)
        # Chaque scénario pèse autant, qu'il compte 2 ou 20 blocages.
        exemples += [(mesure, attaque, 1 / (len(mesures) * len(essais))) for mesure in mesures]
    return exemples


def _descendre(exemples: list[tuple[list[float], int, float]], iterations: int) -> tuple[dict[str, float], float]:
    poids, biais = [0.0] * len(VARIABLES), 0.0
    for _ in range(iterations):
        gradient, gradient_biais = [REGULARISATION * p for p in poids], 0.0
        for variables, attaque, importance in exemples:
            z = biais + sum(p * v for p, v in zip(poids, variables))
            erreur = (sigmoide(z) - attaque) * importance
            gradient_biais += erreur
            for i, valeur in enumerate(variables):
                gradient[i] += erreur * valeur
        poids = [p - PAS * g for p, g in zip(poids, gradient)]
        biais -= PAS * gradient_biais
    return dict(zip(VARIABLES, poids)), biais
