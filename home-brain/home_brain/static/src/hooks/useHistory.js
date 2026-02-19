import { useState, useEffect, useRef } from "preact/hooks";

const MAX_ENTRIES = 144;

/**
 * History hook: fetches /api/history on mount, appends WS cycle messages.
 * Returns { history, latest }.
 */
export function useHistory(wsMessage) {
  const [history, setHistory] = useState([]);
  const bufRef = useRef([]);

  // Fetch initial history on mount
  useEffect(() => {
    fetch("api/history")
      .then((r) => r.json())
      .then((data) => {
        if (Array.isArray(data)) {
          bufRef.current = data.slice(-MAX_ENTRIES);
          setHistory([...bufRef.current]);
        }
      })
      .catch(() => {});
  }, []);

  // Append new cycle messages from WebSocket
  useEffect(() => {
    if (!wsMessage || wsMessage.type !== "cycle") return;
    const snap = { ...wsMessage };
    delete snap.type;
    bufRef.current.push(snap);
    if (bufRef.current.length > MAX_ENTRIES) {
      bufRef.current = bufRef.current.slice(-MAX_ENTRIES);
    }
    setHistory([...bufRef.current]);
  }, [wsMessage]);

  const latest = history.length > 0 ? history[history.length - 1] : null;
  return { history, latest };
}
