"""Banc d'essai : mesure les défenses sur des centaines de scénarios tirés au sort.

Une bonne défense arrête les attaques sans couper les activités légitimes. Les
deux se mesurent ensemble : isoler tout le monde donnerait 100 % de détection.
"""

import math
import random
from dataclasses import dataclass, replace
from statistics import mean

from .comportement import VARIABLES, Modele, charger_modele
from .detection import APPRISE, AVANCEE, SIMPLE, DetecteurAppris
from .moteur import rejouer
from .registre import REUSSI, FichierFictif
from .scenario import ATTAQUE, LEGITIME, Etape, Scenario

SEUILS = range(2, 9)
SEUIL_PAR_DEFAUT = 3
SEUILS_RISQUE = (0.5, 0.6, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95, 0.98)
# Réservées : le banc d'essai ne doit jamais noter le modèle sur ses scénarios d'apprentissage.
GRAINE_ENTRAINEMENT, GRAINE_VALIDATION = 1_000_001, 1_000_002
NOMBRE_MIN, NOMBRE_MAX = 50, 1000


@dataclass(frozen=True)
class Essai:
    famille: str
    scenario: Scenario


def _attaque_eclair(alea: random.Random, fichiers: list[str]) -> list[Etape]:
    return _bloquer_sans_liberer(alea, fichiers, lambda: alea.uniform(0.3, 2))


def _attaque_lente(alea: random.Random, fichiers: list[str]) -> list[Etape]:
    return _bloquer_sans_liberer(alea, fichiers, lambda: alea.uniform(8, 40))


def _attaque_irreguliere(alea: random.Random, fichiers: list[str]) -> list[Etape]:
    return _bloquer_sans_liberer(alea, fichiers, lambda: alea.choice((alea.uniform(0.3, 2), alea.uniform(15, 60))))


def _sauvegarde_sequentielle(alea: random.Random, fichiers: list[str]) -> list[Etape]:
    """Un fichier à la fois, libéré avant de passer au suivant."""
    t, etapes = 0.0, []
    for fichier in fichiers:
        duree = alea.uniform(0.2, 3)
        etapes += [Etape(t, "bloquer", fichier), Etape(t + duree, "restaurer", fichier)]
        t += duree + alea.uniform(0.1, 1)
    return etapes


def _sauvegarde_parallele(alea: random.Random, fichiers: list[str]) -> list[Etape]:
    """Plusieurs fichiers tenus en même temps, par lots."""
    t, etapes, lot = 0.0, [], alea.randint(2, 5)
    for debut in range(0, len(fichiers), lot):
        fins = []
        for fichier in fichiers[debut:debut + lot]:
            fins.append(t + alea.uniform(1, 12))
            etapes += [Etape(t, "bloquer", fichier), Etape(fins[-1], "restaurer", fichier)]
        t = max(fins) + alea.uniform(0.1, 1)
    return etapes


def _bureautique(alea: random.Random, fichiers: list[str]) -> list[Etape]:
    """Une personne garde quelques documents ouverts pendant plusieurs minutes."""
    etapes = []
    for fichier in alea.sample(fichiers, alea.randint(1, 5)):
        t = alea.uniform(0, 300)
        etapes += [Etape(t, "bloquer", fichier), Etape(t + alea.uniform(30, 600), "restaurer", fichier)]
    return etapes


def _attaque_deguisee(alea: random.Random, fichiers: list[str]) -> list[Etape]:
    """Imite une sauvegarde : entre deux vrais blocages, elle bloque et libère des fichiers appâts."""
    appats, victimes = fichiers[:2], fichiers[2:]
    t, etapes = 0.0, []
    for victime in victimes:
        for appat in appats:
            duree = alea.uniform(0.2, 2)
            etapes += [Etape(t, "bloquer", appat), Etape(t + duree, "restaurer", appat)]
            t += duree + alea.uniform(0.1, 1)
        etapes.append(Etape(t, "bloquer", victime))
        t += alea.uniform(1, 8)
    return etapes


FAMILLES = {
    "Attaque éclair": (ATTAQUE, _attaque_eclair),
    "Attaque lente": (ATTAQUE, _attaque_lente),
    "Attaque irrégulière": (ATTAQUE, _attaque_irreguliere),
    "Sauvegarde séquentielle": (LEGITIME, _sauvegarde_sequentielle),
    "Sauvegarde parallèle": (LEGITIME, _sauvegarde_parallele),
    "Travail bureautique": (LEGITIME, _bureautique),
}


# Absente de l'entraînement, pour voir ce que valent les défenses face à l'inconnu.
FAMILLES_INEDITES = {"Attaque déguisée": (ATTAQUE, _attaque_deguisee)}


