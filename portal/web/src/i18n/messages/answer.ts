// The words of the answer area in English and French (web.md 4.4). `fr` has the type of `en`, so
// the type check fails when a French entry is missing. Functions take the values they show.
//
// Only the application's own words are here: the answer text, fact statements and values, entity
// names, column names, ids and the server's routing reasons are shown as sent.

import { NODE_LOOKS, type NodeKind } from "../../theme/palette";

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;
const pluralFr = (n: number, one: string, many: string) => `${n} ${n <= 1 ? one : many}`;

type StopReason = "budget" | "node_cap" | null;

/** The kinds of node by their English names (palette.ts), the single source of the English words. */
const KINDS_EN = Object.fromEntries(Object.entries(NODE_LOOKS).map(([kind, look]) => [kind, look.label])) as Record<
  NodeKind,
  string
>;

/** "EU cell" as the server writes where a model ran -> "la cellule EU"; anything else as sent. */
function ranInFr(ranIn: string | null): string {
  if (ranIn === null) return "la cellule";
  const m = /^(\S+) cell$/.exec(ranIn);
  return m ? `la cellule ${m[1]}` : ranIn;
}

export const en = {
  text: {
    notBacked: "not backed by a cited fact",
    marker: (n: number) => `Fact ${n}`,
  },
  view: {
    tabs: { Facts: "Facts", Graph: "Graph", Time: "Time", Withheld: "Withheld", Receipt: "Receipt" },
    evidence: "Evidence",
    answer: "Answer",
    verified: "Evidence verified",
    incomplete: (n: number) => `Evidence incomplete: ${n} item(s) could not be checked and were left out`,
    countFacts: (n: number) => plural(n, "fact", "facts"),
    countDrawn: (n: number) => plural(n, "thing drawn", "things drawn"),
    countOutside: (n: number) => plural(n, "item outside your view", "items outside your view"),
    trueAsOf: (date: string) => `True as of ${date}`,
    asKnownOn: (date: string) => `As known on ${date}`,
  },
  facts: {
    none: "No facts were used for this answer.",
    columns: {
      marker: "#",
      statement: "Statement",
      values: "Values",
      source: "Source",
      valid: "Valid",
      knownAt: "Known at",
      quality: "Quality",
      freshness: "Freshness",
      marks: "Marks",
    },
    totalFrom: (cell: string) => ` total from the ${cell} cell`,
    owner: (owner: string) => `(owner ${owner})`,
    validRange: (from: string, to: string) => `${from} to ${to}`,
    now: "now",
    fresh: "fresh",
    stale: "stale",
    marks: {
      verified: "verified",
      live: "live",
      synthetic: "synthetic",
      derived: "derived",
      "model-derived": "model-derived",
      plan: "plan",
    },
    planNotice: "Built for this question, not a reviewed query.",
    planDetail:
      "The agent's model wrote a query plan in the words of this view; the platform checked it, ran it read-only and wrote every statement.",
    planShow: "The plan",
    stopped: (reason: StopReason, steps: number) =>
      `stopped at ${reason === "node_cap" ? "the node cap" : "the budget"}, ${plural(steps, "step", "steps")} reached`,
  },
  graph: {
    kinds: KINDS_EN,
    nothingToDraw: "None of the cited facts names an entity, so there is nothing to draw.",
    nothingChosen: "Choose a thing in the picture, or in the list above, to see it here.",
    pictureHint:
      "Only entities named by the cited facts are drawn. Click a node to see it here; drag to move, scroll to zoom.",
    askAboutQuestion: (label: string) => `What do you know about ${label}?`,
    derivedNote: "Derived: computed at question time from the links of this view.",
    modelDerivedNote: "Model-derived: a similarity of graph embeddings; it says where things sit, not why.",
    notComplete: (stopped: string) => `Not complete: ${stopped}.`,
    marksLabel: "Marks of this picture",
    legend: "Legend",
    id: "Id",
    citedInFact: "Cited in fact",
    linkOf: (label: string) => `${label} of`,
    source: "Source",
    showInFacts: "Show in Facts",
    askAbout: (agent: string) => `Ask the ${agent} about it`,
    selectedNode: "Selected node",
    thingShown: "Thing shown here",
    noneChosen: "None chosen",
    drawing: "Drawing the picture...",
    couldNotDraw: "The picture could not be drawn. The list below says the same.",
    picture: (things: number, links: number) =>
      `Picture of the cited facts: ${things} things and ${links} links. Drag to move, scroll to zoom.`,
    asList: "The picture as a list",
    /** React Flow's own labels (its zoom buttons); null: React Flow's English. */
    flowLabels: null as Record<string, string> | null,
  },
  receipt: {
    hostedModel: (name: string) => `Hosted model ${name}, ran outside the cell`,
    localModel: (name: string, ranIn: string | null) => `Local model ${name}, ran in the ${ranIn ?? "cell"}`,
    unnamed: "unnamed",
    auditRef: "Audit reference",
    model: "Model",
    planMode: "Plan mode",
    operations: "Operations",
    templateVersion: (version: string) => `, template version ${version}`,
    none: "none",
    versions: { contract: "Contract", ontology: "Ontology", mapping: "Mapping", policy: "Policy", release: "Release" },
    builds: "Builds",
  },
  time: {
    pair: (asOf: string, knownAt: string) => `True as of ${asOf}, as known on ${knownAt}`,
    built: (at: string) => `View built ${at}`,
    age: (duration: string) => `${duration} old`,
    accepts: (duration: string) => `; this agent accepts views up to ${duration} old`,
    noPair: "No time pair was reported for this answer.",
    live: "Includes live values",
  },
  withheld: {
    none: "Nothing was reported as withheld for this answer.",
  },
  actions: {
    feedback: "Feedback",
    helpful: "Helpful",
    notHelpful: "Not helpful",
    whyNot: "Why was it not helpful?",
    reasons: {
      wrong: "Wrong",
      stale: "Out of date",
      missing_source: "A source is missing",
      should_not_see: "I should not be able to see this",
    },
    thanks: "Thank you for your feedback.",
    thanksIncident: "Thank you. Compliance has been told.",
    pin: "Pin",
    unpin: "Unpin",
  },
  turn: {
    status: {
      received: "Being answered",
      running: "Being answered",
      filing: "Being answered",
      answered: "Answered",
      refused: "Refused",
      failed: "Failed",
      cancelled: "Cancelled",
      interrupted: "Interrupted",
      not_recorded: "Not recorded",
    } as Record<string, string>,
    restrictedSince: "This answer relied on information that has since been restricted. Ask again.",
    erased: "The text of this answer has been erased. The record that it existed remains.",
    noLongerEntitled: "You no longer hold this working context. The answer cannot be opened.",
    noReceipt: "This answer has no receipt, so it is not shown.",
    connectionLost: "The connection was lost",
    change: "change",
    askInstead: (agent: string) => `Ask the ${agent} instead`,
    onItsWay: "Your question is on its way",
    sending: "Sending your question...",
    cancel: "Cancel",
    reload: "Reload answer",
    opening: "Opening the answer...",
    beingAnswered: "Being answered...",
  },
};

