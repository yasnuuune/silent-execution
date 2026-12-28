import http.client
import json
import threading
import unittest

from silent_execution.serveur import PAGES, ServeurLocal


class TestServeur(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.serveur = ServeurLocal(0)
        cls.port = cls.serveur.server_address[1]
        threading.Thread(target=cls.serveur.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.serveur.shutdown()
        cls.serveur.server_close()

    def appeler(self, methode, chemin, corps=None, entetes=None):
        connexion = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            contenu = json.dumps(corps) if corps is not None else None
            connexion.request(methode, chemin, contenu, entetes or {"Content-Type": "application/json"})
            reponse = connexion.getresponse()
            return reponse.status, reponse.read()
        finally:
            connexion.close()

    def test_pages(self):
        for chemin in PAGES:
            with self.subTest(chemin):
                self.assertEqual(self.appeler("GET", chemin)[0], 200)

    def test_chemins_exterieurs_refuses(self):
        for chemin in ("/../README.md", "/%2e%2e/README.md", "/serveur.py"):
            with self.subTest(chemin):
                self.assertEqual(self.appeler("GET", chemin)[0], 404)

    def test_hote_externe_refuse(self):
        self.assertEqual(self.appeler("GET", "/", entetes={"Host": "pirate.example"})[0], 403)

    def test_formulaire_externe_refuse(self):
        statut, _ = self.appeler("POST", "/api/calculer", {"expression": "1"}, {"Content-Type": "text/plain"})
        self.assertEqual(statut, 400)

    def test_calcul(self):
        self.assertEqual(json.loads(self.appeler("POST", "/api/calculer", {"expression": "6×7"})[1]), {"resultat": "42"})
        self.assertEqual(self.appeler("POST", "/api/calculer", {"expression": "1/0"})[0], 400)

    def test_empreintes_stables_apres_passage_par_le_navigateur(self):
        """JavaScript écrit 4 pour 4.0 : l'export doit rester vérifiable."""
        scenario = {"id": "s", "fichiers": [{"id": "F01"}],
                    "etapes": [{"t": 4.0, "action": "bloquer", "cible": "F01"},
                               {"t": 5.25, "action": "restaurer", "cible": "F01"}]}
        statut, contenu = self.appeler("POST", "/api/simuler", {"scenario": scenario})
        self.assertEqual(statut, 200)
        self.assertNotIn(b'"t": 4.0', contenu)
        journal = json.loads(contenu)["rejeux"]["avancee"]
        rapport = json.loads(self.appeler("POST", "/api/auditer", {"journal": journal, "affirmation": 1})[1])
        self.assertTrue(rapport["integre"])
        self.assertEqual(rapport["sceau"], "valide")

    def test_falsification_experte(self):
        rejeux = json.loads(self.appeler("POST", "/api/simuler", {"id": "attaque-eclair"})[1])["rejeux"]
        _, contenu = self.appeler("POST", "/api/falsifier", {"journal": rejeux["aucune"], "faussaire": "expert"})
        resultat = json.loads(contenu)
        self.assertTrue(resultat["chaine_seule"]["integre"])
        self.assertFalse(resultat["chaine_et_sceau"]["integre"])

    def test_campagne(self):
        self.assertEqual(self.appeler("POST", "/api/campagne", {"nombre": 50, "graine": 1})[0], 200)
        for corps in ({"nombre": 10**9, "graine": 1}, {"nombre": 50}, {"nombre": "50", "graine": 1}):
            with self.subTest(corps):
                self.assertEqual(self.appeler("POST", "/api/campagne", corps)[0], 400)

    def test_requetes_mal_formees(self):
        for corps in ([], {"id": "inexistant"}, {"id": []}, {"scenario": {}}):
            with self.subTest(corps):
                self.assertEqual(self.appeler("POST", "/api/simuler", corps)[0], 400)
        self.assertEqual(self.appeler("POST", "/api/auditer", {"journal": {"evenements": 3}})[0], 400)


if __name__ == "__main__":
    unittest.main()
