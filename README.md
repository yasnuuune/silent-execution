# Silent Execution

Laboratoire de rejeu d'un incident de rançongiciel. Une calculatrice Python fonctionnelle sert de façade ; derrière elle, un tableau de bord rejoue l'attaque, compare trois défenses, dont une apprise par régression logistique, les mesure sur des centaines de scénarios et fait auditer un journal scellé par un contrôleur indépendant.

*A ransomware incident replay lab: a working calculator as the decoy, two rule-based detectors and one logistic-regression model written from scratch, benchmarked on randomly generated attacks and legitimate activity, an HMAC-sealed hash-chained event log and an independent auditor. Pure Python, no dependencies. Everything is fictional and stays in memory.*

![Interface pendant une simulation](docs/interface.png)

Mini-projet P4, Sécurité informatique, 3LI, ESSTHS, 2026/2027. Travail individuel.

## En bref

1. Vous faites un calcul et appuyez sur `=`. Le résultat est juste, mais un faux programme malveillant démarre derrière : c'est un cheval de Troie simulé.
2. Il « lit » un profil inventé, puis « bloque » des fichiers inventés.
3. Une défense observe les événements. Si elle reconnaît une attaque, elle isole le poste et les tentatives suivantes sont refusées.
4. Les fichiers sont restaurés. Un contrôleur indépendant relit le journal pour établir ce qui s'est vraiment passé.

L'idée centrale : une tentative n'est pas un effet. Bloquer deux fois le même fichier ne rend qu'un seul fichier indisponible.

## Ce que le programme ne fait pas

Il ne lit aucun navigateur, n'ouvre aucun fichier personnel et ne contient aucun code de chiffrement. « Bloquer » un fichier change un mot dans un dictionnaire Python (`registre.py`). Le profil, les comptes et les fichiers sont inventés, avec des domaines réservés en `.example`. Le programme n'écrit un fichier que si vous le demandez : un journal exporté ou une clé de scellement.

## Installation et lancement

Il faut Python 3.10 ou plus récent. Il n'y a rien d'autre à installer.

```
git clone https://github.com/yasnuuune/silent-execution.git
cd silent-execution
python -m silent_execution
```

Sous Windows, si `python` n'est pas reconnu, utilisez `py -m silent_execution`. L'interface s'ouvre dans le navigateur à l'adresse `http://127.0.0.1:8765/`. Elle n'est accessible que depuis votre machine.

## Reproduire la démonstration

1. Choisissez « Attaque éclair », laissez la défense sur « Aucune » et saisissez votre prédiction.
2. Faites un calcul, par exemple `12,5 × 4`, puis appuyez sur `=`.
3. Le résultat `50` s'affiche et la simulation démarre. Résultat attendu : 13 tentatives, 12 fichiers bloqués au pic, 0 à la fin.
4. Choisissez la défense avancée et appuyez de nouveau sur `=`. Résultat attendu : 13 tentatives, 4 fichiers bloqués, isolement à 8 s.
5. Dans l'audit, vérifiez l'affirmation « 13 fichiers », puis comparez « Falsifier en débutant » et « Falsifier en expert ».
6. Lancez les scénarios « Sauvegarde légitime » et « Attaque patiente » pour voir où la défense simple se trompe.
7. En bas de page, lancez le banc d'essai.

Pour découvrir le projet ou le présenter, choisissez la vitesse « Pas à pas » : chaque événement est expliqué, et vous passez au suivant quand vous voulez.

Tout existe aussi en ligne de commande. Avec `--debut`, deux rejeux produisent exactement le même journal, empreintes comprises.

```
python -m silent_execution rejouer scenarios/01_attaque_eclair.json --defense avancee
python -m silent_execution rejouer scenarios/03_double_tentative.json --debut 2026-12-28T10:00:00+01:00 --export journal.json
python -m silent_execution auditer journal.json --affirmation 2
python -m silent_execution campagne --nombre 300 --graine 2026
```

Pour sceller un journal et vérifier son sceau plus tard :

```
python -m silent_execution creer-cle secret.cle
python -m silent_execution rejouer scenarios/01_attaque_eclair.json --cle secret.cle --export journal.json
python -m silent_execution auditer journal.json --cle secret.cle
```

Sans `--cle`, l'interface crée une clé à chaque lancement : ses sceaux ne sont vérifiables que jusqu'à la fermeture du programme.

## Scénarios fournis

