// The words of the screens area in English and French (web.md 4.4): the main screens (Ask,
// Conversation, Follow-up, History, Library, Help, the context picker), the shared components and
// the fixed texts of src/text and src/lib (refusals of web.md 6, model route lines of web.md 7,
// progress lines of 5.4, the Withheld sentences of 5.5, the time chip of 5.3). The English entries
// are the contract's words, word for word; the French ones say the same, with nothing softened.
// `fr` has the type of `en`, so the type check fails when a French entry is missing. Functions
// take the values they show.

// Sentences shared by several refusal codes.
const BUILD_PLACES_EN = "All places for views on request are in use. Try again later.";
const NOT_CHECKED_TOTAL_EN = "The total from the other cell could not be checked, so it is not shown.";
const PLATFORM_PART_EN = "A part of the platform cannot be reached. Nothing was done without its check.";
const PORTAL_TO_PLATFORM_EN = "The portal cannot reach the platform right now.";
const NOT_UNDERSTOOD_EN = "The request was not understood. Check what you entered.";

const BUILD_PLACES_FR = "Toutes les places pour les vues à la demande sont occupées. Réessayez plus tard.";
const NOT_CHECKED_TOTAL_FR = "Le total de l'autre cellule n'a pas pu être vérifié, il n'est donc pas affiché.";
const PLATFORM_PART_FR = "Une partie de la plateforme est injoignable. Rien n'a été fait sans sa vérification.";
const PORTAL_TO_PLATFORM_FR = "Le portail ne peut pas joindre la plateforme pour le moment.";
const NOT_UNDERSTOOD_FR = "La demande n'a pas été comprise. Vérifiez ce que vous avez saisi.";

