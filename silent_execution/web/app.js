"use strict";

const $ = (id) => document.getElementById(id);

// Tout texte passe par textContent : un scénario importé ne peut pas injecter de HTML.
function creer(balise, options = {}, ...enfants) {
  const element = document.createElement(balise);
  const { classe, ...proprietes } = options;
  if (classe) element.className = classe;
  Object.assign(element, proprietes);
  element.append(...enfants.filter((e) => e !== null && e !== undefined));
  return element;
}

function ligne(titre, ...valeurs) {
  return creer("tr", {}, creer("th", { scope: "row", textContent: titre }),
    ...valeurs.map((v) => creer("td", {}, v instanceof Node ? v : String(v))));
}

async function api(chemin, corps) {
  let reponse;
  try {
    reponse = await fetch(chemin, corps && {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(corps),
    });
  } catch {
    throw new Error("Le programme Python ne répond plus. Relancez-le, puis rechargez la page.");
  }
  const donnees = await reponse.json();
  if (!reponse.ok) throw new Error(donnees.erreur);
  return donnees;
}

function afficherErreur(message) {
  $("erreur").textContent = message ?? "";
  $("erreur").hidden = !message;
}

/* Calculatrice */

const TOUCHES = ["7", "8", "9", "÷", "C", "4", "5", "6", "×", "⌫", "1", "2", "3", "−", "(", "0", ",", "%", "+", ")", "^", "="];
let resultatAffiche = false;

function preparerCalculatrice() {
  const champ = $("expression");
  for (const touche of TOUCHES) {
    const classe = touche === "=" ? "egal" : /[\d,]/.test(touche) ? "" : "operation";
    const bouton = creer("button", { type: "button", classe, textContent: touche });
    if (touche === "⌫") bouton.setAttribute("aria-label", "Effacer le dernier caractère");
    if (touche === "C") bouton.setAttribute("aria-label", "Tout effacer");
    if (touche === "=") bouton.style.gridColumn = "span 4";
    bouton.addEventListener("click", () => appuyer(touche));
    $("touches").append(bouton);
  }
  champ.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); appuyer("="); }
    else if (e.key === "Escape") appuyer("C");
    else if (resultatAffiche && /^[\d.,(]$/.test(e.key)) champ.value = "";
    if (e.key !== "Enter") resultatAffiche = false;
  });
}

