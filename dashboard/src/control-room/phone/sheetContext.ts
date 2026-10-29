/** Lets a phone page open one of the shell's sheets (e.g. Status from the top row). */

import { createContext, useContext } from "react";

export type PhoneSheetKind = "nav" | "actions" | "status";

export const PhoneSheetContext = createContext<(kind: PhoneSheetKind) => void>(() => {});

export function useOpenPhoneSheet() {
  return useContext(PhoneSheetContext);
}
