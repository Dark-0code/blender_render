import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { jobSocketUrl } from "./api";

export interface LiveEvent {
  type: string;
  [key: string]: unknown;
}

interface LiveContextValue {
  connected: boolean;
  event: (LiveEvent & { seq: number }) | null;
}

const LiveContext = createContext<LiveContextValue>({ connected: false, event: null });

export function LiveProvider({ children }: { children: ReactNode }) {
  const [connected, setConnected] = useState(false);
  const [event, setEvent] = useState<(LiveEvent & { seq: number }) | null>(null);
  const socketRef = useRef<WebSocket | null>(null);
  const seq = useRef(0);
  const retryRef = useRef<number | null>(null);
  const closedByUs = useRef(false);

  const connect = useCallback(() => {
    if (closedByUs.current) return;
    if (socketRef.current && socketRef.current.readyState <= WebSocket.OPEN) return;
    let socket: WebSocket;
    try {
      socket = new WebSocket(jobSocketUrl());
    } catch {
      retryRef.current = window.setTimeout(connect, 4000);
      return;
    }
    socketRef.current = socket;

    socket.onopen = () => setConnected(true);
    socket.onmessage = (message) => {
      try {
        const payload = JSON.parse(message.data as string) as LiveEvent;
        if (payload.type === "pong" || payload.type === "connected") return;
        seq.current += 1;
        setEvent({ ...payload, seq: seq.current });
      } catch {
        // Ignore malformed messages; the next invalidation will still arrive.
      }
    };
    socket.onclose = () => {
      setConnected(false);
      socketRef.current = null;
      if (!closedByUs.current) {
        retryRef.current = window.setTimeout(connect, 3500);
      }
    };
    socket.onerror = () => {
      socket.close();
    };
  }, []);

  useEffect(() => {
    closedByUs.current = false;
    connect();
    const ping = window.setInterval(() => {
      if (socketRef.current?.readyState === WebSocket.OPEN) {
        socketRef.current.send("ping");
      }
    }, 20000);
    return () => {
      closedByUs.current = true;
      window.clearInterval(ping);
      if (retryRef.current) window.clearTimeout(retryRef.current);
      socketRef.current?.close();
    };
  }, [connect]);

  return <LiveContext.Provider value={{ connected, event }}>{children}</LiveContext.Provider>;
}

export function useLive() {
  return useContext(LiveContext);
}
