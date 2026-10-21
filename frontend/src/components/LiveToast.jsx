/**
 * LiveToast.jsx
 * Shows a sliding toast notification when a new failure analysis arrives via WebSocket.
 * Auto-dismisses after 5 seconds. Stacks up to 3 toasts.
 */
import React, { useState, useEffect } from 'react';

// Category emoji map
const CATEGORY_EMOJI = {
  BUILD_ERROR: '🔨',
  TEST_FAILURE: '🧪',
  DEPENDENCY_ERROR: '📦',
  NETWORK_TIMEOUT: '🌐',
  OOM_KILL: '💥',
  DOCKER_ERROR: '🐳',
  CONFIG_ERROR: '⚙️',
  LINT_ERROR: '📝',
  DEPLOY_ERROR: '🚀',
  UNKNOWN: '❓',
};

const CATEGORY_COLOR = {
  BUILD_ERROR: '#ef4444',
  TEST_FAILURE: '#f59e0b',
  DEPENDENCY_ERROR: '#8b5cf6',
  NETWORK_TIMEOUT: '#00d4ff',
  OOM_KILL: '#f97316',
  DOCKER_ERROR: '#06b6d4',
  CONFIG_ERROR: '#10b981',
  UNKNOWN: '#6b7280',
};

export function useToasts() {
  const [toasts, setToasts] = useState([]);
  
  const addToast = (event) => {
    const id = Date.now();
    setToasts(prev => [...prev.slice(-2), { id, ...event }]); // max 3
    setTimeout(() => {
      setToasts(prev => prev.filter(t => t.id !== id));
    }, 5000);
  };
  
  const dismiss = (id) => setToasts(prev => prev.filter(t => t.id !== id));
  
  return { toasts, addToast, dismiss };
}

export default function LiveToast({ toasts, dismiss }) {
  return (
    <div style={{
      position: 'fixed',
      bottom: '1.5rem',
      right: '1.5rem',
      display: 'flex',
      flexDirection: 'column',
      gap: '0.75rem',
      zIndex: 9999,
      maxWidth: '360px',
    }}>
      {toasts.map(toast => (
        <div
          key={toast.id}
          style={{
            background: 'rgba(17, 24, 39, 0.95)',
            backdropFilter: 'blur(20px)',
            border: `1px solid ${CATEGORY_COLOR[toast.category] || '#00d4ff'}`,
            borderLeft: `4px solid ${CATEGORY_COLOR[toast.category] || '#00d4ff'}`,
            borderRadius: '12px',
            padding: '1rem 1.25rem',
            boxShadow: `0 8px 32px rgba(0,0,0,0.4), 0 0 0 1px rgba(255,255,255,0.05)`,
            animation: 'slideInRight 0.3s ease',
            cursor: 'pointer',
          }}
          onClick={() => dismiss(toast.id)}
        >
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: '0.5rem' }}>
            <div>
              <div style={{ fontSize: '0.8rem', fontWeight: 700, marginBottom: '0.25rem' }}>
                {CATEGORY_EMOJI[toast.category] || '🔔'} New Analysis Complete
                {toast.is_duplicate && <span style={{ marginLeft: '0.5rem', fontSize: '0.65rem', opacity: 0.7, background: 'rgba(255,255,255,0.1)', padding: '1px 6px', borderRadius: '10px' }}>Cached</span>}
              </div>
              <div className="mono" style={{ fontSize: '0.72rem', color: 'var(--text-secondary)', marginBottom: '0.5rem' }}>
                {toast.job_name} #{toast.build_number}
              </div>
              <div style={{ fontSize: '0.75rem', padding: '2px 8px', borderRadius: '20px', display: 'inline-block', background: `${CATEGORY_COLOR[toast.category] || '#00d4ff'}22`, color: CATEGORY_COLOR[toast.category] || '#00d4ff', fontWeight: 600 }}>
                {toast.category}
              </div>
            </div>
            <button
              style={{ background: 'none', border: 'none', color: 'var(--text-secondary)', cursor: 'pointer', fontSize: '1rem', lineHeight: 1, padding: '0' }}
              onClick={(e) => { e.stopPropagation(); dismiss(toast.id); }}
            >×</button>
          </div>
        </div>
      ))}
    </div>
  );
}
