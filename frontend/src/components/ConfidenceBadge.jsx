import React from 'react';

const ConfidenceBadge = ({ score }) => {
  const percentage = Math.round((score || 0) * 100);
  
  let color = 'var(--text-secondary)';
  if (percentage >= 80) color = '#10b981'; // green
  else if (percentage >= 50) color = '#f59e0b'; // yellow
  else color = '#ef4444'; // red

  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
      <div className="progress-container" style={{ width: '60px' }}>
        <div 
          className="progress-bar" 
          style={{ 
            width: `${percentage}%`, 
            background: color,
            boxShadow: `0 0 10px ${color}`
          }}
        ></div>
      </div>
      <span className="mono" style={{ fontSize: '0.75rem', color }}>{percentage}%</span>
    </div>
  );
};

export default ConfidenceBadge;
