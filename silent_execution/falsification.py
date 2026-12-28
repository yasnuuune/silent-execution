"""Deux faussaires, pour montrer ce que chaque protection du journal arrête."""

from copy import deepcopy

from .journal import ORIGINE, empreinte


class FalsificationImpossible(ValueError):
    """Le journal ne contient rien à cacher."""


def debutant(evenements: list[dict]) -> tuple[list[dict], str]:
    """Réécrit une ligne sans toucher aux empreintes."""
    copie = deepcopy(evenements)
    vise = _premier_blocage(copie)
    vise.update(resultat="sans effet", apres=vise["avant"])
    return copie, f"{vise['id']} a été réécrit pour cacher le blocage de {vise['cible']}."


def expert(evenements: list[dict]) -> tuple[list[dict], str]:
    """Efface toute trace d'un fichier, corrige les compteurs et recalcule la chaîne.

    Le résultat est parfaitement cohérent : sans clé secrète, rien ne le trahit.
    """
    cible = _premier_blocage(evenements)["cible"]
    copie = [
        e for e in deepcopy(evenements)
        if not (e["action"] in ("bloquer", "restaurer") and e["cible"] == cible)
    ]
    blocages = [e for e in copie if e["action"] == "bloquer"]
    copie[-1]["details"]["compteurs"].update(
        tentatives=len(blocages),
        blocages_reels=sum(e["avant"] != e["apres"] for e in blocages),
        bloques_pic=_pic(copie),
    )
    precedent = ORIGINE
    for rang, evenement in enumerate(copie, 1):
        evenement["id"] = f"E{rang:04d}"
        evenement["precedent"] = precedent
        precedent = evenement["empreinte"] = empreinte(evenement)
    return copie, f"Toutes les traces de {cible} ont été effacées, puis chaque empreinte a été recalculée."


def _premier_blocage(evenements: list[dict]) -> dict:
    for evenement in evenements:
        if evenement["action"] == "bloquer" and evenement["resultat"] == "réussi":
            return evenement
    raise FalsificationImpossible("Ce journal ne contient aucun blocage réussi à cacher.")


def _pic(evenements: list[dict]) -> int:
    bloques = {f for f, etat in evenements[0]["details"]["etats"].items() if etat == "bloqué"}
    pic = len(bloques)
    for e in evenements:
        if e["action"] in ("bloquer", "restaurer") and e["apres"] is not None:
            (bloques.add if e["apres"] == "bloqué" else bloques.discard)(e["cible"])
            pic = max(pic, len(bloques))
    return pic