async function appuyer(touche) {
  const champ = $("expression");
  if (touche === "=") {
    const calcul = champ.value;
    try {
      const { resultat } = await api("/api/calculer", { expression: calcul });
      champ.value = resultat.replace(".", ",");
      $("note").textContent = `${calcul} =`;
      resultatAffiche = true;
    } catch (erreur) {
      $("note").textContent = erreur.message;
      return;
    }
    // Pendant un rejeu, la calculatrice continue de calculer sans en relancer un autre.
    if (courant && !enCours) lancer();
    return;
  }
  if (touche === "C") champ.value = "";
  else if (touche === "⌫") champ.value = champ.value.slice(0, -1);
  else champ.value = (resultatAffiche && /[\d,(]/.test(touche) ? "" : champ.value) + touche;
  resultatAffiche = false;
  $("note").textContent = "";
}

/* Scénarios */

const MESURES = [
  ["tentatives", "Tentatives de blocage"],
  ["bloques_pic", "Fichiers indisponibles au pic"],
  ["bloques_apres", "Fichiers indisponibles à la fin"],
];
let catalogue = [];
let courant = null;   // { resume, requete }
let rejeu = null;     // réponse du serveur pour le dernier lancement
let minuterie = null;
let terminer = null;
let suivant = null;
let enCours = false;

const defense = () => document.querySelector('input[name="defense"]:checked').value;

function choisir(resume, requete) {
  courant = { resume, requete };
  $("description").textContent = resume.description;
  afficherErreur();
  remettreAZero();
}

function remettreAZero() {
  rejeu = null;
  $("analyse").hidden = true;
  $("explication").hidden = true;
  $("verdict").replaceChildren();
  $("journal").replaceChildren();
  $("ruban-vide").hidden = false;
  $("fichiers").replaceChildren(...courant.resume.fichiers.map((f) => {
    const element = creer("li", {}, creer("strong", { textContent: f.nom, title: f.nom }), creer("span"));
    element.dataset.id = f.id;
    element.dataset.leurre = f.leurre ? "1" : "";
    return peindre(element, f.etat);
  }));
  const bloques = courant.resume.fichiers.filter((f) => f.etat === "bloqué").length;
  compter(bloques);
  afficherCompteurs(bloques, "", "");
  $("profil").replaceChildren(creer("tr", {}, creer("td", { colSpan: 2, textContent: "Aucune lecture pour l'instant." })));
  for (const [cle] of MESURES) {
    $(`obtenu-${cle}`).textContent = "";
    $(`ecart-${cle}`).textContent = "";
  }
}

function peindre(element, etat) {
  element.classList.toggle("bloque", etat === "bloqué");
  element.lastChild.textContent = `${element.dataset.id}${element.dataset.leurre && " (leurre)"} : ${etat}`;
  return element;
}

function compter(bloques) {
  const total = courant.resume.fichiers.length;
  $("compte").textContent = `Disponibles : ${total - bloques}. Bloqués : ${bloques}.`;
}

function afficherCompteurs(avant, pic, apres) {
  const total = courant.resume.fichiers.length;
  const disponibles = (n) => (n === "" ? "" : total - n);
  $("compteurs").replaceChildren(
    ligne("Disponibles", disponibles(avant), disponibles(pic), disponibles(apres)),
    ligne("Bloqués", avant, pic, apres),
  );
}

/* Rejeu */

async function lancer() {
  afficherErreur();
  verrouiller(true);
  try {
    const resultat = await api("/api/simuler", courant.requete);
    remettreAZero();
    rejeu = resultat;
  } catch (erreur) {
    afficherErreur(erreur.message);
    verrouiller(false);
    return;
  }

  const { evenements } = rejeu.rejeux[defense()];
  let position = 0;
  const imprimer = () => { appliquer(evenements[position]); position += 1; };
  const conclure = () => {
    clearTimeout(minuterie);
    while (position < evenements.length) imprimer();
    terminer = null;
    suivant = null;
    verrouiller(false);
    conclureRejeu();
  };

  const vitesse = $("vitesse").value;
  if (vitesse === "0") { conclure(); return; }
  terminer = conclure;
  $("consigne").hidden = true;
  $("commandes").hidden = false;
  $("suivant").hidden = vitesse !== "pas";

  if (vitesse === "pas") {
    suivant = () => {
      const premier = evenements[position];
      imprimer();
      // Les restaurations simultanées forment une seule étape : douze clics n'apprendraient rien.
      while (premier.action === "restaurer" && evenements[position]?.action === "restaurer"
        && evenements[position].t === premier.t) imprimer();
      expliquer(premier);
      if (position === evenements.length) conclure();
    };
    suivant();
    // Garde l'explication et les fichiers visibles ensemble pendant les étapes.
    $("t-fichiers").scrollIntoView();
    return;
  }

  const duree = Number(vitesse);
  const echelle = duree / Math.max(evenements.at(-1).t, 1);
  // Les événements simultanés s'impriment l'un après l'autre pour rester lisibles.
  const pause = Math.min(60, duree / evenements.length);
  const avancer = () => {
    imprimer();
    if (position === evenements.length) { conclure(); return; }
    const attente = (evenements[position].t - evenements[position - 1].t) * echelle;
    minuterie = setTimeout(avancer, Math.max(attente, pause));
  };
  avancer();
}

function verrouiller(actif) {
  enCours = actif;
  for (const id of ["scenario", "ouvrir", "vitesse"]) $(id).disabled = actif;
  for (const radio of document.querySelectorAll('input[name="defense"]')) radio.disabled = actif;
  for (const [cle] of MESURES) $(`prevu-${cle}`).disabled = actif;
  $("ouvrir").parentElement.classList.toggle("inactif", actif);
  if (!actif) {
    $("consigne").hidden = false;
    $("commandes").hidden = true;
  }
}

function appliquer(e) {
  $("ruban-vide").hidden = true;
  const rouge = e.action === "alerte" || (e.action === "bloquer" && e.resultat === "réussi");
  const details = creer("details", {},
    creer("summary", {},
      creer("span", { textContent: e.heure.slice(11, 19) }),
      creer("span", { classe: "quoi", textContent: `${e.action.replace("_", " ")} ${e.cible}` }),
      creer("span", { textContent: e.resultat })),
    creer("div", { classe: "detail" },
      creer("p", { textContent: `${e.id}. ${e.message}` }),
      e.technique && creer("p", { textContent: `ATT&CK ${e.technique}` }),
      creer("p", { textContent: `Précédent ${e.precedent.slice(0, 16)}…` }),
      creer("p", { textContent: `Empreinte ${e.empreinte.slice(0, 16)}…` })));
  const element = creer("li", { classe: rouge ? "rouge" : "" }, details);
  element.dataset.id = e.id;
  $("journal").append(element);
  $("ruban").scrollTop = $("ruban").scrollHeight;

  if ((e.action === "bloquer" || e.action === "restaurer") && e.avant !== e.apres) {
    for (const f of $("fichiers").children) if (f.dataset.id === e.cible) peindre(f, e.apres);
    compter($("fichiers").querySelectorAll(".bloque").length);
  }
}

function conclureRejeu() {
  const { compteurs } = rejeu.rejeux[defense()];
  afficherCompteurs(compteurs.bloques_avant, compteurs.bloques_pic, compteurs.bloques_apres);

  const lectures = Object.entries(compteurs.entrees_lues);
  $("profil").replaceChildren(...(lectures.length
    ? lectures.map(([categorie, n]) => ligne(categorie, n === null ? "Catégorie absente" : n))
    : [creer("tr", {}, creer("td", { colSpan: 2, textContent: "Ce scénario ne lit pas le profil." }))]));

  for (const [cle] of MESURES) {
    const prevu = $(`prevu-${cle}`).value;
    const juste = Number(prevu) === compteurs[cle];
    $(`obtenu-${cle}`).textContent = compteurs[cle];
    $(`ecart-${cle}`).className = prevu === "" ? "" : juste ? "juste" : "faux";
    $(`ecart-${cle}`).textContent = prevu === "" ? "Pas de prédiction" : juste ? "Exact" : `Écart de ${Math.abs(compteurs[cle] - prevu)}`;
  }

  $("analyse").hidden = false;
  comparer();
  listerTechniques();
  $("affirmation").value = compteurs.tentatives;
}

/* Mode pas à pas : une explication par événement */

const REGLES = {
  LEURRE: "Ce fichier est un piège. Personne n'a de raison d'y toucher, donc le signal est très fiable.",
  RAFALE: "Une personne ne modifie pas autant de fichiers en quelques secondes. C'est le rythme d'un programme.",
  ACCUMULATION: "Une sauvegarde libère les fichiers après les avoir copiés. Ici, ils restent bloqués : l'attaque est lente, mais elle se trahit.",
  PROFIL: "C'est suspect, mais un navigateur normal lit aussi ces données. La défense prévient sans couper le poste, pour éviter une fausse alerte.",
  RISQUE: "Aucune règle n'a été écrite pour ce cas. Le modèle a appris sur des exemples à reconnaître ce comportement.",
};

function commenter(e) {
  const legitime = rejeu.scenario.nature === "legitime";
  const bloques = $("fichiers").querySelectorAll(".bloque").length;
  switch (e.action) {
    case "début":
      return legitime
        ? ["Un logiciel de sauvegarde démarre", "Cette activité est normale. La défense ne le sait pas, elle ne voit que les événements."]
        : ["Le programme caché démarre", "La victime croit seulement avoir fait un calcul. C'est le principe du cheval de Troie : un outil utile qui cache autre chose."];
    case "lire_profil":
      return [`Lecture du profil : ${e.cible}`, {
        "réussi": "Beaucoup de rançongiciels volent des données avant de bloquer les fichiers, pour faire davantage pression sur la victime.",
        "absente": "« Absente » veut dire que la catégorie n'existe pas. Ce n'est pas la même chose qu'une catégorie présente avec 0 entrée.",
        "refusé": "Le poste est isolé : le vol de données est arrêté lui aussi.",
      }[e.resultat]];
    case "bloquer":
      return {
        "réussi": [`${e.cible} devient indisponible`, legitime
          ? "La sauvegarde bloque le fichier le temps de le copier. Vu de l'extérieur, cela ressemble au début d'une attaque."
          : `L'état a vraiment changé. Fichiers indisponibles : ${bloques}.`],
        "sans effet": [`Nouvelle tentative sur ${e.cible}, sans effet`, `C'est le piège du sujet : une tentative de plus, mais aucun fichier de plus. Le compteur reste à ${bloques}.`],
        "refusé": [`Tentative refusée sur ${e.cible}`, legitime
          ? "La défense s'est trompée : elle empêche une activité normale de continuer."
          : "Le poste est isolé. Cette tentative est comptée, mais le fichier reste disponible."],
        "inconnu": [`${e.cible} n'existe pas`, "La tentative est notée au journal, mais aucun fichier ne change d'état."],
      }[e.resultat];
    case "alerte":
      return [`Alerte ${e.cible}`, REGLES[e.cible]];
    case "isoler":
      return ["Le poste est isolé", "C'est la réponse à l'incident : couper le poste limite les dégâts. Les fichiers déjà bloqués le restent jusqu'à la restauration."];
    case "restaurer":
      return legitime
        ? [`${e.cible} est libéré`, "Voilà la différence avec un rançongiciel : une sauvegarde rend toujours les fichiers."]
        : ["Les fichiers sont restaurés", `Chacun revient à son état initial. Fichiers encore bloqués : ${bloques}. Le journal garde la preuve de chaque retour.`];
    default:
      return ["Fin de la simulation", "Le journal est complet. Plus bas, comparez les défenses et faites auditer le journal."];
  }
}

function expliquer(e) {
  const [titre, pourquoi] = commenter(e);
  $("explication").hidden = false;
  $("explication-titre").textContent = titre;
  $("explication-quoi").textContent = `${e.id}, à ${e.t} s. ${e.message}`;
  $("explication-pourquoi").textContent = pourquoi;
}

/* Comparaison des défenses */

const DEFENSES = ["aucune", "simple", "avancee", "apprise"];
const NOMS = { aucune: "Aucune défense", simple: "Défense simple", avancee: "Défense avancée", apprise: "Défense apprise" };

function comparer() {
  const parDefense = (mesurer) => DEFENSES.map((d) => mesurer(rejeu.rejeux[d]));
  const isolement = (r) => r.evenements.find((e) => e.action === "isoler");
  const legitime = rejeu.scenario.nature === "legitime";

  $("conclusion").textContent = DEFENSES.slice(1).map((d) => {
    const coupure = isolement(rejeu.rejeux[d]);
    const total = rejeu.rejeux.aucune.audit.fichiers_touches;
    const epargnes = total - rejeu.rejeux[d].audit.fichiers_touches;
    if (legitime) return `${NOMS[d]} : ${coupure ? `fausse alerte, l'activité est coupée à ${coupure.t} s` : "aucune fausse alerte"}.`;
    return `${NOMS[d]} : ${coupure ? `poste isolé à ${coupure.t} s, ${epargnes} fichiers épargnés sur ${total}` : "aucun isolement"}.`;
  }).join(" ");

  $("comparaison").replaceChildren(
    ligne("Fichiers distincts bloqués", ...parDefense((r) => r.audit.fichiers_touches)),
    ligne("Tentatives de blocage", ...parDefense((r) => r.audit.tentatives)),
    ligne("Tentatives refusées", ...parDefense((r) => r.evenements.filter((e) => e.action === "bloquer" && e.resultat === "refusé").length)),
    ligne("Règles déclenchées", ...parDefense((r) => r.evenements.filter((e) => e.action === "alerte").map((e) => e.cible).join(", ") || "Aucune")),
    ligne("Isolement du poste", ...parDefense((r) => (isolement(r) ? `À ${isolement(r).t} s` : "Non"))),
    ligne("Retour à l'état initial", ...parDefense((r) => (r.audit.etat_initial_retrouve ? "Oui" : "Non"))),
  );
  tracer();
}

function serie({ evenements, compteurs }) {
  let bloques = compteurs.bloques_avant;
  const points = [[0, bloques]];
  for (const e of evenements) {
    if (e.action !== "bloquer" && e.action !== "restaurer") continue;
    bloques += (e.apres === "bloqué") - (e.avant === "bloqué");
    points.push([e.t, bloques]);
  }
  return points;
}

/* Graphiques */

function svg(balise, attributs, texte) {
  const element = document.createElementNS("http://www.w3.org/2000/svg", balise);
  for (const [nom, valeur] of Object.entries(attributs)) element.setAttribute(nom, valeur);
  if (texte !== undefined) element.textContent = texte;
  return element;
}

function placerBulle(bulle, x, largeur, texte) {
  bulle.hidden = false;
  bulle.textContent = texte;
  bulle.style.left = `${x + bulle.offsetWidth + 14 > largeur ? Math.max(0, x - bulle.offsetWidth - 12) : x + 12}px`;
}

function tracer() {
  const series = DEFENSES.map((d) => [d, serie(rejeu.rejeux[d])]);
  const L = Math.max($("graphe").clientWidth, 260), H = 250, marge = { g: 30, d: 12, h: 10, b: 30 };
  const fin = Math.max(...series.map(([, points]) => points.at(-1)[0]), 1) * 1.04;
  const haut = Math.max(...series.flatMap(([, points]) => points.map((p) => p[1])), 1);
  const x = (t) => marge.g + (t / fin) * (L - marge.g - marge.d);
  const y = (n) => H - marge.b - (n / haut) * (H - marge.h - marge.b);

  const racine = svg("svg", {
    viewBox: `0 0 ${L} ${H}`, role: "img",
    "aria-label": "Nombre de fichiers bloqués au fil du temps pour chaque défense. Les valeurs clés figurent dans le tableau suivant.",
  });
  const pasY = Math.max(1, Math.ceil(haut / 4));
  for (let n = 0; n <= haut; n += pasY) {
    racine.append(svg("line", { class: "grille", x1: marge.g, x2: L - marge.d, y1: y(n), y2: y(n) }),
      svg("text", { x: marge.g - 8, y: y(n) + 4, "text-anchor": "end" }, n));
  }
  const pasX = [1, 2, 5, 10, 20, 30, 60, 120, 300, 600, 1800, 3600, 7200, 14400].find((p) => fin / p <= L / 90) ?? 28800;
  for (let t = 0; t <= fin; t += pasX) {
    racine.append(svg("text", { x: x(t), y: H - 8, "text-anchor": "middle" }, `${t} s`));
  }
  // Épaisseurs décroissantes : les courbes confondues restent visibles l'une sous l'autre.
  for (const [defense, points] of series) {
    const trace = points.slice(1).map(([t, n]) => `H${x(t)}V${y(n)}`).join("");
    racine.append(svg("path", { class: `courbe ${defense}`, d: `M${x(0)} ${y(points[0][1])}${trace}H${x(fin)}` }));
  }

  const repere = svg("line", { class: "reperes", y1: marge.h, y2: H - marge.b, visibility: "hidden" });
  const bulle = creer("div", { classe: "bulle", hidden: true });
  racine.append(repere);
  racine.addEventListener("pointermove", (e) => {
    const cadre = racine.getBoundingClientRect();
    const t = Math.min(fin, Math.max(0, ((e.clientX - cadre.left - marge.g) / (L - marge.g - marge.d)) * fin));
    repere.setAttribute("x1", x(t));
    repere.setAttribute("x2", x(t));
    repere.setAttribute("visibility", "visible");
    const valeurs = series.map(([d, points]) => `${NOMS[d]} : ${points.findLast((p) => p[0] <= t)[1]}`);
    placerBulle(bulle, x(t), L, [`À ${Math.floor(t)} s, fichiers bloqués`, ...valeurs].join("\n"));
  });
  racine.addEventListener("pointerleave", () => { repere.setAttribute("visibility", "hidden"); bulle.hidden = true; });
  $("graphe").replaceChildren(racine, bulle);
}

/* Banc d'essai */

let mesures = null;
const pourcent = (valeur) => `${Math.round(valeur * 100)} %`;
const intervalle = (m) => `${pourcent(m.taux)} (${Math.round(m.bas * 100)} à ${Math.round(m.haut * 100)})`;

async function mesurer(evenement) {
  evenement.preventDefault();
  $("mesurer").disabled = true;
  $("mesurer").textContent = "Mesure en cours…";
  $("erreur-campagne").hidden = true;
  try {
    mesures = await api("/api/campagne", { nombre: Number($("nombre").value), graine: Number($("graine").value) });
    $("resultat-campagne").hidden = false;
    afficherCampagne();
  } catch (erreur) {
    $("erreur-campagne").textContent = erreur.message;
    $("erreur-campagne").hidden = false;
  } finally {
    $("mesurer").disabled = false;
    $("mesurer").textContent = "Mesurer les défenses";
  }
}

const reglage = (d, seuil) => (d === "apprise" ? `risque ${pourcent(seuil)}` : `seuil ${seuil}`);

function afficherCampagne() {
  const { courbes, familles, reglages, modele } = mesures;
  $("bilan").textContent = Object.entries(reglages).map(([d, seuil]) => {
    const point = courbes[d].find((p) => p.seuil === seuil);
    return `${NOMS[d]}, ${reglage(d, seuil)} : ${pourcent(point.detection.taux)} des attaques détectées, ${pourcent(point.fausses_alertes.taux)} de fausses alertes.`;
  }).join(" ");
  $("familles").replaceChildren(...familles.map((f) => ligne(
    f.famille, f.nature === "attaque" ? "100 %" : "0 %", ...Object.keys(reglages).map((d) => intervalle(f[d])),
  )));
  $("poids").replaceChildren(...modele.map(({ variable, poids }) => ligne(
    variable[0].toUpperCase() + variable.slice(1),
    poids.toLocaleString("fr", { maximumFractionDigits: 1, minimumFractionDigits: 1 }),
    Math.abs(poids) < 1 ? "Presque aucun" : poids > 0 ? "Inquiète" : "Rassure",
  )));
  $("seuils").replaceChildren(...Object.entries(courbes).flatMap(([d, points]) => points.map((p) => ligne(
    `${NOMS[d]}, ${reglage(d, p.seuil)}`, pourcent(p.detection.taux), pourcent(p.fausses_alertes.taux), pourcent(p.fichiers_perdus),
  ))));
  tracerCompromis();
}

function tracerCompromis() {
  const { courbes, reglages } = mesures;
  const L = Math.max($("compromis").clientWidth, 260), H = 330, marge = { g: 48, d: 20, h: 30, b: 46 };
  const x = (v) => marge.g + v * (L - marge.g - marge.d);
  const y = (v) => H - marge.b - v * (H - marge.h - marge.b);
  const racine = svg("svg", {
    viewBox: `0 0 ${L} ${H}`, role: "img",
    "aria-label": "Part de fichiers perdus selon la part de fausses alertes, pour chaque seuil. Les valeurs figurent dans le tableau des seuils.",
  });
  for (const v of [0, 0.25, 0.5, 0.75, 1]) {
    racine.append(svg("line", { class: "grille", x1: x(0), x2: x(1), y1: y(v), y2: y(v) }),
      svg("text", { x: x(0) - 8, y: y(v) + 4, "text-anchor": "end" }, `${v * 100} %`),
      svg("text", { x: x(v), y: H - 26, "text-anchor": "middle" }, `${v * 100} %`));
  }
  racine.append(svg("text", { x: 0, y: 14 }, "Fichiers perdus pendant les attaques"),
    svg("text", { x: x(1), y: H - 6, "text-anchor": "end" }, "Activités légitimes coupées à tort"));

  const bulle = creer("div", { classe: "bulle", hidden: true });
  for (const [defense, points] of Object.entries(courbes)) {
    const position = (p) => [x(p.fausses_alertes.taux), y(p.fichiers_perdus)];
    racine.append(svg("path", { class: `courbe ${defense}`, d: `M${points.map((p) => position(p).join(" ")).join("L")}` }));
    for (const p of points) {
      const [cx, cy] = position(p);
      racine.append(svg("circle", { class: `point ${defense}`, cx, cy, r: p.seuil === reglages[defense] ? 7 : 5 }));
      if (p.seuil === reglages[defense]) {
        // L'étiquette de la défense apprise passe sous sa courbe, voisine de celle de la défense avancée.
        racine.append(svg("text", { x: cx + 9, y: defense === "apprise" ? cy + 44 : cy - 10 }, NOMS[defense]));
      }
      const cible = svg("circle", { class: "cible", cx, cy, r: 14 });
      cible.addEventListener("pointerenter", () => placerBulle(bulle, cx, L, [
        `${NOMS[defense]}, ${reglage(defense, p.seuil)}`, `Attaques détectées : ${pourcent(p.detection.taux)}`,
        `Fausses alertes : ${pourcent(p.fausses_alertes.taux)}`, `Fichiers perdus : ${pourcent(p.fichiers_perdus)}`,
      ].join("\n")));
      cible.addEventListener("pointerleave", () => { bulle.hidden = true; });
      racine.append(cible);
    }
  }
  $("compromis").replaceChildren(racine, bulle);
}

/* Techniques ATT&CK */

const TECHNIQUES = {
  "T1204.002": ["User Execution: Malicious File", "La calculatrice sert de façade au déclenchement"],
  "T1555.003": ["Credentials from Web Browsers", "Lecture des identifiants inventés"],
  "T1539": ["Steal Web Session Cookie", "Lecture des cookies inventés"],
  "T1217": ["Browser Information Discovery", "Lecture de l'historique inventé"],
  "T1486": ["Data Encrypted for Impact", "Passage de «\u00a0disponible\u00a0» à «\u00a0bloqué\u00a0», sans chiffrement"],
};

function listerTechniques() {
  const { evenements } = rejeu.rejeux[defense()];
  $("techniques").replaceChildren(...Object.entries(TECHNIQUES).flatMap(([id, [nom, role]]) => {
    const total = evenements.filter((e) => e.technique === id).length;
    return total ? [ligne(id, nom, role, total)] : [];
  }));
  if (!$("techniques").children.length) {
    $("techniques").append(creer("tr", {}, creer("td", { colSpan: 4, textContent: "Aucune : cette activité est légitime." })));
  }
}

/* Audit et exports */

function afficherVerdict(rapport, { liens = true, introduction } = {}) {
  const jugement = rapport.affirmation;
  const correct = rapport.integre && (!jugement || jugement.verdict === "confirmée");
  const bloc = creer("div", { classe: correct ? "ok" : "ko" });
  bloc.append(creer("p", {
    textContent: jugement ? `Affirmation ${jugement.verdict}` : rapport.integre ? "Journal cohérent" : "Journal rejeté",
  }));
  if (introduction) bloc.append(creer("p", { textContent: introduction }));
  if (jugement) bloc.append(creer("p", { textContent: jugement.explication }));
  for (const anomalie of rapport.anomalies.slice(0, 5)) bloc.append(creer("p", { textContent: anomalie }));
  if (rapport.anomalies.length > 5) bloc.append(creer("p", { textContent: `Et ${rapport.anomalies.length - 5} autres anomalies.` }));
  if (rapport.integre) {
    bloc.append(creer("p", { textContent: "Sceau valide : le journal vient bien de ce programme." }));
    const preuves = (titre, ids) => {
      const p = creer("p", {}, `${titre} : `);
      if (!ids.length) p.append("aucun événement");
      for (const id of ids) {
        p.append(liens ? creer("button", { type: "button", classe: "preuve", textContent: id, onclick: () => citer(id) }) : `${id} `);
      }
      return p;
    };
    bloc.append(
      preuves("Changements d'état réels", Object.values(rapport.preuves_blocage).flat()),
      creer("p", { textContent: `Retour à l'état initial : ${rapport.etat_initial_retrouve ? "oui" : "non"}` }),
      preuves("Restaurations effectives", rapport.preuves_restauration),
    );
  }
  $("verdict").replaceChildren(bloc);
}

function citer(id) {
  for (const element of $("journal").children) {
    const vise = element.dataset.id === id;
    element.classList.toggle("cite", vise);
    element.firstChild.open = vise;
    if (vise) element.scrollIntoView({ block: "nearest" });
  }
}

async function essayer(action) {
  afficherErreur();
  try {
    await action();
  } catch (erreur) {
    $("verdict").replaceChildren(creer("div", { classe: "ko" }, creer("p", { textContent: erreur.message })));
  }
}

const journalCourant = () => {
  const { evenements, sceau } = rejeu.rejeux[defense()];
  return { evenements, sceau };
};

async function falsifier(faussaire) {
  const resultat = await api("/api/falsifier", { journal: journalCourant(), faussaire });
  const trompe = resultat.chaine_seule.integre;
  const issue = (rapport) => (rapport.integre ? "Accepté à tort" : "Falsification repérée");
  const controle = (titre, rapport) => {
    const rangee = ligne(titre, issue(rapport), rapport.anomalies[0] ?? "Aucune anomalie visible");
    rangee.children[1].className = rapport.integre ? "faux" : "juste";
    return rangee;
  };
  $("verdict").replaceChildren(creer("div", { classe: "ko" },
    creer("p", { textContent: trompe ? "La chaîne est trompée, le sceau tient" : "La falsification est repérée" }),
    creer("p", { textContent: resultat.explication }),
    creer("table", {}, creer("tbody", {},
      controle("Chaîne d'empreintes seule", resultat.chaine_seule),
      controle("Chaîne et sceau HMAC", resultat.chaine_et_sceau)))));
}

function telecharger(nom, contenu, type) {
  const adresse = URL.createObjectURL(new Blob([contenu], { type }));
  creer("a", { href: adresse, download: nom }).click();
  setTimeout(() => URL.revokeObjectURL(adresse), 1000);
}

const nomExport = (extension) =>
  `journal_${rejeu.scenario.id.replace(/[^\w-]+/g, "_")}_defense_${defense()}.${extension}`;

async function lireJson(champ) {
  const [fichier] = champ.files;
  champ.value = "";
  try {
    return JSON.parse((await fichier.text()).replace(/^\uFEFF/, ""));
  } catch {
    throw new Error(`« ${fichier.name} » n'est pas un fichier JSON valide.`);
  }
}

/* Démarrage */

async function demarrer() {
  preparerCalculatrice();
  $("prediction").replaceChildren(...MESURES.map(([cle, titre]) => {
    const champ = creer("input", { type: "number", min: 0, id: `prevu-${cle}` });
    champ.setAttribute("aria-label", `${titre}, prévu`);
    return creer("tr", {}, creer("th", { scope: "row", textContent: titre }), creer("td", {}, champ),
      creer("td", { id: `obtenu-${cle}` }), creer("td", { id: `ecart-${cle}` }));
  }));

  $("terminer").addEventListener("click", () => terminer?.());
  $("suivant").addEventListener("click", () => suivant?.());
  $("scenario").addEventListener("change", (e) => {
    const choix = catalogue[e.target.selectedIndex];
    choisir(choix.resume, choix.requete);
  });
  for (const radio of document.querySelectorAll('input[name="defense"]')) {
    // Le journal affiché doit toujours correspondre au réglage de défense.
    radio.addEventListener("change", remettreAZero);
  }
  $("ouvrir").addEventListener("change", async (e) => {
    try {
      const scenario = await lireJson(e.target);
      const { scenario: resume } = await api("/api/simuler", { scenario });
      catalogue.push({ resume, requete: { scenario } });
      $("scenario").append(new Option(`${resume.titre} (importé)`));
      $("scenario").selectedIndex = catalogue.length - 1;
      choisir(resume, { scenario });
    } catch (erreur) {
      afficherErreur(erreur.message);
    }
  });
  $("audit").addEventListener("submit", (e) => {
    e.preventDefault();
    essayer(async () => afficherVerdict(await api("/api/auditer", {
      journal: journalCourant(), affirmation: Number($("affirmation").value),
    })));
  });
  window.addEventListener("resize", () => { if (!$("analyse").hidden) tracer(); if (mesures) tracerCompromis(); });
  for (const bouton of document.querySelectorAll(".faussaire")) {
    bouton.addEventListener("click", () => essayer(() => falsifier(bouton.dataset.faussaire)));
  }
  $("campagne").addEventListener("submit", mesurer);
  $("ouvrir-journal").addEventListener("change", (e) => essayer(async () => {
    const nom = e.target.files[0].name;
    afficherVerdict(await api("/api/auditer", { journal: await lireJson(e.target) }), {
      liens: false, introduction: `Fichier audité : ${nom}`,
    });
  }));
  $("export-json").addEventListener("click", () =>
    telecharger(nomExport("json"), JSON.stringify(journalCourant(), null, 2), "application/json"));
  $("export-csv").addEventListener("click", () => essayer(async () => {
    const { csv } = await api("/api/csv", { evenements: rejeu.rejeux[defense()].evenements });
    telecharger(nomExport("csv"), `\uFEFF${csv}`, "text/csv");
  }));

  try {
    catalogue = (await api("/api/scenarios")).map((resume) => ({ resume, requete: { id: resume.id } }));
    $("scenario").replaceChildren(...catalogue.map(({ resume }) => new Option(resume.titre)));
    choisir(catalogue[0].resume, catalogue[0].requete);
  } catch (erreur) {
    afficherErreur(erreur.message);
  }
}

demarrer();
