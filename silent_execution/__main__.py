"""Point d'entrée : interface graphique par défaut, ou commandes en ligne."""

import argparse
import json
import secrets
import sys
import webbrowser
from datetime import datetime
from pathlib import Path

from .apprentissage import enregistrer, entrainer
from .audit import ErreurJournal, auditer, ouvrir_document
from .calculatrice import ErreurCalcul, calculer
from .campagne import evaluer
from .detection import AUCUNE, DEFENSES
from .journal import en_csv, en_json, sceller
from .moteur import rejouer
from .scenario import ErreurScenario, charger
from .serveur import ServeurLocal


class ErreurCle(ValueError):
    """Clé de scellement absente ou trop courte."""


def main(arguments: list[str] | None = None) -> int:
    for flux in (sys.stdout, sys.stderr):
        # La console Windows n'est pas toujours en UTF-8 : un accent ne doit pas tout arrêter.
        if hasattr(flux, "reconfigure"):
            flux.reconfigure(errors="replace")
    options = _analyseur().parse_args(arguments)
    try:
        return options.fonction(options)
    except (ErreurScenario, ErreurJournal, ErreurCalcul, ErreurCle) as erreur:
        print(f"Erreur : {erreur}", file=sys.stderr)
    except OSError as erreur:
        print(f"Erreur : {erreur}", file=sys.stderr)
    return 2


def _analyseur() -> argparse.ArgumentParser:
    analyseur = argparse.ArgumentParser(prog="silent_execution", description=__doc__)
    analyseur.set_defaults(fonction=_interface, port=8765, sans_navigateur=False, cle=None)
    commandes = analyseur.add_subparsers(title="commandes")

    interface = commandes.add_parser("interface", help="ouvrir l'interface (par défaut)")
    interface.add_argument("--port", type=int, default=8765)
    interface.add_argument("--sans-navigateur", action="store_true")
    interface.add_argument("--cle", type=Path, help="fichier de clé, pour vérifier les sceaux plus tard")
    interface.set_defaults(fonction=_interface)

    rejeu = commandes.add_parser("rejouer", help="rejouer un scénario dans le terminal")
    rejeu.add_argument("scenario", type=Path)
    rejeu.add_argument("--defense", choices=list(DEFENSES), default=AUCUNE)
    rejeu.add_argument("--debut", type=_date, help="heure de départ, pour obtenir un journal identique")
    rejeu.add_argument("--export", type=Path, help="enregistrer le journal (.json ou .csv)")
    rejeu.add_argument("--cle", type=Path, help="fichier de clé, pour sceller l'export JSON")
    rejeu.set_defaults(fonction=_rejouer)

    audit = commandes.add_parser("auditer", help="vérifier un journal JSON exporté")
    audit.add_argument("journal", type=Path)
    audit.add_argument("--affirmation", type=int, help="nombre de fichiers indisponibles à vérifier")
    audit.add_argument("--cle", type=Path, help="fichier de clé, pour vérifier le sceau")
    audit.set_defaults(fonction=_auditer)

    campagne = commandes.add_parser("campagne", help="mesurer les défenses sur des scénarios tirés au sort")
    campagne.add_argument("--nombre", type=int, default=300)
    campagne.add_argument("--graine", type=int, default=2026)
    campagne.set_defaults(fonction=_campagne)

    entrainement = commandes.add_parser("entrainer", help="réapprendre les poids de la défense apprise")
    entrainement.add_argument("--enregistrer", action="store_true", help="remplacer modele.json")
    entrainement.set_defaults(fonction=_entrainer)

    cle = commandes.add_parser("creer-cle", help="créer une clé de scellement")
    cle.add_argument("fichier", type=Path)
    cle.set_defaults(fonction=_creer_cle)

    calcul = commandes.add_parser("calculer", help="évaluer un calcul")
    calcul.add_argument("expression")
    calcul.set_defaults(fonction=_calculer)
    return analyseur


def _date(texte: str) -> datetime:
    try:
        return datetime.fromisoformat(texte)
    except ValueError:
        raise argparse.ArgumentTypeError("format attendu : 2026-12-28T10:00:00+01:00") from None


def _interface(options: argparse.Namespace) -> int:
    try:
        serveur = ServeurLocal(options.port, _lire_cle(options.cle))
    except (OSError, OverflowError):
        print(f"Erreur : le port {options.port} n'est pas utilisable. "
              "Essayez : python -m silent_execution interface --port 0", file=sys.stderr)
        return 2
    adresse = f"http://127.0.0.1:{serveur.server_address[1]}/"
    print(f"Silent Execution : {adresse}\nCtrl+C pour arrêter.")
    if not options.sans_navigateur:
        webbrowser.open(adresse)
    try:
        serveur.serve_forever()
    except KeyboardInterrupt:
        print("\nArrêt.")
    finally:
        serveur.server_close()
    return 0


