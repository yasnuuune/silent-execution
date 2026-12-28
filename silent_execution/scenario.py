"""Lecture et contrôle des scénarios JSON."""

import json
import math
from dataclasses import dataclass
from pathlib import Path

from .registre import DISPONIBLE, ETATS, FichierFictif

CATEGORIES = ("identifiants", "cookies", "historique")
ACTIONS = ("lire_profil", "bloquer", "restaurer")
ATTAQUE = "attaque"
LEGITIME = "legitime"
TOUS = "*"
FICHIERS_MAX = 500
ETAPES_MAX = 2000
EVENEMENTS_MAX = 20_000


class ErreurScenario(ValueError):
    """Scénario illisible ou incohérent."""


@dataclass(frozen=True)
class Etape:
    t: float
    action: str
    cible: str | None = None
    categories: tuple[str, ...] = ()


@dataclass(frozen=True)
class Scenario:
    id: str
    titre: str
    description: str
    profil: dict[str, list]
    fichiers: list[FichierFictif]
    etapes: list[Etape]
    seuil_rafale: int = 3
    fenetre_s: float = 10
    seuil_accumulation: int = 3
    tenue_s: float = 20
    nature: str = ATTAQUE
    seuil_risque: float | None = None  # None : seuil enregistré avec le modèle


def charger(chemin: str | Path) -> Scenario:
    try:
        donnees = json.loads(Path(chemin).read_text(encoding="utf-8-sig"))
    except OSError as erreur:
        raise ErreurScenario(f"Fichier illisible : {erreur.strerror or erreur}.") from None
    except UnicodeDecodeError:
        raise ErreurScenario("Le fichier doit être encodé en UTF-8.") from None
    except json.JSONDecodeError as erreur:
        raise ErreurScenario(f"JSON invalide, ligne {erreur.lineno} : {erreur.msg}.") from None
    return depuis_dict(donnees)


def depuis_dict(donnees: object) -> Scenario:
    """Contrôle le contenu et construit le scénario."""
    _exiger(isinstance(donnees, dict), "Le scénario doit être un objet JSON.")
    try:
        json.dumps(donnees, ensure_ascii=False).encode("utf-8")
    except UnicodeEncodeError:
        raise ErreurScenario("Le scénario contient des caractères Unicode invalides.") from None

    profil = donnees.get("profil", {})
    _exiger(isinstance(profil, dict), "« profil » doit être un objet.")
    for categorie, entrees in profil.items():
        _exiger(categorie in CATEGORIES, f"Catégorie de profil inconnue : « {categorie} ».")
        _exiger(isinstance(entrees, list), f"« profil.{categorie} » doit être une liste.")

    fichiers = [_lire_fichier(f, i) for i, f in enumerate(_liste(donnees, "fichiers"), 1)]
    _exiger(0 < len(fichiers) <= FICHIERS_MAX, f"Il faut entre 1 et {FICHIERS_MAX} fichiers fictifs.")
    ids = [f.id for f in fichiers]
    _exiger(len(ids) == len(set(ids)), "Deux fichiers fictifs portent le même identifiant.")

    etapes = [_lire_etape(e, i) for i, e in enumerate(_liste(donnees, "etapes"), 1)]
    _exiger(0 < len(etapes) <= ETAPES_MAX, f"Il faut entre 1 et {ETAPES_MAX} étapes.")
    volume = sum(len(fichiers) if e.cible == TOUS else 1 for e in etapes)
    _exiger(volume <= EVENEMENTS_MAX, "Le scénario produirait trop d'événements.")

    detection = donnees.get("detection", {})
    _exiger(isinstance(detection, dict), "« detection » doit être un objet.")
    reglages = {
        "seuil_rafale": detection.get("seuil_rafale", 3),
        "fenetre_s": detection.get("fenetre_s", 10),
        "seuil_accumulation": detection.get("seuil_accumulation", 3),
        "tenue_s": detection.get("tenue_s", 20),
    }
    for nom, valeur in reglages.items():
        if nom.startswith("seuil"):
            _exiger(type(valeur) is int and valeur >= 1, f"« {nom} » doit être un entier positif.")
        else:
            _exiger(_est_nombre(valeur) and valeur > 0, f"« {nom} » doit être un nombre positif.")

    nature = donnees.get("nature", ATTAQUE)
    _exiger(nature in (ATTAQUE, LEGITIME), f"« nature » vaut « {ATTAQUE} » ou « {LEGITIME} ».")

    identifiant = _texte(donnees, "id", "Le scénario")
    return Scenario(
        id=identifiant,
        titre=str(donnees.get("titre") or identifiant),
        description=str(donnees.get("description") or ""),
        profil=profil,
        fichiers=fichiers,
        # Le tri est stable : deux étapes au même instant gardent leur ordre d'écriture.
        etapes=sorted(etapes, key=lambda e: e.t),
        nature=nature,
        **reglages,
    )


def _lire_fichier(brut: object, rang: int) -> FichierFictif:
    ou = f"Le fichier n° {rang}"
    _exiger(isinstance(brut, dict), f"{ou} doit être un objet.")
    identifiant = _texte(brut, "id", ou)
    _exiger(identifiant != TOUS, f"{ou} ne peut pas s'appeler « {TOUS} ».")
    etat = brut.get("etat", DISPONIBLE)
    _exiger(etat in ETATS, f"{ou} : l'état doit être « disponible » ou « bloqué ».")
    leurre = brut.get("leurre", False)
    _exiger(isinstance(leurre, bool), f"{ou} : « leurre » vaut true ou false.")
    return FichierFictif(identifiant, str(brut.get("nom") or identifiant), etat, leurre)


def _lire_etape(brut: object, rang: int) -> Etape:
    ou = f"L'étape n° {rang}"
    _exiger(isinstance(brut, dict), f"{ou} doit être un objet.")
    t = brut.get("t")
    _exiger(_est_nombre(t) and 0 <= t <= 86_400, f"{ou} : « t » doit être compris entre 0 et 86400 s.")
    # JavaScript réécrit 4.0 en 4 : sans cette forme unique, l'empreinte d'un export changerait.
    t = int(t) if t == int(t) else t
    action = brut.get("action")
    _exiger(action in ACTIONS, f"{ou} : action inconnue. Actions possibles : {', '.join(ACTIONS)}.")
    if action != "lire_profil":
        return Etape(t, action, cible=_texte(brut, "cible", ou))
    categories = brut.get("categories", list(CATEGORIES))
    _exiger(
        isinstance(categories, list) and categories and all(c in CATEGORIES for c in categories),
        f"{ou} : catégories possibles : {', '.join(CATEGORIES)}.",
    )
    return Etape(t, action, categories=tuple(categories))


def _liste(donnees: dict, cle: str) -> list:
    valeur = donnees.get(cle)
    _exiger(isinstance(valeur, list), f"« {cle} » doit être une liste.")
    return valeur


def _texte(donnees: dict, cle: str, ou: str) -> str:
    valeur = donnees.get(cle)
    _exiger(isinstance(valeur, str) and valeur.strip(), f"{ou} : « {cle} » est obligatoire.")
    return valeur.strip()


def _est_nombre(valeur: object) -> bool:
    return type(valeur) in (int, float) and math.isfinite(valeur)


def _exiger(condition: object, message: str) -> None:
    if not condition:
        raise ErreurScenario(message)
