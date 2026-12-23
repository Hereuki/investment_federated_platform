// The calls this build makes, on top of the generated client (src/api/generated).
// Each returns the body of a 2xx answer or throws ApiError (src/api/http.ts).
// Ids in a path are encoded here, because the generated client puts them in as given.

import {
  accountsApiLogout,
  accountsApiMe,
  askApiCancelTurn,
  askApiCreateTurn,
  askApiReadTurn,
  contextsApiListContexts,
  contextsApiRememberContext,
  contextsApiSuggestions,
  conversationsApiGetConversation,
  conversationsApiListConversations,
  conversationsApiPatchConversation,
  feedbackApiGiveFeedback,
  libraryApiListPins,
  libraryApiPin,
  libraryApiUnpin,
} from "./generated/portal";
import type { FeedbackRequest, TurnRequest } from "./generated/model";
import { data } from "./http";

export const getMe = () => data(accountsApiMe());
export const signOut = () => data(accountsApiLogout());
export const listContexts = () => data(contextsApiListContexts());
export const rememberContext = (contextId: string) => data(contextsApiRememberContext({ context_id: contextId }));
export const listSuggestions = (contextId: string) => data(contextsApiSuggestions(encodeURIComponent(contextId)));
export const createTurn = (request: TurnRequest) => data(askApiCreateTurn(request));
export const readTurn = (turnId: string) => data(askApiReadTurn(encodeURIComponent(turnId)));
export const cancelTurn = (turnId: string) => data(askApiCancelTurn(encodeURIComponent(turnId)));
export const getConversation = (conversationId: string) =>
  data(conversationsApiGetConversation(encodeURIComponent(conversationId)));

// History, Library, feedback (branch 32: web.md 5.4, 5.6).
export const listConversations = (archived: boolean, contextId: string | null = null) =>
  data(conversationsApiListConversations({ archived: archived ? "true" : "false", ...(contextId ? { context_id: contextId } : {}) }));
export const setArchived = (conversationId: string, archived: boolean) =>
  data(conversationsApiPatchConversation(encodeURIComponent(conversationId), { archived }));
export const listPins = () => data(libraryApiListPins());
export const pinTurn = (turnId: string) => data(libraryApiPin(encodeURIComponent(turnId)));
export const unpinTurn = (turnId: string) => data(libraryApiUnpin(encodeURIComponent(turnId)));
export const giveFeedback = (turnId: string, feedback: FeedbackRequest) =>
  data(feedbackApiGiveFeedback(encodeURIComponent(turnId), feedback));