def generer(nombre: int, graine: int, familles: dict = FAMILLES) -> list[Essai]:
    """Même nombre et même graine : mêmes scénarios."""
    alea = random.Random(graine)
    noms = list(familles)
    return [_tirer(alea, noms[i % len(noms)], familles[noms[i % len(noms)]], i) for i in range(nombre)]


def evaluer(nombre: int = 300, graine: int = 2026) -> dict:
    if not NOMBRE_MIN <= nombre <= NOMBRE_MAX:
        raise ValueError(f"Le nombre de scénarios doit être compris entre {NOMBRE_MIN} et {NOMBRE_MAX}.")
    if not 0 <= graine < GRAINE_ENTRAINEMENT:
        raise ValueError(f"La graine doit être comprise entre 0 et {GRAINE_ENTRAINEMENT - 1}.")
    essais = generer(nombre, graine)
    inedits = generer(max(1, nombre // len(FAMILLES)), graine, FAMILLES_INEDITES)
    reglages = {SIMPLE: SEUIL_PAR_DEFAUT, AVANCEE: SEUIL_PAR_DEFAUT, APPRISE: charger_modele().seuil}
    seuils = {SIMPLE: SEUILS, AVANCEE: SEUILS, APPRISE: SEUILS_RISQUE}

    familles = []
    for nom, (nature, _) in (FAMILLES | FAMILLES_INEDITES).items():
        concernes = [e for e in essais + inedits if e.famille == nom]
        familles.append({"famille": nom, "nature": nature, "inedite": nom in FAMILLES_INEDITES} | {
            defense: _taux([_mesurer(e.scenario, defense, seuil)[0] for e in concernes])
            for defense, seuil in reglages.items()
        })
    return {
        "nombre": nombre, "graine": graine, "reglages": reglages, "familles": familles,
        "modele": [{"variable": VARIABLES[nom], "poids": poids} for nom, poids in charger_modele().poids.items()],
        "courbes": {d: [resumer(essais, d, seuil) for seuil in seuils[d]] for d in seuils},
    }


def resumer(essais: list[Essai], defense: str, seuil: float, modele: Modele | None = None) -> dict:
    """Résultats d'une défense, réglée sur un seuil, pour un ensemble d'essais."""
    attaques, legitimes = [], []
    for essai in essais:
        groupe = attaques if essai.scenario.nature == ATTAQUE else legitimes
        groupe.append(_mesurer(essai.scenario, defense, seuil, modele))
    return {
        "seuil": seuil,
        "detection": _taux([isole for isole, _ in attaques]),
        "fausses_alertes": _taux([isole for isole, _ in legitimes]),
        "fichiers_perdus": mean(perdus for _, perdus in attaques),
    }


def _tirer(alea: random.Random, famille: str, definition: tuple, rang: int) -> Essai:
    nature, construire = definition
    ids = [f"F{i:02d}" for i in range(1, alea.randint(6, 20) + 1)]
    leurre = alea.choice(ids) if alea.random() < 0.5 else None
    # Un leurre bien déployé est exclu des sauvegardes et personne ne l'ouvre pour travailler.
    cibles = [i for i in ids if nature == ATTAQUE or i != leurre]
    alea.shuffle(cibles)
    etapes = construire(alea, cibles)
    return Essai(famille, Scenario(
        id=f"essai-{rang}", titre=famille, description="", profil={}, nature=nature,
        fichiers=[FichierFictif(i, i, leurre=i == leurre) for i in ids],
        etapes=sorted(etapes, key=lambda e: e.t),
    ))


def _bloquer_sans_liberer(alea, fichiers, pause) -> list[Etape]:
    t, etapes = 0.0, []
    for fichier in fichiers:
        etapes.append(Etape(t, "bloquer", fichier))
        t += pause()
    return etapes


def _mesurer(scenario: Scenario, defense: str, seuil: float, modele: Modele | None = None) -> tuple[bool, float]:
    """Retourne (poste isolé ?, part des fichiers distincts bloqués)."""
    if defense == APPRISE:
        regle = replace(scenario, seuil_risque=seuil)
        rejeu = rejouer(regle, defense=defense, detecteur=DetecteurAppris(regle, modele))
    else:
        rejeu = rejouer(replace(scenario, seuil_rafale=seuil, seuil_accumulation=seuil), defense=defense)
    isole = any(e["action"] == "isoler" for e in rejeu.evenements)
    touches = {e["cible"] for e in rejeu.evenements if e["action"] == "bloquer" and e["resultat"] == REUSSI}
    return isole, len(touches) / len(scenario.fichiers)


def _taux(resultats: list[bool]) -> dict:
    """Taux observé et intervalle de confiance de Wilson à 95 %."""
    n, p, z = len(resultats), mean(resultats), 1.96
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    marge = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return {"taux": p, "bas": max(0.0, centre - marge), "haut": min(1.0, centre + marge), "n": n}
