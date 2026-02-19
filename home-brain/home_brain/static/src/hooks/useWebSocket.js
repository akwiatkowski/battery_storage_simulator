import { useState, useEffect, useRef, useCallback } from "preact/hooks";

/**
 * WebSocket hook: connects to /ws, auto-reconnects every 5s.
 * Returns { message, connected }.
 */
export function useWebSocket() {
  const [message, setMessage] = useState(null);
  const [connected, setConnected] = useState(false);
  const wsRef = useRef(null);
  const timerRef = useRef(null);

  const connect = useCallback(() => {
    const wsUrl = new URL("ws", location.href);
    wsUrl.protocol = location.protocol === "https:" ? "wss:" : "ws:";
    const ws = new WebSocket(wsUrl.href);
    wsRef.current = ws;

    ws.onopen = () => {
      setConnected(true);
      if (timerRef.current) {
        clearTimeout(timerRef.current);
        timerRef.current = null;
      }
    };

    ws.onclose = () => {
      setConnected(false);
      timerRef.current = setTimeout(connect, 5000);
    };

    ws.onerror = () => ws.close();

    ws.onmessage = (evt) => {
      try {
        const data = JSON.parse(evt.data);
        setMessage(data);
      } catch (e) {
        // ignore invalid JSON
      }
    };
  }, []);

  useEffect(() => {
    connect();
    return () => {
      if (wsRef.current) wsRef.current.close();
      if (timerRef.current) clearTimeout(timerRef.current);
    };
  }, [connect]);

  return { message, connected };
}