export const en = {
  refusals: {
    /** One sentence per code (web.md 6); src/text/refusals.ts gives each its action. */
    sentences: {
      not_entitled: "You are not entitled to work in this context.",
      policy_denied: "Your role does not allow this agent to be used for this purpose here.",
      no_agent_for_context: "No agent you may use has a view for this context.",
      no_build_for_time_pair: "No view exists for that date.",
      build_too_stale: "The view is too old for this agent. It is rebuilt on the next refresh.",
      build_unavailable: "The view cannot be read at the moment.",
      build_failed: "The view for that date could not be built.",
      no_free_slot: BUILD_PLACES_EN,
      queue_cap_reached: BUILD_PLACES_EN,
      row_cap_exceeded: "A view for that date would be larger than this installation allows.",
      no_model_permitted:
        "No language model is permitted for this data in this cell, or the permitted one is not running.",
      model_route_not_shown:
        "The model that would answer has changed since this screen was loaded. Check the line above the Send button and send again.",
      live_db_unavailable: "The live price feed cannot be read right now.",
      build_not_ready: "The view for that date is still being built. Ask again in a few minutes.",
      time_pair_not_allowed: "A view cannot be built for that pair of dates.",
      too_many_turns: "You already have two questions being answered. Wait for one to finish.",
      turn_not_answered: "Only an answered question can be rated.",
      transcript_too_large:
        "This question needs more data than the model can read at once. Ask a narrower question.",
      live_needs_latest: "Live values exist only for the latest view, not for an earlier date.",
      conversation_pinned:
        "A conversation keeps its context, agent and date. Start a new question to change them.",
      turn_in_progress: "The previous question in this conversation is still being answered.",
      xregion_broker_unavailable:
        "Totals from the other cell cannot be fetched right now. Ask again without them, or try later.",
      xregion_remote_invalid: NOT_CHECKED_TOTAL_EN,
      xregion_leg_unknown: NOT_CHECKED_TOTAL_EN,
      aggregate_only: "Only totals can be asked across cells.",
      xregion_budget_exhausted: "You have reached today's limit of questions across regions.",
      answer_not_recorded: "The answer could not be recorded, so it is not shown. Ask again.",
      run_interrupted: "The service restarted while answering. Ask again.",
      run_failed: "The answer could not be produced.",
      model_refused: "The language model declined to answer this question.",
      no_approved_query: "This agent has no approved query for this kind of question, so nothing was looked up.",
      oversight_session_required: "This is for the compliance function only.",
      oversight_service_unavailable: "The steward and oversight screens cannot be reached right now.",
      cancelled: "You cancelled this question.",
      fresh_sign_in_required: "This action needs a fresh sign-in.",
      validation_failed: NOT_UNDERSTOOD_EN,
      not_found: "This does not exist, or it is not yours.",
      audit_unavailable: "The audit record cannot be written right now, so nothing was done.",
      policy_unavailable: PLATFORM_PART_EN,
      session_state_unavailable: PLATFORM_PART_EN,
      identity_unavailable: "The sign-in service cannot be reached.",
      ask_service_unavailable: PORTAL_TO_PLATFORM_EN,
      portal_db_unavailable: PORTAL_TO_PLATFORM_EN,
      portal_unavailable: PORTAL_TO_PLATFORM_EN,
      // Codes of portal.md that web.md, section 6 gives no sentence (a contract gap of TESTPLAN.md).
      unauthenticated: "You are not signed in, or your session has ended. Sign in again.",
      csrf_failed: "The page's security check did not pass. Reload the page and try again.",
      method_not_allowed: NOT_UNDERSTOOD_EN,
      payload_too_large: "The request is too large.",
      internal_error: "Something went wrong in the portal.",
      not_implemented: "This part of the portal is not available in this build.",
      turn_finished: "This question has already finished, so it cannot be cancelled.",
      stream_interrupted: "The connection was interrupted. Reconnecting.",
    },
    /** A code the table does not know: its message, then the code (W21). */
    unknown: (message: string, code: string) => (message ? `${message} (code: ${code})` : `(code: ${code})`),
    actions: {
      choose_context: "Choose another context",
      build_one: "Build one (takes minutes)",
      try_again: "Try again",
      ask_again: "Ask again",
      new_question: "New question",
      sign_in_again: "Sign in again",
      sign_in: "Sign in",
    },
    titles: {
      access: "Not allowed here",
      unavailable: "Not available right now",
      view: "No view for this",
      request: "Check the question",
      stopped: "No answer this time",
      cancelled: "You stopped this question",
      signIn: "Sign-in needed",
      other: "This could not be done",
    },
    reference: "Reference:",
  },
  modelRoute: {
    localLlama: (region: string) =>
      `Your question will be answered by the local model, inside the ${region} cell. Nothing leaves the cell.`,
    localStub: (region: string) =>
      `Your question will be answered by the built-in stand-in model, inside the ${region} cell. No real language model is running.`,
    hosted: () =>
      "Your question and the public facts used will be sent to the hosted model, outside this cell. This context holds only public, global data.",
    both: (region: string) =>
      `Depending on the agent chosen, your question goes to the local model inside the ${region} cell or to the hosted model outside it. Choose an agent to know before sending.`,
    none: () => "No language model is permitted for this data here. A question would be refused.",
  },
  status: {
    checkingAccess: "Checking your access...",
    accessConfirmed: (label: string | null) => `Access confirmed for ${label ?? "this context"}.`,
    building: (state: string) => `Building a view for that date: ${state}. This takes minutes.`,
    buildStates: { queued: "queued", building: "building", testing: "testing", ready: "ready" },
    readingView: (builtAt: string) => `Reading the view built on ${builtAt}.`,
    lookingUp: (what: string | null) => `Looking up: ${what ?? "an approved operation"}`,
    writingAnswer: (hosted: boolean) => `Writing the answer with the ${hosted ? "hosted" : "local"} model...`,
    filingAnswer: "Checking the evidence and recording the answer...",
    routeChip: (displayName: string, chosen: boolean) =>
      `${displayName} - ${chosen ? "chosen by you" : "chosen automatically"}`,
    routeReasons: {
      role_default: "It is the usual agent for your role in this context.",
      similarity: "It is the closest match to your question.",
      rule: "A routing rule chose it.",
      chosen: "You chose it.",
      other: "The platform chose it.",
    },
  },
  withheld: {
    outsideView: (count: number) => {
      if (count <= 0) return "Nothing in this area is outside your view.";
      const lead = count === 1 ? "1 item is outside your view. It sits" : `${count} items are outside your view. They sit`;
      return `${lead} behind information barriers you are not on the inside of. This number describes the whole view, not this answer.`;
    },
    standingNotice:
      "Restrictions in this cell have changed since this view was built. Some results may be unavailable until the next build.",
    sourceLeftOut: (dataProduct: string) =>
      `${dataProduct} is not part of this view: it does not record when its data became known, so it cannot be shown for an earlier date.`,
  },
  time: {
    label: "Time",
    latest: "Latest",
    chooseDates: "Choose dates",
    trueAsOf: "True as of",
    asKnownOn: "As known on",
    inWords: (asOf: string, knownOn: string) => `True as of ${asOf}, as known on ${knownOn}`,
    enterBoth: "Enter both dates.",
    future: "A date cannot be in the future.",
    order: "\"True as of\" cannot be after \"As known on\".",
  },
  common: {
    send: "Send",
    sending: "Sending...",
    loading: "Loading...",
    loadingContexts: "Loading your working contexts...",
    yourQuestion: "Your question",
  },
  ask: {
    heading: "Ask",
    automatic: "Automatic",
    automaticDescription:
      "The platform reads your question and hands it to the agent of your role that fits it best.",
    agents: "Agents",
    agent: "Agent",
    chosenAgent: "Chosen agent",
    letPlatformChoose: "Let the platform choose the agent",
    askThe: (name: string) => `Ask the ${name}`,
    reads: "Reads",
    suggested: "Suggested questions",
    recent: "Recent with this agent",
    recentEmpty: "No conversation with this agent here yet.",
    seeEvery: "See every conversation",
    howAnswersWork: "How answers work",
    howAnswersWorkText:
      "Each answer lists its facts, draws them as a graph, says what was left out of your view and ends with a receipt you can check.",
  },
  conversation: {
    opening: "Opening the conversation...",
    crumbAsk: "Ask",
    crumb: "Conversation",
    context: (id: string) => `Context ${id}`,
    folded: (seq: number, status: string) => `Question ${seq} - ${status}`,
    noQuestion: "This conversation has no question yet.",
    elsewhere: "Ask in another context or for another date",
  },
  followUp: {
    form: "Follow-up question",
    label: "Ask a follow-up question",
    placeholder: "Ask a follow-up",
    busy: "You can ask a follow-up question when the answer above is finished.",
  },
  history: {
    title: "History",
    note: "Titles are made by the platform from the agent, the context and the date. Opening a conversation checks your access again.",
    context: "Context",
    allContexts: "All contexts",
    showArchived: "Show archived",
    loading: "Loading your conversations...",
    empty: "You have no conversations here yet.",
    emptyArchived: "You have no archived conversations.",
    lastQuestion: (date: string) => `last question ${date}`,
    turns: (n: number) => (n === 1 ? "1 question" : `${n} questions`),
    archive: "Archive",
    restore: "Restore",
  },
  library: {
    title: "Library",
    note: "Pins are private. Opening a pinned answer checks your access again.",
    loading: "Loading your pinned answers...",
    empty: "You have pinned no answer yet. Use \"Pin\" under an answer to keep it here.",
    pinned: (date: string) => `pinned ${date}`,
    unpin: "Unpin",
  },
  contexts: {
    title: "Where are you working?",
    lead: "Choose a working context. Every question is checked against it.",
    none: (region: string) =>
      `You have no working context in the ${region} cell. Your entitlements are managed in the sign-in service.`,
    lastUsed: "last used",
    region: (region: string) => `Region ${region} - `,
    agents: "Agents: ",
  },
  notFound: {
    title: "There is no such page",
    text: "The address does not name a screen of this portal.",
    goToAsk: "Go to Ask",
  },
  help: {
    title: "How to read an answer",
    lead: "What each part of an answer means, and why a question can be refused.",
    items: [
      {
        title: "True as of, and as known on",
        text:
          "Every answer is read from a view of the data for two dates. \"True as of\" is the business date the facts " +
          "describe. \"As known on\" is the date of the knowledge used: what had been recorded by then. Walls and " +
          "restrictions in a view of an earlier date are today's.",
      },
      {
        title: "Verified",
        text:
          "A fact marked \"verified\" came from the platform with a signature that was checked. A sentence of the answer " +
          "that no verified fact backs is shaded \"not backed by a cited fact\".",
      },
      {
        title: "Withheld",
        text:
          "Some items sit behind information barriers you are not on the inside of. You see how many items of the whole " +
          "view are outside your view, never what they are, and never a number for one answer.",
      },
      {
        title: "Live",
        text: "A value labelled \"live\" is the latest price from the feed, not a value of the view.",
      },
      {
        title: "Which model answered, and where",
        text:
          "Before you send a question, the line above the Send button says which language model would answer: the local " +
          "model inside this cell, or the hosted model outside it. The Receipt tab says which model did answer.",
      },
      {
        title: "Working context",
        text:
          "A working context is the place you work in, for example one mandate. You choose it first; the platform " +
          "confirms on every question that you may hold it.",
      },
      {
        title: "Why a question can be refused",
        text:
          "A question is refused when you may not use the context or the agent, when no view exists for the dates you " +
          "chose, when no language model is permitted for the data, or when a part of the platform cannot check it. The " +
          "refusal says why in one sentence and gives a reference you can quote.",
      },
      {
        title: "Old answers, follow-up questions and feedback",
        text:
          "History lists your conversations by a title the platform makes from the agent, the context and the date. " +
          "Opening an old answer checks your access again under today's rules: if information it relied on has since " +
          "been restricted, only the question is shown, and if you no longer hold the context, the answer does not open. " +
          "A follow-up question keeps the conversation's context, agent and dates. Feedback is a rating and a reason " +
          "from a list; nothing you type is kept.",
      },
    ],
  },
  copy: {
    copy: "Copy",
    copied: "Copied",
    copyValue: (value: string) => `Copy ${value}`,
  },
  errorBoundary: {
    text: "Something went wrong on this screen",
    reload: "Reload",
  },
};

