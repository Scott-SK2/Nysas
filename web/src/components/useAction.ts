"use client";

import { useState } from "react";

import { errorText } from "@/components/states";

export type Notice = { kind: "success" | "error"; text: string } | undefined;

/** Lance une écriture, affiche son résultat réel, puis recharge les données concernées dans tous les cas. */
export function useAction(reload: () => Promise<unknown>) {
  const [notice, setNotice] = useState<Notice>();
  const [busy, setBusy] = useState(false);
  async function run(action: () => Promise<unknown>, success?: string): Promise<boolean> {
    setBusy(true);
    setNotice(undefined);
    let ok = true;
    try {
      await action();
      if (success) setNotice({ kind: "success", text: success });
    } catch (cause) {
      ok = false;
      setNotice({ kind: "error", text: errorText(cause) });
    }
    await reload();
    setBusy(false);
    return ok;
  }
  return { run, notice, busy };
}
