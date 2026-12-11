import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { getToken, setToken, type LiveEvent } from "./api";

type Listener = (e: LiveEvent | null) => void; // null = (re)connected: refetch anything you show
const Ctx = createContext<{ add: (l: Listener) => () => void; connected: boolean }>({ add: () => () => {}, connected: false });

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

/**
 * ONE server-sent-events stream for the whole app. EventSource cannot send an Authorization
 * header, so this reads the stream with fetch. Events carry ids only; each page refetches what
 * it shows, so a missed event just means the next one (or a reconnect) catches it up.
 */
export function LiveProvider({ children }: { children: ReactNode }) {
  const listeners = useRef(new Set<Listener>());
  const [connected, setConnected] = useState(false);
  useEffect(() => {
    let stopped = false;
    const ctl = new AbortController();
    const emit = (e: LiveEvent | null) => listeners.current.forEach((l) => l(e));
    (async () => {
      let delay = 1000;
      while (!stopped) {
        try {
          const res = await fetch("/events", { headers: { Authorization: `Bearer ${getToken()}` }, signal: ctl.signal });
          if (res.status === 401) {
            setToken(null);
            window.dispatchEvent(new Event("tap-logout"));
            return;
          }
          if (!res.ok || !res.body) throw new Error(String(res.status));
          delay = 1000;
          setConnected(true);
          emit(null);
          const reader = res.body.getReader();
          const dec = new TextDecoder();
          let buf = "";
          for (;;) {
            const { done, value } = await reader.read();
            if (done) break;
            buf += dec.decode(value, { stream: true });
            let i: number;
            while ((i = buf.indexOf("\n\n")) >= 0) {
              const chunk = buf.slice(0, i);
              buf = buf.slice(i + 2);
              const line = chunk.split("\n").find((l) => l.startsWith("data: "));
              if (line) {
                try {
                  emit(JSON.parse(line.slice(6)));
                } catch {
                  /* ignore a malformed event */
                }
              }
            }
          }
        } catch {
          if (stopped) return;
        }
        setConnected(false);
        await sleep(delay);
        delay = Math.min(delay * 2, 15000);
      }
    })();
    return () => {
      stopped = true;
      ctl.abort();
    };
  }, []);
  const add = useRef((l: Listener) => {
    listeners.current.add(l);
    return () => void listeners.current.delete(l);
  });
  return <Ctx.Provider value={{ add: add.current, connected }}>{children}</Ctx.Provider>;
}

export function useLive(handler: Listener) {
  const { add } = useContext(Ctx);
  const ref = useRef(handler);
  ref.current = handler;
  useEffect(() => add((e) => ref.current(e)), [add]);
}

/** True while the live stream is connected (shown as a "Live" dot). */
export const useLiveStatus = () => useContext(Ctx).connected;