export const fr: typeof en = {
  text: {
    notBacked: "non étayée par un fait cité",
    marker: (n: number) => `Fait ${n}`,
  },
  view: {
    tabs: { Facts: "Faits", Graph: "Graphe", Time: "Temps", Withheld: "Masqué", Receipt: "Reçu" },
    evidence: "Éléments de preuve",
    answer: "Réponse",
    verified: "Éléments de preuve vérifiés",
    incomplete: (n: number) =>
      `Éléments de preuve incomplets : ${pluralFr(n, "élément n'a pas pu être vérifié et a été écarté", "éléments n'ont pas pu être vérifiés et ont été écartés")}`,
    countFacts: (n: number) => pluralFr(n, "fait", "faits"),
    countDrawn: (n: number) => pluralFr(n, "élément dessiné", "éléments dessinés"),
    countOutside: (n: number) => pluralFr(n, "élément hors de votre vue", "éléments hors de votre vue"),
    trueAsOf: (date: string) => `Vrai au ${date}`,
    asKnownOn: (date: string) => `Connu au ${date}`,
  },
  facts: {
    none: "Aucun fait n'a servi à cette réponse.",
    columns: {
      marker: "n°",
      statement: "Énoncé",
      values: "Valeurs",
      source: "Source",
      valid: "Validité",
      knownAt: "Connu le",
      quality: "Qualité",
      freshness: "Fraîcheur",
      marks: "Marques",
    },
    totalFrom: (cell: string) => ` total de la cellule ${cell}`,
    owner: (owner: string) => `(propriétaire ${owner})`,
    validRange: (from: string, to: string) => `du ${from} à ${to}`,
    now: "aujourd'hui",
    fresh: "à jour",
    stale: "périmé",
    marks: {
      verified: "vérifié",
      live: "en direct",
      synthetic: "synthétique",
      derived: "dérivé",
      "model-derived": "dérivé d'un modèle",
      plan: "plan",
    },
    planNotice: "Construit pour cette question, pas une requête revue.",
    planDetail:
      "Le modèle de l'agent a écrit un plan de requête dans les termes de cette vue ; la plateforme l'a vérifié, exécuté en lecture seule et a rédigé chaque énoncé.",
    planShow: "Le plan",
    stopped: (reason: StopReason, steps: number) =>
      `arrêté ${reason === "node_cap" ? "au plafond de nœuds" : "au budget"}, ${pluralFr(steps, "étape atteinte", "étapes atteintes")}`,
  },
  graph: {
    kinds: {
      mandate: "Mandat",
      portfolio: "Portefeuille",
      fund: "Fonds",
      holding: "Position",
      instrument: "Instrument",
      issuer: "Émetteur",
      factor: "Facteur",
      benchmark: "Indice de référence ou macro",
      client: "Client",
      person: "Personne",
      regulation: "Règle ou lieu",
      esg: "ESG",
      event: "Événement",
      other: "Autre",
    },
    nothingToDraw: "Aucun des faits cités ne nomme une entité : il n'y a rien à dessiner.",
    nothingChosen: "Choisissez un élément dans l'image, ou dans la liste ci-dessus, pour le voir ici.",
    pictureHint:
      "Seules les entités nommées par les faits cités sont dessinées. Cliquez sur un nœud pour le voir ici ; " +
      "faites glisser pour déplacer, défilez pour zoomer.",
    // Sent to the agent as a question: kept in English, the language agents and routing work in (web.md 4.4).
    askAboutQuestion: (label: string) => `What do you know about ${label}?`,
    derivedNote: "Dérivé : calculé au moment de la question à partir des liens de cette vue.",
    modelDerivedNote:
      "Dérivé d'un modèle : une similarité de plongements de graphe ; elle indique où se situent les éléments, pas pourquoi.",
    notComplete: (stopped: string) => `Incomplet : ${stopped}.`,
    marksLabel: "Marques de cette image",
    legend: "Légende",
    id: "Identifiant",
    citedInFact: "Cité dans le fait",
    linkOf: (label: string) => `${label} de`,
    source: "Source",
    showInFacts: "Voir dans Faits",
    askAbout: (agent: string) => `Interroger ${agent} à ce sujet`,
    selectedNode: "Nœud choisi",
    thingShown: "Élément affiché ici",
    noneChosen: "Aucun",
    drawing: "Dessin de l'image...",
    couldNotDraw: "L'image n'a pas pu être dessinée. La liste ci-dessous dit la même chose.",
    picture: (things: number, links: number) =>
      `Image des faits cités : ${pluralFr(things, "élément", "éléments")} et ${pluralFr(links, "lien", "liens")}. ` +
      "Faites glisser pour déplacer, défilez pour zoomer.",
    asList: "L'image sous forme de liste",
    flowLabels: {
      "controls.ariaLabel": "Commandes du graphe",
      "controls.zoomIn.ariaLabel": "Zoom avant",
      "controls.zoomOut.ariaLabel": "Zoom arrière",
      "controls.fitView.ariaLabel": "Ajuster à la vue",
      "controls.interactive.ariaLabel": "Activer ou désactiver l'interaction",
    },
  },
  receipt: {
    hostedModel: (name: string) => `Modèle hébergé ${name}, exécuté hors de la cellule`,
    localModel: (name: string, ranIn: string | null) => `Modèle local ${name}, exécuté dans ${ranInFr(ranIn)}`,
    unnamed: "sans nom",
    auditRef: "Référence d'audit",
    model: "Modèle",
    planMode: "Mode de plan",
    operations: "Opérations",
    templateVersion: (version: string) => `, version du modèle de requête ${version}`,
    none: "aucune",
    versions: { contract: "Contrat", ontology: "Ontologie", mapping: "Correspondance", policy: "Politique", release: "Version publiée" },
    builds: "Constructions",
  },
  time: {
    pair: (asOf: string, knownAt: string) => `Vrai au ${asOf}, connu au ${knownAt}`,
    built: (at: string) => `Vue construite le ${at}`,
    age: (duration: string) => `âge : ${duration}`,
    accepts: (duration: string) => ` ; cet agent accepte des vues jusqu'à ${duration}`,
    noPair: "Aucune paire de dates n'a été indiquée pour cette réponse.",
    live: "Comprend des valeurs en direct",
  },
  withheld: {
    none: "Rien n'a été signalé comme masqué pour cette réponse.",
  },
  actions: {
    feedback: "Votre avis",
    helpful: "Utile",
    notHelpful: "Pas utile",
    whyNot: "Pourquoi n'était-ce pas utile ?",
    reasons: {
      wrong: "Erronée",
      stale: "Pas à jour",
      missing_source: "Il manque une source",
      should_not_see: "Je ne devrais pas pouvoir voir ceci",
    },
    thanks: "Merci pour votre avis.",
    thanksIncident: "Merci. La conformité a été prévenue.",
    pin: "Épingler",
    unpin: "Désépingler",
  },
  turn: {
    status: {
      received: "Réponse en cours",
      running: "Réponse en cours",
      filing: "Réponse en cours",
      answered: "Répondue",
      refused: "Refusée",
      failed: "Échec",
      cancelled: "Annulée",
      interrupted: "Interrompue",
      not_recorded: "Non enregistrée",
    },
    restrictedSince:
      "Cette réponse s'appuyait sur des informations restreintes depuis. Posez à nouveau la question.",
    erased: "Le texte de cette réponse a été effacé. La trace de son existence demeure.",
    noLongerEntitled: "Vous ne détenez plus ce contexte de travail. La réponse ne peut pas être ouverte.",
    noReceipt: "Cette réponse n'a pas de reçu : elle n'est donc pas affichée.",
    connectionLost: "La connexion a été perdue",
    change: "changer",
    askInstead: (agent: string) => `Interroger ${agent} à la place`,
    onItsWay: "Votre question est en route",
    sending: "Envoi de votre question...",
    cancel: "Annuler",
    reload: "Recharger la réponse",
    opening: "Ouverture de la réponse...",
    beingAnswered: "Réponse en cours...",
  },
};
