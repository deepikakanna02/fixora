import React from 'react';

const Navbar = ({ connected, liveEvents = [] }) => {
  return (
    <>
      <style>{`
        @keyframes pulse {
          0% { box-shadow: 0 0 0 0 rgba(16, 185, 129, 0.4); }
          70% { box-shadow: 0 0 0 6px rgba(16, 185, 129, 0); }
          100% { box-shadow: 0 0 0 0 rgba(16, 185, 129, 0); }
        }
      `}</style>
      <nav className="glass-panel" style={{ margin: '1rem 2rem 0', padding: '1rem 2rem', display: 'flex', justifyContent: 'space-between', alignItems: 'center', borderRadius: '12px', borderBottomLeftRadius: '0', borderBottomRightRadius: '0', borderBottom: 'none' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '1rem' }}>
          <div style={{ width: '32px', height: '32px', borderRadius: '8px', background: 'linear-gradient(135deg, var(--accent-primary), var(--accent-secondary))', display: 'flex', alignItems: 'center', justifyContent: 'center', color: '#fff', fontWeight: 'bold' }}>
            DA
          </div>
          <h1 style={{ fontSize: '1.25rem', margin: 0 }}>DevOps Assistant</h1>
        </div>
        <div style={{ display: 'flex', gap: '1rem', alignItems: 'center' }}>
          {/* Bell Icon with badge */}
          <div style={{ position: 'relative', display: 'flex', alignItems: 'center' }}>
            <span style={{ fontSize: '1.25rem' }}>🔔</span>
            {liveEvents.length > 0 && (
              <span style={{ position: 'absolute', top: '-5px', right: '-8px', background: '#ef4444', color: 'white', borderRadius: '50%', padding: '2px 6px', fontSize: '0.7rem', fontWeight: 'bold' }}>
                {liveEvents.length}
              </span>
            )}
          </div>
          
          {/* Live Indicator */}
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', background: connected ? 'rgba(16, 185, 129, 0.1)' : 'rgba(107, 114, 128, 0.1)', padding: '0.25rem 0.75rem', borderRadius: '999px' }}>
            <span style={{
              display: 'inline-block',
              width: '8px',
              height: '8px',
              borderRadius: '50%',
              background: connected ? '#10b981' : '#6b7280',
              animation: connected ? 'pulse 2s infinite' : 'none'
            }}></span>
            <span style={{ fontSize: '0.75rem', fontWeight: 'bold', color: connected ? '#10b981' : '#6b7280' }}>
              {connected ? 'LIVE' : 'OFFLINE'}
            </span>
          </div>
        </div>
      </nav>
    </>
  );
};

export default Navbar;
