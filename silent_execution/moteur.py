"""Moteur de rejeu : applique les étapes d'un scénario et écrit le journal."""

from dataclasses import dataclass
from datetime import datetime

from .detection import AUCUNE, DEFENSES, Detecteur
from .journal import Journal
from .registre import BLOQUE, REUSSI, Registre
from .scenario import LEGITIME, TOUS, Etape, Scenario

REFUSE = "refusé"
ABSENTE = "absente"

# Techniques MITRE ATT&CK que chaque action fictive représente.
TECHNIQUES = {
    "lancement": "T1204.002",
    "identifiants": "T1555.003",
    "cookies": "T1539",
    "historique": "T1217",
    "bloquer": "T1486",
}


@dataclass(frozen=True)
class Rejeu:
    evenements: list[dict]
    compteurs: dict


def rejouer(scenario: Scenario, *, defense: str = AUCUNE, debut: datetime | None = None,
            detecteur: Detecteur | None = None) -> Rejeu:
    """Rejoue le scénario avec l'une des défenses de DEFENSES.

    « detecteur » remplace celui de la défense : l'entraînement s'en sert pour essayer un modèle.

    Même scénario, même défense, même début : même journal.
    """
    if detecteur is None and DEFENSES[defense]:
        detecteur = DEFENSES[defense](scenario)
    debut = debut or datetime.now().astimezone().replace(microsecond=0)
    return _Simulation(scenario, defense, debut, detecteur).executer()


class _Simulation:
    def __init__(self, scenario: Scenario, defense: str, debut: datetime, detecteur: Detecteur | None):
        self.scenario = scenario
        self.registre = Registre(scenario.fichiers)
        self.journal = Journal(debut)
        self.defense = defense
        self.detecteur = detecteur
        self.legitime = scenario.nature == LEGITIME
        self.programme = "sauvegarde" if self.legitime else "calculatrice"
        self.isole = False
        self.entrees_lues: dict[str, int | None] = {}
        self.tentatives = 0
        self.blocages_reels = 0
        self.pic = self.registre.nombre_bloques()

    def executer(self) -> Rejeu:
        initial = self.registre.nombre_bloques()
        total = len(self.scenario.fichiers)
        self.journal.ajouter(
            0, "système", "début", self.scenario.id, REUSSI,
            f"Simulation lancée. Disponibles : {total - initial}, bloqués : {initial}.",
            technique=self._technique("lancement"),
            details={"etats": self.registre.etats(), "defense": self.defense},
        )

        for etape in self.scenario.etapes:
            if etape.action == "lire_profil":
                for categorie in etape.categories:
                    self._lire(etape.t, categorie)
            else:
                for cible in self._cibles(etape):
                    if etape.action == "bloquer":
                        self._bloquer(etape.t, cible)
                    else:
                        self._restaurer(etape.t, cible)

        final = self.registre.nombre_bloques()
        compteurs = {
            "fichiers": total,
            "bloques_avant": initial,
            "bloques_pic": self.pic,
            "bloques_apres": final,
            "tentatives": self.tentatives,
            "blocages_reels": self.blocages_reels,
            "entrees_lues": self.entrees_lues,
        }
        self.journal.ajouter(
            self.scenario.etapes[-1].t, "système", "fin", self.scenario.id, REUSSI,
            f"Fin du rejeu. Disponibles : {total - final}, bloqués : {final}.",
            details={"etats": self.registre.etats(), "compteurs": compteurs},
        )
        return Rejeu(self.journal.evenements, compteurs)

    def _technique(self, cle: str) -> str | None:
        # Une activité légitime n'est pas une technique d'attaque.
        return None if self.legitime else TECHNIQUES[cle]

    def _cibles(self, etape: Etape) -> list[str]:
        return list(self.registre.fichiers) if etape.cible == TOUS else [etape.cible]

    def _lire(self, t: float, categorie: str) -> None:
        entrees = self.scenario.profil.get(categorie)
        if self.isole:
            resultat, nombre, message = REFUSE, 0, f"Lecture de « {categorie} » refusée : poste isolé."
        elif entrees is None:
            resultat, nombre, message = ABSENTE, 0, f"Catégorie « {categorie} » absente du profil."
        else:
            resultat, nombre = REUSSI, len(entrees)
            message = f"Catégorie « {categorie} » lue. Entrées fictives traitées : {nombre}."

        if resultat == ABSENTE:
            self.entrees_lues.setdefault(categorie, None)
        else:
            self.entrees_lues[categorie] = (self.entrees_lues.get(categorie) or 0) + nombre
        # Le journal garde le nombre d'entrées, jamais leur contenu.
        self._surveiller(self.journal.ajouter(
            t, self.programme, "lire_profil", categorie, resultat, message,
            technique=self._technique(categorie), details={"entrees": nombre},
        ))

    def _bloquer(self, t: float, cible: str) -> None:
        self.tentatives += 1
        if self.isole:
            etat = self.registre.etat(cible)
            avant, apres, resultat = etat, etat, REFUSE
            message = f"Blocage de {cible} refusé : poste isolé."
        else:
            transition = self.registre.bloquer(cible)
            avant, apres, resultat = transition.avant, transition.apres, transition.resultat
            message = {
                REUSSI: f"{cible} passe de « {avant} » à « {apres} ».",
            }.get(resultat) or (
                f"{cible} était déjà bloqué, aucun changement." if avant == BLOQUE
                else f"{cible} n'existe pas dans le registre."
            )
        self.blocages_reels += resultat == REUSSI
        self.pic = max(self.pic, self.registre.nombre_bloques())
        self._surveiller(self.journal.ajouter(
            t, self.programme, "bloquer", cible, resultat, message,
            avant=avant, apres=apres, technique=self._technique("bloquer"),
        ))

    def _restaurer(self, t: float, cible: str) -> None:
        transition = self.registre.restaurer(cible)
        if transition.avant is None:
            message = f"{cible} n'existe pas dans le registre."
        elif transition.resultat == REUSSI:
            message = f"{cible} revient à son état initial, « {transition.apres} »."
        else:
            message = f"{cible} était déjà dans son état initial."
        self._surveiller(self.journal.ajouter(
            t, self.programme if self.legitime else "défense", "restaurer", cible,
            transition.resultat, message, avant=transition.avant, apres=transition.apres,
        ))

    def _surveiller(self, evenement: dict) -> None:
        if self.detecteur is None or self.isole:
            return
        alertes = self.detecteur.observer(evenement)
        for alerte in alertes:
            self.journal.ajouter(
                evenement["t"], "défense", "alerte", alerte.regle, REUSSI, alerte.message,
                details={"preuves": alerte.preuves},
            )
        if any(alerte.isoler for alerte in alertes):
            self.isole = True
            self.journal.ajouter(
                evenement["t"], "défense", "isoler", "poste fictif", REUSSI,
                "Poste fictif isolé : les tentatives suivantes sont refusées.",
            )
