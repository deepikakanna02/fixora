/**
 * App.jsx
 * Root component: wires together Navbar, Dashboard, WebSocket live feed,
 * and toast notification system.
 */
import React, { useState, useCallback } from 'react';
import Navbar from './components/Navbar';
import Dashboard from './pages/Dashboard';
import LiveToast, { useToasts } from './components/LiveToast';
import { useWebSocket } from './hooks/useWebSocket';
import './index.css';

export default function App() {
  // Live event log (shown in Navbar bell)
  const [liveEvents, setLiveEvents] = useState([]);
  // Incrementing trigger causes Dashboard to re-fetch data
  const [refreshTrigger, setRefreshTrigger] = useState(0);
  // Toast notifications (bottom-right popups)
  const { toasts, addToast, dismiss } = useToasts();

  const handleWsMessage = useCallback((msg) => {
    if (msg.type === 'analysis_complete') {
      // Add to recent events list for Navbar bell
      setLiveEvents(prev => [msg, ...prev].slice(0, 10));
      // Trigger Dashboard table/stats refresh
      setRefreshTrigger(t => t + 1);
      // Show toast notification
      addToast(msg);
    }
  }, [addToast]);

  const { connected } = useWebSocket(handleWsMessage);

  return (
    <div style={{ minHeight: '100vh', background: 'var(--bg-primary)' }}>
      <Navbar connected={connected} liveEvents={liveEvents} />

      <main style={{ maxWidth: '1400px', margin: '0 auto', padding: '2rem 1.5rem' }}>
        <Dashboard refreshTrigger={refreshTrigger} />
      </main>

      {/* Live toast notifications (bottom-right) */}
      <LiveToast toasts={toasts} dismiss={dismiss} />
    </div>
  );
}
