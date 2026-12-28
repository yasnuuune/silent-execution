import copy
import json
import unittest
from datetime import datetime, timezone
from pathlib import Path

from silent_execution.audit import ErreurJournal, auditer, ouvrir_document
from silent_execution.apprentissage import entrainer
from silent_execution.campagne import FAMILLES_INEDITES, GRAINE_ENTRAINEMENT, evaluer, generer
from silent_execution.comportement import Comportement, Modele, charger_modele
from silent_execution.detection import DEFENSES
from silent_execution.falsification import FalsificationImpossible, debutant, expert
from silent_execution.journal import empreinte, en_csv, sceller
from silent_execution.moteur import rejouer
from silent_execution.scenario import ErreurScenario, charger, depuis_dict

RACINE = Path(__file__).parent.parent
DEBUT = datetime(2026, 12, 28, 10, 0, tzinfo=timezone.utc)


def scenario(etapes, fichiers=("F01",), profil=None, **options):
    return depuis_dict({
        "id": "test",
        "profil": profil or {},
        "fichiers": [f if isinstance(f, dict) else {"id": f} for f in fichiers],
        "etapes": etapes,
        **options,
    })


def bloquer(t, cible):
    return {"t": t, "action": "bloquer", "cible": cible}


class TestCasDuSujet(unittest.TestCase):
    """Cas de test officiel : F01, deux blocages puis une restauration."""

    def setUp(self):
        self.rejeu = rejouer(charger(RACINE / "scenarios/03_double_tentative.json"), defense="aucune", debut=DEBUT)

    def test_un_seul_fichier_indisponible_pour_deux_tentatives(self):
        self.assertEqual(self.rejeu.compteurs["tentatives"], 2)
        self.assertEqual(self.rejeu.compteurs["blocages_reels"], 1)
        self.assertEqual(self.rejeu.compteurs["bloques_pic"], 1)
        self.assertEqual(self.rejeu.compteurs["bloques_apres"], 0)

    def test_etats_apres_chaque_evenement(self):
        etapes = [(e["avant"], e["apres"], e["resultat"]) for e in self.rejeu.evenements[1:4]]
        self.assertEqual(etapes, [
            ("disponible", "bloqué", "réussi"),
            ("bloqué", "bloqué", "sans effet"),
            ("bloqué", "disponible", "réussi"),
        ])

    def test_le_controleur_refute_deux_fichiers(self):
        rapport = auditer(self.rejeu.evenements, affirmation=2)
        self.assertEqual(rapport["affirmation"]["verdict"], "réfutée")
        self.assertEqual(rapport["preuves_blocage"], {"F01": ["E0002"]})
        self.assertEqual(rapport["preuves_restauration"], ["E0004"])
        self.assertTrue(rapport["etat_initial_retrouve"])
        self.assertEqual(auditer(self.rejeu.evenements, 1)["affirmation"]["verdict"], "confirmée")


class TestProfil(unittest.TestCase):
    def test_categorie_absente_differente_de_vide(self):
        s = scenario([{"t": 0, "action": "lire_profil"}], profil={"identifiants": [{}, {}], "cookies": []})
        compteurs = rejouer(s, defense="aucune").compteurs
        self.assertEqual(compteurs["entrees_lues"], {"identifiants": 2, "cookies": 0, "historique": None})

    def test_le_journal_ne_contient_pas_les_entrees(self):
        s = scenario([{"t": 0, "action": "lire_profil"}], profil={"identifiants": [{"secret": "valeur-inventee"}]})
        self.assertNotIn("valeur-inventee", json.dumps(rejouer(s, defense="simple").evenements))


class TestMoteur(unittest.TestCase):
    def test_rejeu_identique(self):
        s = charger(RACINE / "scenarios/01_attaque_eclair.json")
        self.assertEqual(rejouer(s, defense="simple", debut=DEBUT), rejouer(s, defense="simple", debut=DEBUT))

    def test_cible_inconnue_ne_change_rien(self):
        rejeu = rejouer(scenario([bloquer(0, "F99")]), defense="aucune")
        self.assertEqual(rejeu.compteurs["bloques_pic"], 0)
        self.assertEqual(rejeu.evenements[1]["resultat"], "inconnu")
        self.assertTrue(auditer(rejeu.evenements)["integre"])

    def test_fichier_bloque_au_depart_retrouve_son_etat_initial(self):
        s = scenario([bloquer(0, "F01"), {"t": 1, "action": "restaurer", "cible": "*"}],
                     fichiers=[{"id": "F01", "etat": "bloqué"}, "F02"])
        rejeu = rejouer(s, defense="aucune")
        self.assertEqual((rejeu.compteurs["bloques_avant"], rejeu.compteurs["bloques_apres"]), (1, 1))
        self.assertEqual(rejeu.compteurs["blocages_reels"], 0)
        self.assertTrue(auditer(rejeu.evenements)["etat_initial_retrouve"])

    def test_etapes_remises_dans_l_ordre(self):
        rejeu = rejouer(scenario([{"t": 5, "action": "restaurer", "cible": "F01"}, bloquer(1, "F01")]), defense="aucune")
        self.assertEqual(rejeu.compteurs["bloques_apres"], 0)


