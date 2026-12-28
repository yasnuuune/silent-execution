"""Journal horodaté dont les événements sont chaînés par empreinte SHA-256.

Chaque événement contient l'empreinte du précédent. Modifier, supprimer ou
déplacer une ligne casse donc la chaîne à cet endroit.

La chaîne seule ne suffit pas : n'importe qui peut recalculer toutes les
empreintes après une modification. Le sceau HMAC dépend en plus d'une clé
secrète, que le faussaire ne possède pas.
"""

import csv
import hashlib
import hmac
import io
import json
from datetime import datetime, timedelta

ORIGINE = "0" * 64
COLONNES = (
    "id", "heure", "t", "acteur", "action", "cible", "resultat",
    "avant", "apres", "technique", "message", "empreinte",
)


def empreinte(evenement: dict) -> str:
    contenu = {cle: valeur for cle, valeur in evenement.items() if cle != "empreinte"}
    texte = json.dumps(contenu, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(texte.encode("utf-8")).hexdigest()


def sceller(evenements: list[dict], cle: bytes) -> str:
    """La dernière empreinte résume toute la chaîne : il suffit de sceller celle-ci."""
    return hmac.new(cle, evenements[-1]["empreinte"].encode("utf-8"), hashlib.sha256).hexdigest()


def sceau_valide(evenements: list[dict], sceau: str, cle: bytes) -> bool:
    return hmac.compare_digest(sceller(evenements, cle).encode(), sceau.encode())


class Journal:
    def __init__(self, debut: datetime):
        self.debut = debut
        self.evenements: list[dict] = []

    def ajouter(
        self,
        t: float,
        acteur: str,
        action: str,
        cible: str,
        resultat: str,
        message: str,
        *,
        avant: str | None = None,
        apres: str | None = None,
        technique: str | None = None,
        details: dict | None = None,
    ) -> dict:
        evenement = {
            "id": f"E{len(self.evenements) + 1:04d}",
            "heure": (self.debut + timedelta(seconds=t)).isoformat(),
            "t": t,
            "acteur": acteur,
            "action": action,
            "cible": cible,
            "resultat": resultat,
            "avant": avant,
            "apres": apres,
            "technique": technique,
            "message": message,
            "details": details or {},
            "precedent": self.evenements[-1]["empreinte"] if self.evenements else ORIGINE,
        }
        evenement["empreinte"] = empreinte(evenement)
        self.evenements.append(evenement)
        return evenement


def en_json(evenements: list[dict], sceau: str | None = None) -> str:
    document = {"sceau": sceau, "evenements": evenements}
    return json.dumps(document, ensure_ascii=False, indent=2) + "\n"


def en_csv(evenements: list[dict]) -> str:
    tampon = io.StringIO()
    redacteur = csv.DictWriter(tampon, COLONNES, extrasaction="ignore", lineterminator="\n")
    redacteur.writeheader()
    for evenement in evenements:
        redacteur.writerow({cle: _cellule(valeur) for cle, valeur in evenement.items()})
    return tampon.getvalue()


def _cellule(valeur: object) -> object:
    # Un scénario peut venir d'un tiers : un tableur exécuterait « =... » comme formule.
    if isinstance(valeur, str) and valeur.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + valeur
    return valeur
