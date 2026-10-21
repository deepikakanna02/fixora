
import React from 'react';
import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  Tooltip,
  ResponsiveContainer,
  Cell
} from 'recharts';

const COLORS = {
  BUILD_ERROR: 'var(--color-build-error, #ef4444)',
  TEST_FAILURE: 'var(--color-test-failure, #f59e0b)',
  DEPENDENCY_ERROR: 'var(--color-dependency-error, #8b5cf6)',
  INFRASTRUCTURE: 'var(--color-infra-error, #06b6d4)',
  UNKNOWN: 'var(--color-unknown, #94a3b8)'
};

const normalizeCategory = (value) => {
  const category = String(value ?? 'UNKNOWN')
    .trim()
    .toUpperCase()
    .replace(/[\s-]+/g, '_');

  return COLORS[category] ? category : 'UNKNOWN';
};

const CustomTooltip = ({ active, payload }) => {
  if (!active || !payload?.length) return null;

  const item = payload[0].payload;

  return (
    <div
      className="glass-panel"
      style={{ padding: '1rem', border: '1px solid var(--border)' }}
    >
      <p style={{ margin: '0 0 0.5rem', fontWeight: 600 }}>
        {item.name}
      </p>
      <p style={{ margin: 0, color: 'var(--accent-primary)' }}>
        Count: {item.count}
      </p>
    </div>
  );
};

const CategoryChart = ({ data }) => {
  if (!Array.isArray(data) || data.length === 0) {
    return (
      <div
        className="glass-panel"
        style={{
          height: '100%',
          minHeight: '250px',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          color: 'var(--text-secondary)'
        }}
      >
        No category data available
      </div>
    );
  }

  // Aggregate duplicate categories and ignore invalid records.
  const categoryCounts = new Map();

  data.forEach((entry) => {
    if (!entry || typeof entry !== 'object') return;

    const rawName = entry.name ?? entry.category;
    const name = normalizeCategory(rawName);

    const rawCount = Number(
      entry.count ?? entry.total ?? entry.failure_count ?? 0
    );

    if (!Number.isFinite(rawCount) || rawCount < 0) return;

    categoryCounts.set(
      name,
      (categoryCounts.get(name) || 0) + rawCount
    );
  });

  const chartData = Array.from(categoryCounts, ([name, count]) => ({
    name,
    count
  }));

  if (chartData.length === 0) {
    return (
      <div
        className="glass-panel"
        style={{ padding: '2rem', color: 'var(--text-secondary)' }}
      >
        No valid category data available
      </div>
    );
  }

  return (
    <div
      className="glass-panel"
      style={{
        padding: '1.5rem',
        height: '100%',
        minHeight: '300px',
        display: 'flex',
        flexDirection: 'column'
      }}
    >
      <h3
        style={{
          marginBottom: '1.5rem',
          color: 'var(--text-secondary)',
          fontSize: '0.875rem',
          textTransform: 'uppercase',
          letterSpacing: '0.05em'
        }}
      >
        Failures by Category
      </h3>

      <div style={{ flex: 1, minHeight: '220px' }}>
        <ResponsiveContainer width="100%" height="100%">
          <BarChart
            data={chartData}
            margin={{ top: 5, right: 10, left: 0, bottom: 20 }}
          >
            <XAxis
              dataKey="name"
              axisLine={false}
              tickLine={false}
              interval={0}
              angle={-20}
              textAnchor="end"
              height={55}
              tick={{
                fill: 'var(--text-secondary)',
                fontSize: 10
              }}
            />

            <YAxis
              allowDecimals={false}
              domain={[0, (max) => Math.max(1, max)]}
              axisLine={false}
              tickLine={false}
              tick={{
                fill: 'var(--text-secondary)',
                fontSize: 12
              }}
            />

            <Tooltip
              content={<CustomTooltip />}
              cursor={{ fill: 'rgba(255,255,255,0.05)' }}
            />

            <Bar
              dataKey="count"
              name="Failures"
              radius={[4, 4, 0, 0]}
              animationDuration={500}
            >
              {chartData.map((entry, index) => (
                <Cell
                  key={`${entry.name}-${index}`}
                  fill={COLORS[entry.name] || COLORS.UNKNOWN}
                />
              ))}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
};

export default CategoryChart;
