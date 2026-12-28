"""Règles de détection appliquées aux événements du journal, dans l'ordre d'arrivée."""

from collections import deque
from dataclasses import dataclass

from .comportement import Comportement, Modele, charger_modele
from .registre import REUSSI
from .scenario import Scenario


@dataclass(frozen=True)
class Alerte:
    regle: str
    message: str
    isoler: bool
    preuves: list[str]


class Detecteur:
    """Détecteur simple : trois règles, qui se déclenchent chacune une seule fois.

    LEURRE   une tentative vise un fichier piège, que personne n'a de raison d'ouvrir.
    RAFALE   trop de fichiers distincts changent d'état dans une fenêtre courte.
    PROFIL   identifiants et cookies sont lus coup sur coup.

    PROFIL alerte sans isoler : un navigateur légitime lit aussi ces données,
    couper le poste sur ce seul signe créerait des fausses alertes.
    """

    def __init__(self, scenario: Scenario):
        self.seuil_rafale = scenario.seuil_rafale
        self.fenetre_s = scenario.fenetre_s
        self.leurres = {f.id for f in scenario.fichiers if f.leurre}
        self._blocages: deque[dict] = deque()
        self._lectures: dict[str, dict] = {}
        self._declenchees: set[str] = set()

    def observer(self, evenement: dict) -> list[Alerte]:
        alertes = [a for a in self._examiner(evenement) if a and a.regle not in self._declenchees]
        self._declenchees.update(a.regle for a in alertes)
        return alertes

    def _examiner(self, evenement: dict) -> list[Alerte | None]:
        if evenement["action"] == "bloquer":
            return [self._leurre(evenement), self._rafale(evenement)]
        if evenement["action"] == "lire_profil":
            return [self._profil(evenement)]
        return []

    def _compte_dans_rafale(self, blocage: dict) -> bool:
        return True

    def _leurre(self, evenement: dict) -> Alerte | None:
        if evenement["cible"] not in self.leurres:
            return None
        return Alerte(
            "LEURRE",
            f"Le fichier piège {evenement['cible']} a été visé.",
            True,
            [evenement["id"]],
        )

    def _rafale(self, evenement: dict) -> Alerte | None:
        # Une tentative sans effet n'est pas un fichier perdu : elle ne compte pas.
        if evenement["resultat"] != REUSSI:
            return None
        self._blocages.append(evenement)
        while evenement["t"] - self._blocages[0]["t"] > self.fenetre_s:
            self._blocages.popleft()
        retenus = [e for e in self._blocages if self._compte_dans_rafale(e)]
        distincts = {e["cible"] for e in retenus}
        if len(distincts) < self.seuil_rafale:
            return None
        return Alerte(
            "RAFALE",
            f"{len(distincts)} fichiers distincts bloqués en {self.fenetre_s:g} s ou moins.",
            True,
            [e["id"] for e in retenus],
        )

    def _profil(self, evenement: dict) -> Alerte | None:
        if evenement["resultat"] != REUSSI:
            return None
        self._lectures[evenement["cible"]] = evenement
        sensibles = [self._lectures.get("identifiants"), self._lectures.get("cookies")]
        if None in sensibles or abs(sensibles[0]["t"] - sensibles[1]["t"]) > self.fenetre_s:
            return None
        return Alerte(
            "PROFIL",
            "Identifiants et cookies lus coup sur coup.",
            False,
            sorted(e["id"] for e in sensibles),
        )


class DetecteurAvance(Detecteur):
    """Suit aussi ce que deviennent les fichiers après leur blocage.

    Une sauvegarde bloque chaque fichier un instant puis le libère. Un rançongiciel
    ne libère rien. Deux changements en découlent :

    RAFALE        ignore les fichiers déjà libérés, ce qui évite de couper une sauvegarde.
    ACCUMULATION  repère des fichiers bloqués depuis longtemps et jamais libérés, ce qui
                  révèle une attaque trop lente pour la règle RAFALE.
    """

    def __init__(self, scenario: Scenario):
        super().__init__(scenario)
        self.seuil_accumulation = scenario.seuil_accumulation
        self.tenue_s = scenario.tenue_s
        self._tenus: dict[str, dict] = {}

    def _examiner(self, evenement: dict) -> list[Alerte | None]:
        if evenement["resultat"] == REUSSI:
            if evenement["action"] == "bloquer":
                self._tenus[evenement["cible"]] = evenement
            elif evenement["action"] == "restaurer":
                self._tenus.pop(evenement["cible"], None)
        candidates = super()._examiner(evenement)
        if evenement["action"] == "bloquer":
            candidates.append(self._accumulation(evenement))
        return candidates

    def _compte_dans_rafale(self, blocage: dict) -> bool:
        return self._tenus.get(blocage["cible"]) is blocage

    def _accumulation(self, evenement: dict) -> Alerte | None:
        anciens = [e for e in self._tenus.values() if evenement["t"] - e["t"] >= self.tenue_s]
        if len(anciens) < self.seuil_accumulation:
            return None
        return Alerte(
            "ACCUMULATION",
            f"{len(anciens)} fichiers bloqués depuis {self.tenue_s:g} s ou plus, jamais libérés.",
            True,
            [e["id"] for e in anciens],
        )


class DetecteurAppris(Detecteur):
    """Garde les règles LEURRE et PROFIL, mais remplace RAFALE par un modèle appris."""

    def __init__(self, scenario: Scenario, modele: Modele | None = None):
        super().__init__(scenario)
        self.modele = modele or charger_modele()
        self.seuil = self.modele.seuil if scenario.seuil_risque is None else scenario.seuil_risque
        self._suivi = Comportement(len(scenario.fichiers))

    def _examiner(self, evenement: dict) -> list[Alerte | None]:
        self._suivi.noter(evenement)
        if evenement["action"] == "bloquer":
            return [self._leurre(evenement), self._risque(evenement)]
        return super()._examiner(evenement)

    def _risque(self, evenement: dict) -> Alerte | None:
        variables = self._suivi.mesurer(evenement["t"])
        probabilite = self.modele.probabilite(variables)
        if probabilite < self.seuil:
            return None
        raisons = ", ".join(self.modele.raisons(variables)) or "ensemble du comportement"
        return Alerte("RISQUE", f"Risque d'attaque estimé à {probabilite:.0%}. Surtout : {raisons}.", True, [evenement["id"]])


AUCUNE, SIMPLE, AVANCEE, APPRISE = "aucune", "simple", "avancee", "apprise"
DEFENSES: dict[str, type[Detecteur] | None] = {
    AUCUNE: None,
    SIMPLE: Detecteur,
    AVANCEE: DetecteurAvance,
    APPRISE: DetecteurAppris,
}