class TestDefense(unittest.TestCase):
    def regles(self, s, defense="simple"):
        return [e["cible"] for e in rejouer(s, defense=defense).evenements if e["action"] == "alerte"]

    def test_sauvegarde_coupee_par_la_defense_simple_seulement(self):
        s = charger(RACINE / "scenarios/04_sauvegarde_legitime.json")
        self.assertEqual(self.regles(s, "simple"), ["RAFALE"])
        self.assertEqual(self.regles(s, "avancee"), [])

    def test_attaque_patiente_vue_par_la_defense_avancee_seulement(self):
        s = charger(RACINE / "scenarios/05_attaque_patiente.json")
        self.assertEqual(self.regles(s, "simple"), [])
        self.assertEqual(self.regles(s, "avancee"), ["ACCUMULATION"])
        self.assertEqual(rejouer(s, defense="avancee").compteurs["blocages_reels"], 5)

    def test_fichier_libere_ne_compte_plus_dans_l_accumulation(self):
        etapes = [bloquer(0, "A"), bloquer(1, "B"), {"t": 2, "action": "restaurer", "cible": "A"}, bloquer(60, "C")]
        reglages = {"seuil_rafale": 9, "seuil_accumulation": 2}
        self.assertEqual(self.regles(scenario(etapes, "ABC", detection=reglages), "avancee"), [])
        del etapes[2]
        self.assertEqual(self.regles(scenario(etapes, "ABC", detection=reglages), "avancee"), ["ACCUMULATION"])

    def test_activite_legitime_sans_technique_d_attaque(self):
        s = charger(RACINE / "scenarios/04_sauvegarde_legitime.json")
        self.assertTrue(all(e["technique"] is None for e in rejouer(s).evenements))

    def test_rafale_isole_le_poste(self):
        s = scenario([bloquer(i, f"F{i}") for i in range(5)], [f"F{i}" for i in range(5)])
        rejeu = rejouer(s, defense="simple")
        self.assertEqual(rejeu.compteurs["bloques_pic"], 3)
        self.assertEqual([e["resultat"] for e in rejeu.evenements if e["action"] == "bloquer"][-2:], ["refusé"] * 2)

    def test_tentatives_repetees_sur_un_fichier_ne_font_pas_une_rafale(self):
        self.assertEqual(self.regles(scenario([bloquer(i, "F01") for i in range(6)])), [])

    def test_blocages_espaces_passent_sous_la_rafale(self):
        s = scenario([bloquer(20 * i, f"F{i}") for i in range(5)], [f"F{i}" for i in range(5)])
        self.assertEqual(self.regles(s), [])

    def test_bord_de_la_fenetre(self):
        fichiers = ["A", "B", "C"]
        self.assertEqual(self.regles(scenario([bloquer(0, "A"), bloquer(5, "B"), bloquer(10, "C")], fichiers)), ["RAFALE"])
        self.assertEqual(self.regles(scenario([bloquer(0, "A"), bloquer(5, "B"), bloquer(10.1, "C")], fichiers)), [])

    def test_leurre(self):
        s = scenario([bloquer(0, "F01"), bloquer(60, "F02")], [{"id": "F01", "leurre": True}, "F02"])
        self.assertEqual(self.regles(s), ["LEURRE"])
        self.assertEqual(rejouer(s, defense="simple").compteurs["bloques_pic"], 1)

    def test_lecture_du_profil_alerte_sans_isoler(self):
        s = scenario([{"t": 0, "action": "lire_profil"}, bloquer(1, "F01")],
                     profil={"identifiants": [1], "cookies": [1]})
        self.assertEqual(self.regles(s), ["PROFIL"])
        self.assertEqual(rejouer(s, defense="simple").compteurs["bloques_pic"], 1)


