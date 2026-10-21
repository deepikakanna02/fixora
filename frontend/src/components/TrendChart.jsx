/**
 * TrendChart.jsx
 * Area chart showing daily failure counts over the last 30 days.
 * Uses recharts AreaChart with gradient fill.
 */
import React, { useState, useEffect } from 'react';
import {
  AreaChart, Area, XAxis, YAxis, CartesianGrid,
  Tooltip, ResponsiveContainer, Legend
} from 'recharts';
import { api } from '../api/client';

const CATEGORY_COLORS = {
  BUILD_ERROR: '#ef4444',
  TEST_FAILURE: '#f59e0b',
  DEPENDENCY_ERROR: '#8b5cf6',
  NETWORK_TIMEOUT: '#00d4ff',
  OOM_KILL: '#f97316',
  DOCKER_ERROR: '#06b6d4',
  CONFIG_ERROR: '#10b981',
  LINT_ERROR: '#6366f1',
  DEPLOY_ERROR: '#3b82f6',
  UNKNOWN: '#6b7280',
};

const MOCK_TREND = Array.from({ length: 30 }, (_, i) => ({
  date: new Date(Date.now() - (29 - i) * 86400000).toISOString().slice(0, 10),
  count: Math.floor(Math.random() * 8) + (i > 20 ? 5 : 1),
  categories: { BUILD_ERROR: Math.floor(Math.random() * 4), TEST_FAILURE: Math.floor(Math.random() * 3) }
}));

export default function TrendChart({ days = 30 }) {
  const [data, setData] = useState([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    api.get(`/failures/stats/trends?days=${days}`)
      .then(r => setData(r.data))
      .catch(() => setData(MOCK_TREND))
      .finally(() => setLoading(false));
  }, [days]);

  const CustomTooltip = ({ active, payload, label }) => {
    if (!active || !payload?.length) return null;
    return (
      <div className="glass-panel" style={{ padding: '0.75rem 1rem', fontSize: '0.8rem' }}>
        <p style={{ margin: '0 0 0.5rem', fontWeight: 600 }}>{label}</p>
        {payload.map(p => (
          <p key={p.dataKey} style={{ margin: '0.2rem 0', color: p.color }}>
            Total failures: <strong>{p.value}</strong>
          </p>
        ))}
      </div>
    );
  };

  return (
    <div className="glass-panel" style={{ padding: '1.5rem' }}>
      <h3 style={{ margin: '0 0 1.25rem', fontSize: '0.75rem', textTransform: 'uppercase', letterSpacing: '0.1em', color: 'var(--text-secondary)' }}>
        Failure Trend — Last {days} Days
      </h3>
      {loading ? (
        <div style={{ height: '200px', display: 'flex', alignItems: 'center', justifyContent: 'center', color: 'var(--text-secondary)' }}>Loading…</div>
      ) : (
        <ResponsiveContainer width="100%" height={200}>
          <AreaChart data={data} margin={{ top: 5, right: 10, left: -20, bottom: 5 }}>
            <defs>
              <linearGradient id="trendGrad" x1="0" y1="0" x2="0" y2="1">
                <stop offset="5%" stopColor="#00d4ff" stopOpacity={0.3} />
                <stop offset="95%" stopColor="#00d4ff" stopOpacity={0} />
              </linearGradient>
            </defs>
            <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.05)" />
            <XAxis
              dataKey="date"
              tick={{ fill: 'var(--text-secondary)', fontSize: 10 }}
              tickFormatter={d => d.slice(5)}
              interval={4}
              axisLine={false}
              tickLine={false}
            />
            <YAxis
              tick={{ fill: 'var(--text-secondary)', fontSize: 10 }}
              axisLine={false}
              tickLine={false}
              allowDecimals={false}
            />
            <Tooltip content={<CustomTooltip />} />
            <Area
              type="monotone"
              dataKey="count"
              stroke="#00d4ff"
              strokeWidth={2}
              fill="url(#trendGrad)"
              dot={false}
              activeDot={{ r: 4, fill: '#00d4ff' }}
            />
          </AreaChart>
        </ResponsiveContainer>
      )}
    </div>
  );
}
