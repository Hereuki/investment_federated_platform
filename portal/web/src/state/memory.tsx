// What the application keeps, in memory only (web.md 4.2): the chosen working context and
// the questions sent from this tab (so "change", "Build one" and "Ask again" can send the
// same question again). Nothing here is written to any browser storage; a reload forgets it.

import { createContext, useCallback, useContext, useMemo, useRef, useState, type ReactNode } from "react";
import type { TurnCreated, TurnRequest } from "../api/generated/model";

export interface SentQuestion {
  request: TurnRequest;
  created: TurnCreated;
}

interface Memory {
  chosenContextId: string | null;
  chooseContext: (contextId: string | null) => void;
  /** The question sent for a turn, if it was sent from this tab and not forgotten. */
  sentQuestion: (turnId: string) => SentQuestion | undefined;
  rememberQuestion: (sent: SentQuestion) => void;
  forgetAll: () => void;
}

const MemoryContext = createContext<Memory | null>(null);

export function MemoryProvider({ children }: { children: ReactNode }) {
  const [chosenContextId, setChosenContextId] = useState<string | null>(null);
  const questions = useRef(new Map<string, SentQuestion>());

  const sentQuestion = useCallback((turnId: string) => questions.current.get(turnId), []);
  const rememberQuestion = useCallback((sent: SentQuestion) => {
    questions.current.set(sent.created.turn_id, sent);
  }, []);
  const forgetAll = useCallback(() => {
    questions.current.clear();
    setChosenContextId(null);
  }, []);

  const value = useMemo(
    () => ({ chosenContextId, chooseContext: setChosenContextId, sentQuestion, rememberQuestion, forgetAll }),
    [chosenContextId, sentQuestion, rememberQuestion, forgetAll],
  );
  return <MemoryContext.Provider value={value}>{children}</MemoryContext.Provider>;
}

export function useMemory(): Memory {
  const memory = useContext(MemoryContext);
  if (!memory) throw new Error("useMemory outside MemoryProvider");
  return memory;
}
