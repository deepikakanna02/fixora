import { useEffect, useRef, useState } from 'react';
import { Bell, GitBranch, Plus, RefreshCw } from 'lucide-react';
import { useMagnetic } from '../lib/motion';
import { timeAgo } from '../lib/categories';
import { CategoryChip } from './ui';

function Logo() {
  return (
    <svg width="26" height="26" viewBox="0 0 26 26" aria-hidden="true">
      <path d="M5 19 L13 6 L21 15" fill="none" stroke="#9fc2ff" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" opacity="0.7" />
      <circle cx="5" cy="19" r="2.6" fill="#9ff0d3" />
      <circle cx="13" cy="6" r="2.6" fill="#9fc2ff" />
      <circle cx="21" cy="15" r="2.6" fill="#ffc38a" />
    </svg>
  );
}

function Status({ mode, connected, onRetryLive }) {
  if (mode === 'demo') {
    return (
      <span className="status status--demo">
        <span className="status-dot" aria-hidden="true" />
        Demo data
        <button type="button" className="status-retry" onClick={onRetryLive} aria-label="Try the live API again">
          <RefreshCw size={13} strokeWidth={2} aria-hidden="true" />
        </button>
        <span className="status-tip" role="tooltip">The API is not reachable, so this shows generated sample data and simulated live events.</span>
      </span>
    );
  }
  const live = mode === 'live' && connected;
  return (
    <span className={`status ${live ? 'status--live' : 'status--wait'}`}>
      <span className="status-dot" aria-hidden="true" />
      {mode === 'loading' ? 'Connecting' : live ? 'Live' : 'Reconnecting'}
    </span>
  );
}

export default function Navbar({ mode, connected, events, unread, onSeen, onAnalyze, onGithub, onRetryLive, onOpenEvent }) {
  const [open, setOpen] = useState(false);
  const [scrolled, setScrolled] = useState(false);
  const [ring, setRing] = useState(false);
  const bellRef = useRef(null);
  const panelRef = useRef(null);
  const cta = useMagnetic(0.22);

  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 8);
    onScroll();
    window.addEventListener('scroll', onScroll, { passive: true });
    return () => window.removeEventListener('scroll', onScroll);
  }, []);

  // Wiggle the bell when a new event arrives.
  useEffect(() => {
    if (!unread) return undefined;
    setRing(true);
    const t = setTimeout(() => setRing(false), 700);
    return () => clearTimeout(t);
  }, [unread]);

  useEffect(() => {
    if (!open) return undefined;
    const onDown = (e) => {
      if (!panelRef.current?.contains(e.target) && !bellRef.current?.contains(e.target)) setOpen(false);
    };
    const onKey = (e) => {
      if (e.key === 'Escape') {
        setOpen(false);
        bellRef.current?.focus();
      }
    };
    document.addEventListener('pointerdown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('pointerdown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  return (
    <header className={`topbar ${scrolled ? 'is-scrolled' : ''}`}>
      <div className="topbar-inner glass">
        <a className="brand" href="#top" aria-label="fixora home">
          <Logo />
          <span className="brand-name">fixora</span>
        </a>
        <nav className="topnav" aria-label="Sections">
          <a href="#overview">Overview</a>
          <a href="#trends">Trends</a>
          <a href="#history">History</a>
        </nav>
        <div className="topbar-right">
          <Status mode={mode} connected={connected} onRetryLive={onRetryLive} />
          <button type="button" className="icon-btn has-tip" aria-label="Import from GitHub Actions" onClick={onGithub}>
            <GitBranch size={18} strokeWidth={1.75} aria-hidden="true" />
            <span className="tip" aria-hidden="true">Import from GitHub</span>
          </button>
          <div className="bell-wrap">
            <button
              ref={bellRef}
              type="button"
              className={`icon-btn bell ${ring ? 'is-ringing' : ''}`}
              aria-label={unread ? `Recent analyses, ${unread} new` : 'Recent analyses'}
              aria-expanded={open}
              aria-controls="events-panel"
              onClick={() => {
                setOpen((o) => !o);
                onSeen?.();
              }}
            >
              <Bell size={18} strokeWidth={1.75} aria-hidden="true" />
              {unread > 0 && <span className="badge-count" key={unread}>{unread > 9 ? '9+' : unread}</span>}
            </button>
            {open && (
              <div ref={panelRef} id="events-panel" className="popover glass" role="dialog" aria-label="Recent analyses">
                <div className="popover-head">Recent analyses</div>
                {events.length === 0 ? (
                  <p className="popover-empty">New analyses appear here as they finish.</p>
                ) : (
                  <ul className="event-list">
                    {events.map((ev) => (
                      <li key={`${ev.record_id}-${ev.timestamp}`}>
                        <button type="button" onClick={() => { setOpen(false); onOpenEvent?.(ev); }}>
                          <span className="event-job">{ev.job_name} <span>#{ev.build_number}</span></span>
                          <span className="event-meta"><CategoryChip category={ev.category} size="sm" /> {timeAgo(ev.timestamp)}</span>
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}
          </div>
          <button ref={cta} type="button" className="btn btn-primary" onClick={onAnalyze}>
            <Plus size={16} strokeWidth={2} aria-hidden="true" /> Analyse a log
          </button>
        </div>
      </div>
    </header>
  );
}