def _rejouer(options: argparse.Namespace) -> int:
    if options.export and options.export.suffix.lower() not in (".json", ".csv"):
        print("Erreur : l'export doit se terminer par .json ou .csv.", file=sys.stderr)
        return 2
    cle = _lire_cle(options.cle)
    scenario = charger(options.scenario)
    rejeu = rejouer(scenario, defense=options.defense, debut=options.debut)

    print(f"{scenario.titre} (défense : {options.defense})\n")
    for e in rejeu.evenements:
        heure = datetime.fromisoformat(e["heure"]).strftime("%H:%M:%S")
        print(f"{e['id']}  {heure}  {e['action']:<11}  {e['cible']:<14}  {e['resultat']:<10}  {e['message']}")

    c = rejeu.compteurs
    print("\nEntrées du profil traitées")
    for categorie, nombre in c["entrees_lues"].items():
        print(f"  {categorie:<13} {'absente' if nombre is None else nombre}")
    print("\nFichiers indisponibles")
    print(f"  avant {c['bloques_avant']}, au pic {c['bloques_pic']}, après {c['bloques_apres']}")
    print(f"  tentatives de blocage : {c['tentatives']}, changements d'état réels : {c['blocages_reels']}")

    if options.export:
        if options.export.suffix.lower() == ".csv":
            # Excel ne reconnaît l'UTF-8 d'un CSV que si le fichier commence par un BOM.
            options.export.write_text(en_csv(rejeu.evenements), encoding="utf-8-sig", newline="\n")
        else:
            sceau = sceller(rejeu.evenements, cle) if cle else None
            options.export.write_text(en_json(rejeu.evenements, sceau), encoding="utf-8", newline="\n")
        print(f"\nJournal enregistré : {options.export}")
    return 0


def _auditer(options: argparse.Namespace) -> int:
    try:
        document = json.loads(options.journal.read_text(encoding="utf-8-sig"))
    except ValueError:
        raise ErreurJournal("Le journal n'est pas un fichier JSON valide.") from None
    evenements, sceau = ouvrir_document(document)
    rapport = auditer(evenements, options.affirmation, sceau=sceau, cle=_lire_cle(options.cle))

    print("Journal cohérent." if rapport["integre"] else "Journal rejeté :")
    for anomalie in rapport["anomalies"]:
        print(f"  {anomalie}")
    print(f"Sceau : {rapport['sceau']}")
    print(f"Tentatives de blocage : {rapport['tentatives']} ({', '.join(rapport['tentatives_ids']) or 'aucune'})")
    print(f"Fichiers distincts réellement bloqués : {rapport['fichiers_touches']}")
    for fichier, preuves in rapport["preuves_blocage"].items():
        print(f"  {fichier} : {', '.join(preuves)}")
    print(f"Retour à l'état initial : {'oui' if rapport['etat_initial_retrouve'] else 'non'}"
          f" ({', '.join(rapport['preuves_restauration']) or 'aucune restauration effective'})")
    if "affirmation" in rapport:
        jugement = rapport["affirmation"]
        print(f"Affirmation « {options.affirmation} fichiers indisponibles » : {jugement['verdict']}."
              f"\n  {jugement['explication']}")
    return 0 if rapport["integre"] else 1


def _campagne(options: argparse.Namespace) -> int:
    try:
        resultat = evaluer(options.nombre, options.graine)
    except ValueError as erreur:
        print(f"Erreur : {erreur}", file=sys.stderr)
        return 2
    print(f"{resultat['nombre']} scénarios générés, graine {resultat['graine']}\n")
    print(f"{'Défense':<10}{'Seuil':>6}{'Attaques détectées':>20}{'Fausses alertes':>17}{'Fichiers perdus':>17}")
    for defense, points in resultat["courbes"].items():
        for p in points:
            print(f"{defense:<10}{p['seuil']:>6g}{p['detection']['taux']:>20.1%}"
                  f"{p['fausses_alertes']['taux']:>17.1%}{p['fichiers_perdus']:>17.1%}")
    reglages = resultat["reglages"]
    print("\nPart des scénarios isolés, avec " + ", ".join(f"{d} au seuil {s:g}" for d, s in reglages.items()))
    for f in resultat["familles"]:
        print(f"  {f['famille']:<25}" + "".join(f"  {d} {f[d]['taux']:>6.1%}" for d in reglages)
              + ("  (jamais vue à l'entraînement)" if f["inedite"] else ""))
    return 0


def _entrainer(options: argparse.Namespace) -> int:
    print("Entraînement en cours…")
    modele = entrainer()
    print(json.dumps(modele, ensure_ascii=False, indent=2))
    if options.enregistrer:
        enregistrer(modele)
        print("Modèle enregistré.")
    return 0


def _creer_cle(options: argparse.Namespace) -> int:
    # Le mode « x » refuse d'écraser une clé existante : ses sceaux deviendraient invérifiables.
    with options.fichier.open("x", encoding="ascii") as fichier:
        fichier.write(secrets.token_hex(32))
    print(f"Clé créée : {options.fichier}. Gardez-la hors du dépôt Git et séparée des journaux.")
    return 0


def _lire_cle(chemin: Path | None) -> bytes | None:
    if chemin is None:
        return None
    cle = chemin.read_bytes().strip()
    if len(cle) < 32:
        raise ErreurCle("La clé est trop courte. Créez-en une avec la commande creer-cle.")
    return cle


def _calculer(options: argparse.Namespace) -> int:
    print(calculer(options.expression))
    return 0


if __name__ == "__main__":
    sys.exit(main())
