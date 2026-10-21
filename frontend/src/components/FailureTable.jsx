import React from 'react';
import { formatDistanceToNow } from 'date-fns';
import ConfidenceBadge from './ConfidenceBadge';

const getCategoryBadgeClass = (category) => {
  const normalized = (category || 'unknown').toLowerCase().replace(' ', '_');
  return `badge badge-${normalized}`;
};

const FailureTable = ({ failures, onRowClick }) => {
  if (!failures || failures.length === 0) {
    return (
      <div className="glass-panel" style={{ padding: '3rem', textAlign: 'center', color: 'var(--text-secondary)' }}>
        No failures found matching your criteria.
      </div>
    );
  }

  return (
    <div className="glass-panel" style={{ overflow: 'hidden' }}>
      <div style={{ overflowX: 'auto' }}>
        <table style={{ width: '100%', borderCollapse: 'collapse', textAlign: 'left' }}>
          <thead>
            <tr style={{ borderBottom: '1px solid var(--border)', background: 'rgba(255,255,255,0.02)' }}>
              <th style={{ padding: '1rem 1.5rem', fontWeight: 500, color: 'var(--text-secondary)' }}>Job Name</th>
              <th style={{ padding: '1rem 1.5rem', fontWeight: 500, color: 'var(--text-secondary)' }}>Build</th>
              <th style={{ padding: '1rem 1.5rem', fontWeight: 500, color: 'var(--text-secondary)' }}>Time</th>
              <th style={{ padding: '1rem 1.5rem', fontWeight: 500, color: 'var(--text-secondary)' }}>Category</th>
              <th style={{ padding: '1rem 1.5rem', fontWeight: 500, color: 'var(--text-secondary)' }}>Confidence</th>
              <th style={{ padding: '1rem 1.5rem', fontWeight: 500, color: 'var(--text-secondary)' }}>Actions</th>
            </tr>
          </thead>
          <tbody>
            {failures.map((f, i) => (
              <tr 
                key={f.id} 
                style={{ 
                  borderBottom: '1px solid var(--border)',
                  transition: 'background 0.2s',
                  cursor: 'pointer',
                  animationDelay: `${i * 0.05}s`
                }}
                className="animate-fade-in"
                onMouseEnter={(e) => e.currentTarget.style.background = 'rgba(255,255,255,0.03)'}
                onMouseLeave={(e) => e.currentTarget.style.background = 'transparent'}
                onClick={() => onRowClick(f)}
              >
                <td style={{ padding: '1rem 1.5rem' }}>
                  <span className="mono" style={{ color: 'var(--accent-primary)' }}>{f.job_name}</span>
                </td>
                <td style={{ padding: '1rem 1.5rem', color: 'var(--text-secondary)' }}>#{f.build_number}</td>
                <td style={{ padding: '1rem 1.5rem', color: 'var(--text-secondary)', fontSize: '0.875rem' }}>
                  {formatDistanceToNow(new Date(f.timestamp), { addSuffix: true })}
                </td>
                <td style={{ padding: '1rem 1.5rem' }}>
                  <span className={getCategoryBadgeClass(f.category)}>{f.category}</span>
                </td>
                <td style={{ padding: '1rem 1.5rem' }}>
                  <ConfidenceBadge score={f.confidence ?? f.confidence_score ?? 0} />
                </td>
                <td style={{ padding: '1rem 1.5rem' }}>
                  <button className="btn-icon" onClick={(e) => { e.stopPropagation(); onRowClick(f); }}>
                    <svg width="20" height="20" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M15 12a3 3 0 11-6 0 3 3 0 016 0z" />
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M2.458 12C3.732 7.943 7.523 5 12 5c4.478 0 8.268 2.943 9.542 7-1.274 4.057-5.064 7-9.542 7-4.477 0-8.268-2.943-9.542-7z" />
                    </svg>
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
};

export default FailureTable;
