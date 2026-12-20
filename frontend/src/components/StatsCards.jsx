import React from 'react';

const StatCard = ({ title, value, icon, subtitle, color, delay }) => (
  <div className="glass-panel animate-fade-in" style={{ padding: '1.5rem', animationDelay: delay }}>
    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: '1rem' }}>
      <h3 style={{ color: 'var(--text-secondary)', fontSize: '0.875rem', fontWeight: 500, margin: 0 }}>{title}</h3>
      <div style={{ color: color || 'var(--accent-primary)', opacity: 0.8 }}>
        {icon}
      </div>
    </div>
    <div style={{ fontSize: '2rem', fontWeight: 700, marginBottom: '0.5rem', color: 'var(--text-primary)' }}>
      {value}
    </div>
    {subtitle && (
      <div style={{ fontSize: '0.875rem', color: 'var(--text-secondary)' }}>
        {subtitle}
      </div>
    )}
  </div>
);

const StatsCards = ({ total, mostCommon, avgConfidence, recentCount, monthlyCost }) => {
  return (
    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: '1.5rem' }}>
      <StatCard 
        title="Total Failures" 
        value={total || 0} 
        delay="0s"
        icon={<svg width="24" height="24" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M12 8v4m0 4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z"></path></svg>}
      />
      <StatCard 
        title="Most Common Issue" 
        value={mostCommon ? mostCommon.category.replace(/_/g, ' ') : 'None'} 
        subtitle={mostCommon ? `${mostCommon.count} occurrences` : ''}
        color="var(--color-build-error)"
        delay="0.1s"
        icon={<svg width="24" height="24" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M13 10V3L4 14h7v7l9-11h-7z"></path></svg>}
      />
      <StatCard 
        title="Avg Confidence" 
        value={`${Math.round((avgConfidence || 0) * 100)}%`} 
        color="var(--accent-secondary)"
        delay="0.2s"
        icon={<svg width="24" height="24" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z"></path></svg>}
      />
      <StatCard 
        title="Last 24h" 
        value={recentCount || 0} 
        delay="0.3s"
        icon={<svg width="24" height="24" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z"></path></svg>}
      />
      <StatCard 
        title="This Month" 
        value={`$${(monthlyCost || 0).toFixed(4)}`} 
        subtitle="in LLM API cost"
        color="var(--accent-secondary)"
        delay="0.4s"
        icon={<svg width="24" height="24" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M3 10h18M7 15h1m4 0h1m-7 4h12a3 3 0 003-3V8a3 3 0 00-3-3H6a3 3 0 00-3 3v8a3 3 0 003 3z"></path></svg>}
      />
    </div>
  );
};

export default StatsCards;
