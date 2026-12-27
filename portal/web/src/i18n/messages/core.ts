// The words of the frame, the sign-in screen, the application shell and the dates, in English
// and French (web.md 4.3, 4.4, 5.1, 5.4). `fr` has the type of `en`, so the type check fails when
// a French entry is missing.

const MONTHS_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const MONTHS_FR = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."];

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;
const pluralFr = (n: number, one: string, many: string) => `${n} ${n <= 1 ? one : many}`;

export const en = {
  dates: {
    months: MONTHS_EN,
    minutes: (n: number) => plural(n, "minute", "minutes"),
    hours: (n: number) => plural(n, "hour", "hours"),
    days: (n: number) => plural(n, "day", "days"),
  },
  lang: {
    switchLabel: "Language",
    en: "English",
    fr: "Français",
    useOther: "Lire en français",
  },
  frame: {
    product: "Investment federated platform",
    cell: (region: string) => `${region} cell`,
    goToCell: (region: string) => `Go to the ${region} cell`,
    barrier: { mandate: "Mandate", restricted_list: "Restricted list", none: "No barrier" } as Record<string, string>,
    workingContext: "Working context",
    noContext: "No working context chosen",
    changeContext: "Change context",
    demoBanner: "Demonstration: all data is synthetic",
    menu: "Menu",
    openMenu: "Open the menu",
    closeMenu: "Close the menu",
    menuAsk: "Ask",
    menuHistory: "History",
    menuLibrary: "Library",
    menuHelp: "Help",
    menuSteward: "Steward",
    menuOversight: "Oversight",
    signOut: "Sign out",
    useLight: "Use the light look",
    useDark: "Use the dark look",
  },
  app: {
    unreachable: "The portal cannot be reached",
    tryAgain: "Try again",
    loading: "Loading...",
    loadingContexts: "Loading your working contexts...",
  },
  signin: {
    errors: {
      sign_in_expired: "Signing in took too long. Start again.",
      sign_in_failed: "Sign-in did not succeed. Start again.",
      sign_in_not_configured: "This portal is not registered with the sign-in service. Tell the administrator.",
      identity_unavailable: "The sign-in service cannot be reached. Try again in a moment.",
    } as Record<string, string>,
    about: "About the platform",
    eyebrow: "Knowledge platform for investment teams",
    headline: "Ask the agents. See where every answer came from.",
    lead:
      "Each desk has its own agent. Answers are built only from the data your role and your information barrier " +
      "allow, and each one comes with its facts, its graph and a receipt.",
    featureAgents: "Five agents",
    featureAgentsText: "Research, risk, client, trading and operations",
    featureReceipt: "A receipt each time",
    featureReceiptText: "Sources, dates and the model that answered",
    featureBarriers: "Barriers kept",
    featureBarriersText: "Mandate walls and restricted lists, checked on every call",
    title: "Sign in",
    aboutToSignIn: (cell: string) => `You are about to sign in to the ${cell}.`,
    dataStays: (region: string) => `Your data stays in the ${region} cell.`,
    othersOwnSignIn: (cells: string[]) =>
      ` The ${cells.join(" and the ")} ${cells.length > 1 ? "have their" : "has its"} own sign-in.`,
    button: "Sign in",
    comeBack: "You sign in on the platform's sign-in page and come straight back here.",
    help: "Help",
    demoSettings: "plain HTTP demo settings",
  },
};

export const fr: typeof en = {
  dates: {
    months: MONTHS_FR,
    minutes: (n: number) => pluralFr(n, "minute", "minutes"),
    hours: (n: number) => pluralFr(n, "heure", "heures"),
    days: (n: number) => pluralFr(n, "jour", "jours"),
  },
  lang: {
    switchLabel: "Langue",
    en: "English",
    fr: "Français",
    useOther: "Read in English",
  },
  frame: {
    product: "Plateforme d'investissement fédérée",
    cell: (region: string) => `cellule ${region}`,
    goToCell: (region: string) => `Aller à la cellule ${region}`,
    barrier: { mandate: "Mandat", restricted_list: "Liste restreinte", none: "Sans barrière" },
    workingContext: "Contexte de travail",
    noContext: "Aucun contexte de travail choisi",
    changeContext: "Changer de contexte",
    demoBanner: "Démonstration : toutes les données sont synthétiques",
    menu: "Menu",
    openMenu: "Ouvrir le menu",
    closeMenu: "Fermer le menu",
    menuAsk: "Poser une question",
    menuHistory: "Historique",
    menuLibrary: "Bibliothèque",
    menuHelp: "Aide",
    menuSteward: "Steward",
    menuOversight: "Supervision",
    signOut: "Se déconnecter",
    useLight: "Passer en thème clair",
    useDark: "Passer en thème sombre",
  },
  app: {
    unreachable: "Le portail est injoignable",
    tryAgain: "Réessayer",
    loading: "Chargement...",
    loadingContexts: "Chargement de vos contextes de travail...",
  },
  signin: {
    errors: {
      sign_in_expired: "La connexion a pris trop de temps. Recommencez.",
      sign_in_failed: "La connexion n'a pas abouti. Recommencez.",
      sign_in_not_configured: "Ce portail n'est pas enregistré auprès du service de connexion. Prévenez l'administrateur.",
      identity_unavailable: "Le service de connexion est injoignable. Réessayez dans un instant.",
    },
    about: "À propos de la plateforme",
    eyebrow: "Plateforme de connaissances pour les équipes d'investissement",
    headline: "Interrogez les agents. Voyez d'où vient chaque réponse.",
    lead:
      "Chaque desk a son agent. Les réponses ne sont construites qu'à partir des données que votre rôle et votre " +
      "barrière d'information autorisent, et chacune est accompagnée de ses faits, de son graphe et d'un reçu.",
    featureAgents: "Cinq agents",
    featureAgentsText: "Recherche, risque, client, trading et opérations",
    featureReceipt: "Un reçu à chaque fois",
    featureReceiptText: "Les sources, les dates et le modèle qui a répondu",
    featureBarriers: "Des barrières respectées",
    featureBarriersText: "Barrières de mandat et listes restreintes, vérifiées à chaque appel",
    title: "Connexion",
    aboutToSignIn: (cell: string) => `Vous allez vous connecter à la ${cell}.`,
    dataStays: (region: string) => `Vos données restent dans la cellule ${region}.`,
    othersOwnSignIn: (cells: string[]) =>
      ` ${cells.length > 1 ? "Les" : "La"} ${cells.join(" et la ")} ${cells.length > 1 ? "ont leur propre" : "a sa propre"} connexion.`,
    button: "Se connecter",
    comeBack: "Vous vous connectez sur la page de connexion de la plateforme et revenez directement ici.",
    help: "Aide",
    demoSettings: "réglages de démonstration en HTTP simple",
  },
};