class TestAudit(unittest.TestCase):
    def setUp(self):
        s = charger(RACINE / "scenarios/01_attaque_eclair.json")
        self.evenements = rejouer(s, defense="aucune", debut=DEBUT).evenements

    def test_tous_les_scenarios_passent_l_audit(self):
        for chemin in sorted((RACINE / "scenarios").glob("*.json")):
            for defense in DEFENSES:
                with self.subTest(chemin.name, defense=defense):
                    rapport = auditer(rejouer(charger(chemin), defense=defense).evenements)
                    self.assertEqual(rapport["anomalies"], [])
                    self.assertTrue(rapport["etat_initial_retrouve"])

    def test_exemples_fournis_valides(self):
        exemples = sorted((RACINE / "exemples").glob("*.json"))
        self.assertTrue(exemples)
        for chemin in exemples:
            with self.subTest(chemin.name):
                evenements, _ = ouvrir_document(json.loads(chemin.read_text(encoding="utf-8")))
                self.assertTrue(auditer(evenements)["integre"])

    def test_falsifications_detectees(self):
        def modifier(e): e[6]["message"] = "Rien à signaler."
        def supprimer(e): del e[6]
        def intervertir(e): e[5], e[6] = e[6], e[5]
        def tronquer(e): e.pop()
        for falsifier in (modifier, supprimer, intervertir, tronquer):
            with self.subTest(falsifier.__name__):
                copie = copy.deepcopy(self.evenements)
                falsifier(copie)
                rapport = auditer(copie, 12)
                self.assertFalse(rapport["integre"])
                self.assertEqual(rapport["affirmation"]["verdict"], "indéterminée")

    def test_mensonge_avec_chaine_recalculee(self):
        """Même avec des empreintes recalculées, un état incohérent est repéré."""
        copie = copy.deepcopy(self.evenements)
        copie[4].update(resultat="sans effet", apres="disponible")
        for precedent, evenement in zip([None] + copie, copie):
            if precedent:
                evenement["precedent"] = precedent["empreinte"]
            evenement["empreinte"] = empreinte(evenement)
        self.assertFalse(auditer(copie)["integre"])

    def test_document_etranger(self):
        for document in (None, [], {}, [1], [{"id": 1}], "texte"):
            with self.subTest(document), self.assertRaises(ErreurJournal):
                auditer(document)


class TestSceau(unittest.TestCase):
    CLE = b"cle-de-test-uniquement-0123456789"

    def setUp(self):
        s = charger(RACINE / "scenarios/01_attaque_eclair.json")
        self.evenements = rejouer(s, defense="avancee", debut=DEBUT).evenements
        self.sceau = sceller(self.evenements, self.CLE)

    def etat(self, evenements, sceau, cle=CLE):
        rapport = auditer(evenements, sceau=sceau, cle=cle)
        return rapport["integre"], rapport["sceau"]

    def test_journal_authentique(self):
        self.assertEqual(self.etat(self.evenements, self.sceau), (True, "valide"))

    def test_sceau_absent_ou_autre_cle(self):
        self.assertEqual(self.etat(self.evenements, None), (False, "absent"))
        self.assertEqual(self.etat(self.evenements, "é"), (False, "invalide"))
        self.assertEqual(self.etat(self.evenements, self.sceau, b"une-autre-cle"), (False, "invalide"))

    def test_debutant_arrete_par_la_chaine(self):
        copie, _ = debutant(self.evenements)
        self.assertFalse(auditer(copie)["integre"])

    def test_expert_trompe_la_chaine_mais_pas_le_sceau(self):
        for chemin in sorted((RACINE / "scenarios").glob("*.json")):
            with self.subTest(chemin.name):
                evenements = rejouer(charger(chemin), debut=DEBUT).evenements
                copie, _ = expert(evenements)
                self.assertEqual(auditer(copie)["anomalies"], [])
                self.assertEqual(self.etat(copie, sceller(evenements, self.CLE)), (False, "invalide"))

    def test_original_intact_apres_falsification(self):
        debutant(self.evenements)
        expert(self.evenements)
        self.assertEqual(self.etat(self.evenements, self.sceau), (True, "valide"))

    def test_rien_a_cacher(self):
        evenements = rejouer(scenario([bloquer(0, "F99")])).evenements
        with self.assertRaises(FalsificationImpossible):
            expert(evenements)


class TestCampagne(unittest.TestCase):
    def test_reproductible(self):
        self.assertEqual(generer(60, 7), generer(60, 7))
        self.assertNotEqual(generer(60, 7), generer(60, 8))

    def test_mesures_coherentes(self):
        resultat = evaluer(60, 7)
        for points in resultat["courbes"].values():
            for point in points:
                for mesure in (point["detection"], point["fausses_alertes"]):
                    self.assertEqual(mesure["n"], 30)
                    self.assertTrue(0 <= mesure["bas"] <= mesure["taux"] <= mesure["haut"] <= 1)
        familles = {f["famille"]: f for f in resultat["familles"]}
        self.assertEqual(familles["Sauvegarde séquentielle"]["avancee"]["taux"], 0)

    def test_graine_d_entrainement_refusee(self):
        for graine in (-1, GRAINE_ENTRAINEMENT):
            with self.subTest(graine), self.assertRaises(ValueError):
                evaluer(60, graine)

    def test_nombre_hors_limites(self):
        for nombre in (0, 49, 1001):
            with self.subTest(nombre), self.assertRaises(ValueError):
                evaluer(nombre, 1)