| Fichier | Ce qu'il montre | Aucune | Simple | Avancée | Apprise |
|---|---|---|---|---|---|
| `01_attaque_eclair.json` | Profil complet, 12 fichiers visés en rafale, F03 visé deux fois | 12 bloqués | 4 | 4 | 6 |
| `02_attaque_lente.json` | Cookies absents, un leurre en place | 6 bloqués | 3 | 3 | 3 |
| `03_double_tentative.json` | Cas de test du sujet : F01 bloqué deux fois, puis restauré | 1 bloqué | 1 | 1 | 1 |
| `04_sauvegarde_legitime.json` | Activité normale, à ne pas interrompre | | coupée à tort | laissée tranquille | laissée tranquille |
| `05_attaque_patiente.json` | Un fichier toutes les 15 s, sans leurre | 10 bloqués | 10 | 5 | 6 |

Des journaux exportés se trouvent dans `exemples/`.

### Charger un scénario inédit

Utilisez « Importer… » dans l'interface, ou passez le fichier à la commande `rejouer`.

```json
{
  "id": "inedit",
  "titre": "Mon scénario",
  "profil": { "identifiants": [{ "id": "ID-01" }], "historique": [] },
  "fichiers": [{ "id": "F01", "nom": "notes.txt" }, { "id": "F02", "leurre": true }],
  "etapes": [
    { "t": 0, "action": "lire_profil" },
    { "t": 3, "action": "bloquer", "cible": "F01" },
    { "t": 9, "action": "restaurer", "cible": "*" }
  ]
}
```

- `t` est en secondes depuis le lancement. Les actions sont `lire_profil`, `bloquer` et `restaurer`. La cible `*` vise tous les fichiers.
- Une catégorie manquante dans `profil` est signalée « absente ». Une liste vide compte 0 entrée. Ce sont deux résultats différents.
- `detection` est facultatif : `{ "seuil_rafale": 3, "fenetre_s": 10, "seuil_accumulation": 3, "tenue_s": 20 }`.
- `nature` est facultatif : `attaque` (par défaut) ou `legitime`. Les détecteurs ne lisent jamais ce champ.

## Cas de test du sujet

Un seul fichier F01, deux tentatives de blocage, puis une restauration.

| Événement | Action | État de F01 | Fichiers indisponibles | Changement réel |
|---|---|---|---|---|
| E0001 | début | disponible | 0 | |
| E0002 | bloquer F01 | bloqué | 1 | oui |
| E0003 | bloquer F01 | bloqué | 1 | non |
| E0004 | restaurer F01 | disponible | 0 | oui |

**Résultat à auditer : « deux tentatives ont rendu deux fichiers indisponibles ».** C'est faux. Le journal contient deux tentatives (E0002 et E0003), mais E0003 porte « bloqué » avant et après : rien n'a changé. Un seul fichier distinct est devenu indisponible. E0004 prouve le retour à l'état initial, « disponible ».

## Les trois défenses

| Règle | Se déclenche quand | Effet | Simple | Avancée | Apprise |
|---|---|---|---|---|---|
| LEURRE | un fichier piège est visé | isole | oui | oui | oui |
| RAFALE | trop de fichiers distincts sont bloqués en 10 s | isole | tous les blocages | seulement les fichiers pas encore libérés | non |
| ACCUMULATION | trop de fichiers restent bloqués 20 s ou plus | isole | non | oui | non |
| RISQUE | le modèle estime le risque d'attaque à 90 % ou plus | isole | non | non | oui |
| PROFIL | identifiants et cookies sont lus coup sur coup | alerte | oui | oui | oui |

L'idée de la défense avancée : une sauvegarde bloque un fichier puis le libère, un rançongiciel ne libère rien.

### La défense apprise

C'est une régression logistique écrite sans bibliothèque. À chaque blocage, `comportement.py` résume la situation en cinq nombres. Chaque nombre est multiplié par un poids, et la somme est convertie en probabilité d'attaque. Les poids sont trouvés par descente de gradient sur 600 scénarios générés.

| Ce qu'elle observe | Poids appris |
|---|---|
| Fichiers bloqués en ce moment | +7,0 |
| Fichiers bloqués en 10 s | -0,4 |
| Part de fichiers libérés | -8,2 |
| Durée des blocages en cours | -0,4 |
| Part du parc déjà touchée | +0,8 |

Le modèle a retrouvé seul l'idée de la défense avancée : retenir des fichiers inquiète, les libérer rassure.

Les scénarios sont séparés en trois jeux, tirés avec des graines différentes : 600 pour apprendre les poids, 600 pour choisir le seuil (celui qui perd le moins de fichiers avec 5 % de fausses alertes au plus), et ceux du banc d'essai pour noter le résultat. Le banc refuse les graines réservées à l'apprentissage. Pour refaire l'entraînement : `python -m silent_execution entrainer`.

### Résultats du banc d'essai

300 scénarios générés (150 attaques, 150 activités légitimes), graine 2026.

