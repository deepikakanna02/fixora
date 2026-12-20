/**
 * useWebSocket.js
 * Custom React hook for the live WebSocket feed.
 * Auto-reconnects with exponential backoff.
 */
import { useEffect, useRef, useState } from 'react';

const WS_BASE_URL = import.meta.env.VITE_WS_URL || 'ws://localhost:8000';
const WS_URL = `${WS_BASE_URL.replace(/\/+$/, '')}/ws`;

export function useWebSocket(onMessage, enabled = true) {
  const [connected, setConnected] = useState(false);

  const ws = useRef(null);
  const reconnectTimeout = useRef(null);
  const pingInterval = useRef(null);
  const reconnectDelay = useRef(1000);
  const onMessageRef = useRef(onMessage);
  const mounted = useRef(false);

  // Keep the callback current without reconnecting the socket.
  useEffect(() => {
    onMessageRef.current = onMessage;
  }, [onMessage]);

  useEffect(() => {
    // Demo mode has no API to talk to; do not spam the console with failed sockets.
    if (!enabled) return undefined;
    mounted.current = true;
    let stopped = false;

    const clearTimers = () => {
      if (reconnectTimeout.current) {
        clearTimeout(reconnectTimeout.current);
        reconnectTimeout.current = null;
      }

      if (pingInterval.current) {
        clearInterval(pingInterval.current);
        pingInterval.current = null;
      }
    };

    const connect = () => {
      if (stopped) return;

      // Do not create another socket while one is connecting or open.
      if (
        ws.current &&
        (ws.current.readyState === WebSocket.CONNECTING ||
          ws.current.readyState === WebSocket.OPEN)
      ) {
        return;
      }

      let socket;

      try {
        socket = new WebSocket(WS_URL);
      } catch {
        scheduleReconnect();
        return;
      }

      ws.current = socket;

      socket.onopen = () => {
        if (stopped || ws.current !== socket) {
          socket.close();
          return;
        }

        setConnected(true);
        reconnectDelay.current = 1000;

        if (pingInterval.current) clearInterval(pingInterval.current);

        pingInterval.current = setInterval(() => {
          if (socket.readyState === WebSocket.OPEN) {
            socket.send('ping');
          }
        }, 25000);
      };

      socket.onmessage = (event) => {
        if (stopped || ws.current !== socket) return;

        try {
          const data = JSON.parse(event.data);
          if (data.type !== 'pong') {
            onMessageRef.current?.(data);
          }
        } catch {
          // Ignore non-JSON messages.
        }
      };

      socket.onerror = () => {
        // onclose handles reconnection.
        socket.close();
      };

      socket.onclose = () => {
        if (ws.current === socket) {
          ws.current = null;
          setConnected(false);

          if (pingInterval.current) {
            clearInterval(pingInterval.current);
            pingInterval.current = null;
          }
        }

        if (!stopped) scheduleReconnect();
      };
    };

    const scheduleReconnect = () => {
      if (stopped || reconnectTimeout.current) return;

      reconnectTimeout.current = setTimeout(() => {
        reconnectTimeout.current = null;
        reconnectDelay.current = Math.min(
          reconnectDelay.current * 2,
          30000
        );
        connect();
      }, reconnectDelay.current);
    };

    connect();

    return () => {
      stopped = true;
      mounted.current = false;
      clearTimers();

      const socket = ws.current;
      ws.current = null;

      if (socket) {
        socket.onopen = null;
        socket.onmessage = null;
        socket.onerror = null;
        socket.onclose = null;

        if (
          socket.readyState === WebSocket.CONNECTING ||
          socket.readyState === WebSocket.OPEN
        ) {
          socket.close();
        }
      }

      setConnected(false);
    };
  }, [enabled]);

  return { connected };
}