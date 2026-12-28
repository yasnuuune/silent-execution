"""Contrôleur indépendant.

Il ne connaît ni le moteur ni le registre. Il reconstruit l'incident à partir
du seul journal, puis compare ce qu'il trouve à ce que le journal annonce.
"""

from .journal import ORIGINE, empreinte, sceau_valide

_CHAMPS = ("id", "t", "action", "cible", "resultat", "empreinte", "precedent")


class ErreurJournal(ValueError):
    """Le document fourni n'est pas un journal Silent Execution."""


def auditer(
    evenements: object,
    affirmation: int | None = None,
    *,
    sceau: str | None = None,
    cle: bytes | None = None,
) -> dict:
    """Vérifie un journal et, si elle est donnée, l'affirmation
    « N fichiers ont été rendus indisponibles ».

    Le sceau n'est contrôlé que si une clé est fournie.
    """
    _controler_format(evenements)
    anomalies = _verifier_chaine(evenements)

    initial = dict(evenements[0]["details"].get("etats") or {})
    etats = dict(initial)
    tentatives: list[str] = []
    changements: dict[str, list[str]] = {}
    restaurations: list[str] = []
    bloques = {cible for cible, etat in etats.items() if etat == "bloqué"}
    pic = len(bloques)

    for evenement in evenements:
        if evenement["action"] not in ("bloquer", "restaurer"):
            continue
        cible, avant, apres = evenement["cible"], evenement.get("avant"), evenement.get("apres")
        if avant != etats.get(cible):
            anomalies.append(
                f"{evenement['id']} annonce {cible} « {avant} » alors qu'il était « {etats.get(cible)} »."
            )
        if (avant != apres) != (evenement["resultat"] == "réussi"):
            anomalies.append(f"{evenement['id']} : le résultat ne correspond pas aux états avant et après.")

        if evenement["action"] == "bloquer":
            tentatives.append(evenement["id"])
            if avant != apres:
                changements.setdefault(cible, []).append(evenement["id"])
        elif avant != apres:
            restaurations.append(evenement["id"])

        if cible in etats:
            etats[cible] = apres
            (bloques.add if apres == "bloqué" else bloques.discard)(cible)
        pic = max(pic, len(bloques))

    fin = evenements[-1]
    if fin["action"] != "fin":
        anomalies.append("Le journal est incomplet : l'événement de fin manque.")
    else:
        if fin["details"].get("etats") != etats:
            anomalies.append("L'état final annoncé diffère de l'état reconstruit.")
        annonces = fin["details"].get("compteurs")
        annonces = annonces if isinstance(annonces, dict) else {}
        reconstruits = {
            "tentatives": len(tentatives),
            "blocages_reels": sum(map(len, changements.values())),
            "bloques_pic": pic,
            "bloques_apres": len(bloques),
        }
        for nom, valeur in reconstruits.items():
            if annonces.get(nom) != valeur:
                anomalies.append(f"Compteur « {nom} » : {annonces.get(nom)} annoncé, {valeur} reconstruit.")

    etat_sceau = "non vérifié"
    if cle is not None and not isinstance(sceau, str):
        etat_sceau = "absent"
        anomalies.append("Le sceau est absent : l'origine du journal n'est pas prouvée.")
    elif cle is not None:
        etat_sceau = "valide" if sceau_valide(evenements, sceau, cle) else "invalide"
        if etat_sceau == "invalide":
            anomalies.append("Le sceau ne correspond pas : journal modifié, ou scellé avec une autre clé.")

    rapport = {
        "integre": not anomalies,
        "sceau": etat_sceau,
        "anomalies": anomalies,
        "tentatives": len(tentatives),
        "fichiers_touches": len(changements),
        "pic": pic,
        "bloques_apres": len(bloques),
        "etat_initial_retrouve": etats == initial,
        "preuves_blocage": changements,
        "preuves_restauration": restaurations,
        "tentatives_ids": tentatives,
    }
    if affirmation is not None:
        rapport["affirmation"] = _juger(affirmation, rapport)
    return rapport


def ouvrir_document(document: object) -> tuple[object, str | None]:
    """Sépare les événements du sceau d'un journal exporté."""
    if not isinstance(document, dict):
        raise ErreurJournal("Ce fichier n'est pas un journal exporté par Silent Execution.")
    return document.get("evenements"), document.get("sceau")


def _juger(affirmation: int, rapport: dict) -> dict:
    reel = rapport["fichiers_touches"]
    preuves = [ids[0] for ids in rapport["preuves_blocage"].values()]
    if rapport["anomalies"]:
        return {
            "verdict": "indéterminée",
            "explication": "Le journal présente des anomalies, il ne peut pas servir de preuve.",
            "preuves": [],
        }
    constat = (
        f"Tentatives au journal : {rapport['tentatives']}. "
        f"Fichiers distincts ayant réellement changé d'état : {reel}."
    )
    if affirmation == reel:
        return {
            "verdict": "confirmée",
            "explication": constat,
            "preuves": preuves,
        }
    if affirmation == rapport["tentatives"]:
        constat += " L'affirmation compte les tentatives au lieu des fichiers."
    return {"verdict": "réfutée", "explication": constat, "preuves": preuves}


def _controler_format(evenements: object) -> None:
    valide = isinstance(evenements, list) and evenements and all(
        isinstance(e, dict)
        and all(champ in e for champ in _CHAMPS)
        and isinstance(e.get("details"), dict)
        and isinstance(e["cible"], str)
        and isinstance(e["empreinte"], str)
        for e in evenements
    )
    if not valide or not isinstance(evenements[0]["details"].get("etats"), dict):
        raise ErreurJournal("Ce fichier n'est pas un journal exporté par Silent Execution.")


def _verifier_chaine(evenements: list[dict]) -> list[str]:
    anomalies = []
    precedent = ORIGINE
    for evenement in evenements:
        if evenement["precedent"] != precedent:
            anomalies.append(f"{evenement['id']} : un événement précédent a été retiré, ajouté ou déplacé.")
        if empreinte(evenement) != evenement["empreinte"]:
            anomalies.append(f"{evenement['id']} : le contenu a été modifié après l'enregistrement.")
        precedent = evenement["empreinte"]
    return anomalies