export const fr: typeof en = {
  refusals: {
    sentences: {
      not_entitled: "Vous n'êtes pas habilité à travailler dans ce contexte.",
      policy_denied: "Votre rôle ne permet pas d'utiliser cet agent à cette fin ici.",
      no_agent_for_context: "Aucun agent que vous pouvez utiliser n'a de vue pour ce contexte.",
      no_build_for_time_pair: "Aucune vue n'existe pour cette date.",
      build_too_stale: "La vue est trop ancienne pour cet agent. Elle est reconstruite au prochain rafraîchissement.",
      build_unavailable: "La vue ne peut pas être lue pour le moment.",
      build_failed: "La vue pour cette date n'a pas pu être construite.",
      no_free_slot: BUILD_PLACES_FR,
      queue_cap_reached: BUILD_PLACES_FR,
      row_cap_exceeded: "Une vue pour cette date dépasserait la taille que cette installation autorise.",
      no_model_permitted:
        "Aucun modèle de langage n'est autorisé pour ces données dans cette cellule, ou le modèle autorisé ne fonctionne pas.",
      model_route_not_shown:
        "Le modèle qui répondrait a changé depuis le chargement de cet écran. Vérifiez la ligne au-dessus du bouton Envoyer et envoyez à nouveau.",
      live_db_unavailable: "Le flux de prix en direct ne peut pas être lu pour le moment.",
      build_not_ready: "La vue pour cette date est encore en construction. Reposez la question dans quelques minutes.",
      time_pair_not_allowed: "Aucune vue ne peut être construite pour cette paire de dates.",
      too_many_turns: "Deux de vos questions sont déjà en cours de réponse. Attendez que l'une d'elles se termine.",
      turn_not_answered: "Seule une question qui a reçu une réponse peut être évaluée.",
      transcript_too_large:
        "Cette question demande plus de données que le modèle ne peut en lire en une fois. Posez une question plus précise.",
      live_needs_latest: "Les valeurs en direct n'existent que pour la vue la plus récente, pas pour une date antérieure.",
      conversation_pinned:
        "Une conversation conserve son contexte, son agent et sa date. Posez une nouvelle question pour les changer.",
      turn_in_progress: "La question précédente de cette conversation est encore en cours de réponse.",
      xregion_broker_unavailable:
        "Les totaux de l'autre cellule ne peuvent pas être obtenus pour le moment. Reposez la question sans eux, ou réessayez plus tard.",
      xregion_remote_invalid: NOT_CHECKED_TOTAL_FR,
      xregion_leg_unknown: NOT_CHECKED_TOTAL_FR,
      aggregate_only: "Seuls des totaux peuvent être demandés d'une cellule à l'autre.",
      xregion_budget_exhausted: "Vous avez atteint la limite du jour pour les questions entre régions.",
      answer_not_recorded: "La réponse n'a pas pu être enregistrée, elle n'est donc pas affichée. Reposez la question.",
      run_interrupted: "Le service a redémarré pendant la réponse. Reposez la question.",
      run_failed: "La réponse n'a pas pu être produite.",
      model_refused: "Le modèle de langage a refusé de répondre à cette question.",
      no_approved_query:
        "Cet agent n'a pas de requête approuvée pour ce type de question, rien n'a donc été recherché.",
      oversight_session_required: "Ceci est réservé à la fonction conformité.",
      oversight_service_unavailable: "Les écrans steward et supervision sont injoignables pour le moment.",
      cancelled: "Vous avez annulé cette question.",
      fresh_sign_in_required: "Cette action demande une nouvelle connexion.",
      validation_failed: NOT_UNDERSTOOD_FR,
      not_found: "Ceci n'existe pas, ou ne vous appartient pas.",
      audit_unavailable: "L'enregistrement d'audit ne peut pas être écrit pour le moment, rien n'a donc été fait.",
      policy_unavailable: PLATFORM_PART_FR,
      session_state_unavailable: PLATFORM_PART_FR,
      identity_unavailable: "Le service de connexion est injoignable.",
      ask_service_unavailable: PORTAL_TO_PLATFORM_FR,
      portal_db_unavailable: PORTAL_TO_PLATFORM_FR,
      portal_unavailable: PORTAL_TO_PLATFORM_FR,
      unauthenticated: "Vous n'êtes pas connecté, ou votre session a pris fin. Reconnectez-vous.",
      csrf_failed: "Le contrôle de sécurité de la page a échoué. Rechargez la page et réessayez.",
      method_not_allowed: NOT_UNDERSTOOD_FR,
      payload_too_large: "La demande est trop volumineuse.",
      internal_error: "Une erreur s'est produite dans le portail.",
      not_implemented: "Cette partie du portail n'est pas disponible dans cette version.",
      turn_finished: "Cette question est déjà terminée, elle ne peut donc pas être annulée.",
      stream_interrupted: "La connexion a été interrompue. Reconnexion en cours.",
    },
    unknown: (message: string, code: string) => (message ? `${message} (code : ${code})` : `(code : ${code})`),
    actions: {
      choose_context: "Choisir un autre contexte",
      build_one: "En construire une (quelques minutes)",
      try_again: "Réessayer",
      ask_again: "Reposer la question",
      new_question: "Nouvelle question",
      sign_in_again: "Se reconnecter",
      sign_in: "Se connecter",
    },
    titles: {
      access: "Non autorisé ici",
      unavailable: "Indisponible pour le moment",
      view: "Aucune vue pour cela",
      request: "Vérifiez la question",
      stopped: "Pas de réponse cette fois",
      cancelled: "Vous avez arrêté cette question",
      signIn: "Connexion nécessaire",
      other: "Cela n'a pas pu être fait",
    },
    reference: "Référence :",
  },
  modelRoute: {
    localLlama: (region: string) =>
      `Votre question recevra une réponse du modèle local, dans la cellule ${region}. Rien ne sort de la cellule.`,
    localStub: (region: string) =>
      `Votre question recevra une réponse du modèle de substitution intégré, dans la cellule ${region}. Aucun vrai modèle de langage ne fonctionne.`,
    hosted: () =>
      "Votre question et les faits publics utilisés seront envoyés au modèle hébergé, hors de cette cellule. Ce contexte ne contient que des données publiques et mondiales.",
    both: (region: string) =>
      `Selon l'agent choisi, votre question est envoyée au modèle local dans la cellule ${region} ou au modèle hébergé hors de celle-ci. Choisissez un agent pour le savoir avant l'envoi.`,
    none: () => "Aucun modèle de langage n'est autorisé ici pour ces données. Une question serait refusée.",
  },
  status: {
    checkingAccess: "Vérification de vos accès...",
    accessConfirmed: (label: string | null) => `Accès confirmé pour ${label ?? "ce contexte"}.`,
    building: (state: string) => `Construction d'une vue pour cette date : ${state}. Cela prend quelques minutes.`,
    buildStates: { queued: "en file d'attente", building: "en cours", testing: "en test", ready: "prête" },
    readingView: (builtAt: string) => `Lecture de la vue construite le ${builtAt}.`,
    lookingUp: (what: string | null) => `Recherche : ${what ?? "une opération approuvée"}`,
    writingAnswer: (hosted: boolean) => `Rédaction de la réponse avec le modèle ${hosted ? "hébergé" : "local"}...`,
    filingAnswer: "Vérification des preuves et enregistrement de la réponse...",
    routeChip: (displayName: string, chosen: boolean) =>
      `${displayName} - ${chosen ? "choisi par vous" : "choisi automatiquement"}`,
    routeReasons: {
      role_default: "C'est l'agent habituel de votre rôle dans ce contexte.",
      similarity: "C'est celui qui correspond le mieux à votre question.",
      rule: "Une règle de routage l'a choisi.",
      chosen: "Vous l'avez choisi.",
      other: "La plateforme l'a choisi.",
    },
  },
  withheld: {
    outsideView: (count: number) => {
      if (count <= 0) return "Rien dans ce périmètre n'est hors de votre vue.";
      const lead =
        count === 1 ? "1 élément est hors de votre vue. Il se trouve" : `${count} éléments sont hors de votre vue. Ils se trouvent`;
      return `${lead} derrière des barrières d'information pour lesquelles vous n'êtes pas initié. Ce nombre décrit l'ensemble de la vue, pas cette réponse.`;
    },
    standingNotice:
      "Les restrictions de cette cellule ont changé depuis la construction de cette vue. Certains résultats peuvent être indisponibles jusqu'à la prochaine construction.",
    sourceLeftOut: (dataProduct: string) =>
      `${dataProduct} ne fait pas partie de cette vue : cette source n'enregistre pas quand ses données ont été connues, elle ne peut donc pas être affichée pour une date antérieure.`,
  },
  time: {
    label: "Période",
    latest: "Le plus récent",
    chooseDates: "Choisir des dates",
    trueAsOf: "Valable au",
    asKnownOn: "Connu au",
    inWords: (asOf: string, knownOn: string) => `Valable au ${asOf}, connu au ${knownOn}`,
    enterBoth: "Saisissez les deux dates.",
    future: "Une date ne peut pas être dans le futur.",
    order: "« Valable au » ne peut pas être postérieur à « Connu au ».",
  },
  common: {
    send: "Envoyer",
    sending: "Envoi...",
    loading: "Chargement...",
    loadingContexts: "Chargement de vos contextes de travail...",
    yourQuestion: "Votre question",
  },
  ask: {
    heading: "Poser une question",
    automatic: "Automatique",
    automaticDescription:
      "La plateforme lit votre question et la confie à l'agent de votre rôle qui lui correspond le mieux.",
    agents: "Agents",
    agent: "Agent",
    chosenAgent: "Agent choisi",
    letPlatformChoose: "Laisser la plateforme choisir l'agent",
    askThe: (name: string) => `Interroger le ${name}`,
    reads: "Lit",
    suggested: "Questions suggérées",
    recent: "Récent avec cet agent",
    recentEmpty: "Aucune conversation avec cet agent ici pour l'instant.",
    seeEvery: "Voir toutes les conversations",
    howAnswersWork: "Comment fonctionnent les réponses",
    howAnswersWorkText:
      "Chaque réponse liste ses faits, les dessine sous forme de graphe, indique ce qui a été laissé hors de votre vue et se termine par un reçu que vous pouvez vérifier.",
  },
  conversation: {
    opening: "Ouverture de la conversation...",
    crumbAsk: "Poser une question",
    crumb: "Conversation",
    context: (id: string) => `Contexte ${id}`,
    folded: (seq: number, status: string) => `Question ${seq} - ${status}`,
    noQuestion: "Cette conversation n'a pas encore de question.",
    elsewhere: "Poser une question dans un autre contexte ou pour une autre date",
  },
  followUp: {
    form: "Question de suivi",
    label: "Poser une question de suivi",
    placeholder: "Posez une question de suivi",
    busy: "Vous pourrez poser une question de suivi lorsque la réponse ci-dessus sera terminée.",
  },
  history: {
    title: "Historique",
    note: "Les titres sont créés par la plateforme à partir de l'agent, du contexte et de la date. Ouvrir une conversation vérifie à nouveau vos accès.",
    context: "Contexte",
    allContexts: "Tous les contextes",
    showArchived: "Afficher les archives",
    loading: "Chargement de vos conversations...",
    empty: "Vous n'avez pas encore de conversation ici.",
    emptyArchived: "Vous n'avez aucune conversation archivée.",
    lastQuestion: (date: string) => `dernière question le ${date}`,
    turns: (n: number) => (n <= 1 ? `${n} question` : `${n} questions`),
    archive: "Archiver",
    restore: "Restaurer",
  },
  library: {
    title: "Bibliothèque",
    note: "Les épingles sont privées. Ouvrir une réponse épinglée vérifie à nouveau vos accès.",
    loading: "Chargement de vos réponses épinglées...",
    empty: "Vous n'avez encore épinglé aucune réponse. Utilisez « Épingler » sous une réponse pour la garder ici.",
    pinned: (date: string) => `épinglée le ${date}`,
    unpin: "Désépingler",
  },
  contexts: {
    title: "Où travaillez-vous ?",
    lead: "Choisissez un contexte de travail. Chaque question est vérifiée par rapport à celui-ci.",
    none: (region: string) =>
      `Vous n'avez aucun contexte de travail dans la cellule ${region}. Vos habilitations sont gérées dans le service de connexion.`,
    lastUsed: "utilisé en dernier",
    region: (region: string) => `Région ${region} - `,
    agents: "Agents : ",
  },
  notFound: {
    title: "Cette page n'existe pas",
    text: "L'adresse ne désigne aucun écran de ce portail.",
    goToAsk: "Aller à « Poser une question »",
  },
  help: {
    title: "Comment lire une réponse",
    lead: "Ce que signifie chaque partie d'une réponse, et pourquoi une question peut être refusée.",
    items: [
      {
        title: "Valable au, et connu au",
        text:
          "Chaque réponse est lue dans une vue des données établie pour deux dates. « Valable au » est la date métier que " +
          "décrivent les faits. « Connu au » est la date de la connaissance utilisée : ce qui avait été enregistré à cette " +
          "date. Les barrières et les restrictions d'une vue à une date antérieure sont celles d'aujourd'hui.",
      },
      {
        title: "Vérifié",
        text:
          "Un fait marqué « vérifié » provient de la plateforme avec une signature qui a été contrôlée. Une phrase de la " +
          "réponse qu'aucun fait vérifié n'étaye est grisée avec la mention « non étayé par un fait cité ».",
      },
      {
        title: "Masqué",
        text:
          "Certains éléments se trouvent derrière des barrières d'information pour lesquelles vous n'êtes pas initié. Vous " +
          "voyez combien d'éléments de l'ensemble de la vue sont hors de votre vue, jamais ce qu'ils sont, et jamais un " +
          "nombre pour une seule réponse.",
      },
      {
        title: "En direct",
        text: "Une valeur marquée « en direct » est le dernier prix du flux, pas une valeur de la vue.",
      },
      {
        title: "Quel modèle a répondu, et où",
        text:
          "Avant que vous envoyiez une question, la ligne au-dessus du bouton Envoyer indique quel modèle de langage " +
          "répondrait : le modèle local dans cette cellule, ou le modèle hébergé hors de celle-ci. L'onglet Reçu indique " +
          "quel modèle a effectivement répondu.",
      },
      {
        title: "Contexte de travail",
        text:
          "Un contexte de travail est le périmètre dans lequel vous travaillez, par exemple un mandat. Vous le choisissez " +
          "d'abord ; la plateforme confirme à chaque question que vous pouvez le détenir.",
      },
      {
        title: "Pourquoi une question peut être refusée",
        text:
          "Une question est refusée lorsque vous ne pouvez pas utiliser le contexte ou l'agent, lorsqu'aucune vue n'existe " +
          "pour les dates choisies, lorsqu'aucun modèle de langage n'est autorisé pour les données, ou lorsqu'une partie " +
          "de la plateforme ne peut pas la vérifier. Le refus en donne la raison en une phrase et fournit une référence " +
          "que vous pouvez citer.",
      },
      {
        title: "Anciennes réponses, questions de suivi et avis",
        text:
          "L'historique liste vos conversations sous un titre que la plateforme crée à partir de l'agent, du contexte et " +
          "de la date. Ouvrir une ancienne réponse vérifie à nouveau vos accès selon les règles d'aujourd'hui : si une " +
          "information sur laquelle elle s'appuyait a depuis été restreinte, seule la question est affichée, et si vous " +
          "ne détenez plus le contexte, la réponse ne s'ouvre pas. Une question de suivi conserve le contexte, l'agent " +
          "et les dates de la conversation. Un avis est une note et un motif choisi dans une liste ; rien de ce que vous " +
          "saisissez n'est conservé.",
      },
    ],
  },
  copy: {
    copy: "Copier",
    copied: "Copié",
    copyValue: (value: string) => `Copier ${value}`,
  },
  errorBoundary: {
    text: "Une erreur s'est produite sur cet écran",
    reload: "Recharger",
  },
};