![Compromis entre fichiers perdus et fausses alertes](docs/banc_essai.png)

Chaque point est un réglage. Plus bas et plus à gauche, c'est mieux.

| Défense | Réglage | Attaques détectées | Fausses alertes | Fichiers perdus |
|---|---|---|---|---|
| Simple | seuil 3 | 77 % | 67 % | 50 % |
| Avancée | seuil 3 | 100 % | 37 % | 30 % |
| Avancée | seuil 6 | 97 % | 0 % | 51 % |
| Apprise | risque 90 % | 100 % | 1 % | 45 % |

**Lecture.** Face à la défense avancée au seuil 3, la défense apprise supprime presque toutes les fausses alertes, mais elle attend plus longtemps et perd plus de fichiers. La comparaison la plus juste est avec le seuil 6, où les fausses alertes sont proches : la défense apprise perd alors 45 % des fichiers au lieu de 51 %. Le gain est réel, mais modeste.

**Son point faible.** Une « attaque déguisée », absente de l'entraînement, bloque et libère des fichiers appâts pour imiter une sauvegarde. La défense apprise n'en détecte que 68 %, contre 94 % pour la défense avancée. Elle a appris que libérer des fichiers rassure, et l'attaquant exploite cette idée. Un modèle ne vaut que ce que valent ses exemples : en pratique, il faudrait le combiner avec des règles.

## Organisation du code

| Fichier | Rôle |
|---|---|
| `calculatrice.py` | Évalue les calculs à partir d'un arbre syntaxique, sans `eval()` |
| `scenario.py` | Lit et contrôle les scénarios JSON |
| `registre.py` | Garde l'état des fichiers fictifs en mémoire |
| `journal.py` | Écrit les événements, les chaîne par SHA-256 et les scelle par HMAC |
| `detection.py` | Contient les trois détecteurs |
| `comportement.py`, `modele.json` | Mesurent le comportement et calculent le risque de la défense apprise |
| `apprentissage.py` | Entraîne ce modèle et choisit son seuil |
| `moteur.py` | Rejoue les étapes et relie les modules précédents |
| `audit.py` | Reconstruit l'incident à partir du seul journal |
| `campagne.py` | Génère les scénarios du banc d'essai et mesure les défenses |
| `falsification.py` | Simule les deux faussaires |
| `serveur.py`, `web/` | Interface locale |

### Décisions importantes

- **La touche `=` déclenche la simulation.** Dans une vraie attaque, l'utilisateur croit seulement calculer. Ici, l'interface annonce ce déclenchement sous les touches : la simulation reste lancée à la demande. Un calcul invalide ne la lance pas.
- **Compter des états, pas des tentatives.** Le nombre de fichiers indisponibles est recalculé à partir du registre, où chaque identifiant n'apparaît qu'une fois. Une deuxième tentative ne peut donc pas le gonfler.
- **Un contrôleur séparé.** `audit.py` n'importe ni le moteur ni le registre. Si le moteur se trompe dans un compteur, l'audit le contredit.
- **Une alerte n'isole pas toujours.** Lire identifiants et cookies est suspect, mais un navigateur légitime le fait aussi. La règle PROFIL alerte seulement. Les autres règles isolent.
- **Une chaîne et un sceau.** La chaîne indique quelle ligne a changé, mais un expert peut la recalculer. Le sceau HMAC dépend d'une clé secrète : il révèle la falsification experte, sans dire où elle se trouve.

## Limites

- **Le sceau vaut ce que vaut la clé.** Un attaquant qui la vole peut sceller un faux journal. Dans un vrai système, elle serait gardée sur une autre machine.
- **Le banc d'essai est synthétique.** J'ai choisi les rythmes des attaques et des activités légitimes. Les pourcentages comparent les défenses entre elles, ils ne prédisent pas leur efficacité contre un vrai rançongiciel.
- **La règle ACCUMULATION attend un nouveau blocage pour se réévaluer.** Elle n'a pas de minuterie propre.
- **L'horodatage est simulé.** L'heure de chaque événement est l'heure de lancement plus `t`. L'animation est accélérée.

## Tests

```
python -m unittest
```

Les tests couvrent la calculatrice, le cas du sujet, les trois défenses, le sceau et les falsifications du journal, le banc d'essai, les scénarios invalides et le serveur local.

## Aide extérieure

Ce projet a été réalisé avec l'aide de Claude, une IA d'Anthropic : choix d'architecture, code, tests, interface, banc d'essai, défense apprise et première version de ce README.

Polices incluses sous licence SIL OFL : Schibsted Grotesk et Spline Sans Mono (`silent_execution/web/polices/`). Techniques citées : [MITRE ATT&CK](https://attack.mitre.org/).