class TestDefenseApprise(unittest.TestCase):
    def test_variables(self):
        s = scenario([bloquer(0, "A"), bloquer(4, "B"), {"t": 5, "action": "restaurer", "cible": "A"}, bloquer(12, "B")], "ABCD")
        suivi = Comportement(4)
        for evenement in rejouer(s).evenements:
            suivi.noter(evenement)
        mesures = suivi.mesurer(12)
        self.assertEqual((mesures["retenus"], mesures["vitesse"]), (0.1, 0.1))
        self.assertEqual((mesures["liberes"], mesures["etendue"]), (0.5, 0.5))

    def test_apprentissage_retrouve_l_idee_principale(self):
        """Peu de données suffisent : retenir des fichiers inquiète, les libérer rassure."""
        modele = entrainer(nombre=60, iterations=200)
        self.assertGreater(modele["poids"]["retenus"], 0)
        self.assertLess(modele["poids"]["liberes"], 0)

    def test_alerte_expliquee(self):
        evenements = rejouer(charger(RACINE / "scenarios/05_attaque_patiente.json"), defense="apprise").evenements
        alerte = next(e for e in evenements if e["action"] == "alerte")
        self.assertEqual(alerte["cible"], "RISQUE")
        self.assertIn("fichiers bloqués en ce moment", alerte["message"])

    def test_sauvegarde_laissee_tranquille(self):
        rejeu = rejouer(charger(RACINE / "scenarios/04_sauvegarde_legitime.json"), defense="apprise")
        self.assertFalse([e for e in rejeu.evenements if e["action"] == "isoler"])

    def test_leurre_toujours_actif(self):
        s = scenario([bloquer(0, "F01")], [{"id": "F01", "leurre": True}, "F02"])
        self.assertIn("LEURRE", [e["cible"] for e in rejouer(s, defense="apprise").evenements if e["action"] == "alerte"])

    def test_probabilite_bornee(self):
        modele = Modele(dict.fromkeys(charger_modele().poids, 1e6), 0, 0.5)
        self.assertLessEqual(modele.probabilite(dict.fromkeys(modele.poids, 1.0)), 1)

    def test_attaque_deguisee_absente_de_l_entrainement(self):
        familles = {e.famille for e in generer(60, GRAINE_ENTRAINEMENT)}
        self.assertTrue(familles.isdisjoint(FAMILLES_INEDITES))


class TestScenarioInvalide(unittest.TestCase):
    def test_messages_clairs(self):
        base = {"id": "x", "fichiers": [{"id": "F01"}], "etapes": [bloquer(0, "F01")]}
        cas = [
            [], {**base, "id": ""}, {**base, "fichiers": []}, {**base, "fichiers": [{"id": "A"}, {"id": "A"}]},
            {**base, "etapes": []}, {**base, "etapes": [{"t": -1, "action": "bloquer", "cible": "F01"}]},
            {**base, "etapes": [{"t": True, "action": "bloquer", "cible": "F01"}]},
            {**base, "etapes": [{"t": float("nan"), "action": "bloquer", "cible": "F01"}]},
            {**base, "etapes": [{"t": 0, "action": "chiffrer", "cible": "F01"}]},
            {**base, "etapes": [{"t": 0, "action": ["bloquer"], "cible": "F01"}]},
            {**base, "etapes": [{"t": 0, "action": "bloquer"}]},
            {**base, "profil": {"favoris": []}}, {**base, "profil": {"cookies": 3}},
            {**base, "detection": {"seuil_rafale": 0}}, {**base, "detection": {"tenue_s": 0}}, {**base, "nature": "autre"}, {**base, "titre": "\ud800"},
        ]
        for donnees in cas:
            with self.subTest(donnees), self.assertRaises(ErreurScenario):
                depuis_dict(donnees)


class TestCsv(unittest.TestCase):
    def test_formule_neutralisee(self):
        rejeu = rejouer(scenario([bloquer(0, "=1+1")]), defense="aucune")
        self.assertIn(",'=1+1,", en_csv(rejeu.evenements))


if __name__ == "__main__":
    unittest.main()
