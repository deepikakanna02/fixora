/**
 * Glass toasts for finished analyses. They slide in from the right, show a
 * draining bar for the auto-dismiss, pause while hovered, and open the
 * analysis on click. At most three are shown.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { X } from 'lucide-react';
import { nextToastId } from '../lib/categories';
import { CategoryChip } from './ui';

const LIFETIME = 6000;

export function useToasts() {
  const [toasts, setToasts] = useState([]);
  const addToast = useCallback((event) => {
    setToasts((prev) => [...prev.slice(-2), { id: nextToastId(), ...event }]);
  }, []);
  const dismiss = useCallback((id) => setToasts((prev) => prev.filter((t) => t.id !== id)), []);
  return { toasts, addToast, dismiss };
}

function Toast({ toast, onDismiss, onOpen }) {
  const [paused, setPaused] = useState(false);
  const left = useRef(LIFETIME);
  const started = useRef(Date.now());

  useEffect(() => {
    if (paused) return undefined;
    started.current = Date.now();
    const t = setTimeout(() => onDismiss(toast.id), left.current);
    return () => {
      clearTimeout(t);
      left.current -= Date.now() - started.current;
    };
  }, [paused, toast.id, onDismiss]);

  const pct = Math.round((toast.confidence ?? 0) * 100);
  return (
    <li
      className={`toast glass ${paused ? 'is-paused' : ''}`}
      style={{ '--life': `${LIFETIME}ms` }}
      onPointerEnter={() => setPaused(true)}
      onPointerLeave={() => setPaused(false)}
    >
      <button type="button" className="toast-main" onClick={() => onOpen?.(toast)}>
        <span className="toast-title">{toast.is_duplicate ? 'Same failure seen before' : 'Analysis finished'}</span>
        <span className="toast-job">{toast.job_name} <span>#{toast.build_number}</span></span>
        <span className="toast-meta">
          <CategoryChip category={toast.category} size="sm" />
          {Number.isFinite(pct) && <span className="muted">{pct}% confident</span>}
        </span>
      </button>
      <button type="button" className="icon-btn toast-close" onClick={() => onDismiss(toast.id)} aria-label="Dismiss">
        <X size={14} strokeWidth={2} aria-hidden="true" />
      </button>
      <span className="toast-life" aria-hidden="true" />
    </li>
  );
}

export default function LiveToast({ toasts, dismiss, onOpen }) {
  return (
    <ol className="toasts" aria-live="polite" aria-label="Notifications">
      {toasts.map((t) => <Toast key={t.id} toast={t} onDismiss={dismiss} onOpen={onOpen} />)}
    </ol>
  );
}
