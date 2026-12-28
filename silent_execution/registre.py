"""Registre en mémoire des fichiers fictifs.

Aucun fichier du disque n'est ouvert, modifié ou chiffré : « bloquer » un
fichier revient à changer un mot dans un dictionnaire.
"""

from dataclasses import dataclass

DISPONIBLE = "disponible"
BLOQUE = "bloqué"
ETATS = (DISPONIBLE, BLOQUE)

REUSSI = "réussi"
SANS_EFFET = "sans effet"
INCONNU = "inconnu"


@dataclass(frozen=True)
class FichierFictif:
    id: str
    nom: str
    etat_initial: str = DISPONIBLE
    leurre: bool = False


@dataclass(frozen=True)
class Transition:
    """Ce qu'une tentative a réellement produit."""

    avant: str | None
    apres: str | None
    resultat: str


class Registre:
    def __init__(self, fichiers: list[FichierFictif]):
        self.fichiers = {f.id: f for f in fichiers}
        self._etats = {f.id: f.etat_initial for f in fichiers}

    def bloquer(self, id_fichier: str) -> Transition:
        return self._changer(id_fichier, BLOQUE)

    def restaurer(self, id_fichier: str) -> Transition:
        fichier = self.fichiers.get(id_fichier)
        return self._changer(id_fichier, fichier.etat_initial if fichier else None)

    def etat(self, id_fichier: str) -> str | None:
        return self._etats.get(id_fichier)

    def etats(self) -> dict[str, str]:
        return dict(self._etats)

    def nombre_bloques(self) -> int:
        """Compte des fichiers distincts, jamais des tentatives."""
        return sum(etat == BLOQUE for etat in self._etats.values())

    def _changer(self, id_fichier: str, nouvel_etat: str | None) -> Transition:
        avant = self._etats.get(id_fichier)
        if avant is None:
            return Transition(None, None, INCONNU)
        if avant == nouvel_etat:
            return Transition(avant, avant, SANS_EFFET)
        self._etats[id_fichier] = nouvel_etat
        return Transition(avant, nouvel_etat, REUSSI)
