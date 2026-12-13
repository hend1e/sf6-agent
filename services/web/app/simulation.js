import { useEffect, useState } from 'react';
import { request } from './api';

export default function Simulation({ value, onChange, suggested }) {
  const [spec, setSpec] = useState(null);
  const [result, setResult] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => {
    let active = true;
    request('/ev/scenarios')
      .then((data) => {
        if (active) setSpec(data);
      })
      .catch((e) => setError(e.message));
    return () => {
      active = false;
    };
  }, []);
  useEffect(() => {
    if (!value || !spec) return;
    let active = true;
    setError('');
    setResult(null);
    const timer = setTimeout(() => {
      request('/ev/calculate', 'POST', value)
        .then((data) => {
          if (active) setResult(data);
        })
        .catch((e) => {
          if (active) setError(e.message);
        });
    }, 180);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [value, spec]);
  function selectScenario(scenario) {
    const settings = spec.scenarios[scenario];
    onChange({ scenario, choice: Object.keys(settings.payoffs)[0], weights: settings.weights });
  }
  if (!spec)
    return (
      error && (
        <p role="alert" className="error">
          {error}
        </p>
      )
    );
  if (!value)
    return (
      <button type="button" className="plain accent" onClick={() => selectScenario(suggested)}>
        ＋ 添加情景试算（EV）
      </button>
    );
  const { scenario, choice, weights } = value;
  const settings = spec.scenarios[scenario];
  const total = Object.values(weights).reduce((sum, n) => sum + n, 0);
  return (
    <section className="ev">
      <div className="row apart">
        <b>情景试算 · EV</b>
        <button type="button" className="plain" onClick={() => onChange(null)}>
          移除试算
        </button>
      </div>
      <p>
        使用待校准的 {spec.version}{' '}
        示例收益表。调整对手动作权重，比较各选择的预期收益。试算独立于决策评分。
      </p>
      <div className="formgrid two">
        <label>
          对局情景
          <select value={scenario} onChange={(e) => selectScenario(e.target.value)}>
            {Object.entries(spec.scenarios).map(([id, s]) => (
              <option key={id} value={id}>
                {s.label}
              </option>
            ))}
          </select>
        </label>
        <label>
          我的选择
          <select value={choice} onChange={(e) => onChange({ ...value, choice: e.target.value })}>
            {Object.keys(settings.payoffs).map((id) => (
              <option key={id} value={id}>
                {spec.labels[id]}
              </option>
            ))}
          </select>
        </label>
      </div>
      <div className="row apart">
        <b>对手动作权重</b>
        <button
          type="button"
          className="plain"
          onClick={() => onChange({ ...value, weights: settings.weights })}
        >
          恢复示例
        </button>
      </div>
      {Object.entries(weights).map(([id, weight]) => (
        <label key={id} className="weight">
          <span>{spec.labels[id]}</span>
          <input
            type="number"
            min={0}
            max={1000}
            required
            value={weight}
            aria-label={spec.labels[id] + '权重'}
            onChange={(e) =>
              onChange({ ...value, weights: { ...weights, [id]: Number(e.target.value) } })
            }
          />
          <small>{total ? Math.round((weight * 100) / total) + '%' : '—'}</small>
        </label>
      ))}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {result && (
        <>
          <div className="evResults">
            {result.ranking.map((r) => (
              <div key={r.choice} className={'row apart ' + (choice === r.choice ? 'accent' : '')}>
                <span>
                  {spec.labels[r.choice]}
                  {choice === r.choice ? ' · 已选' : ''}
                </span>
                <b>
                  {r.ev > 0 ? '+' : ''}
                  {r.ev} HP
                </b>
              </div>
            ))}
          </div>
          <p>
            与最高期望值相差 {result.gap} HP{result.within_margin ? '，在示例容差内' : ''}。
          </p>
          <details>
            <summary>查看已选动作的计算过程</summary>
            <p>
              {Object.entries(result.weights)
                .map(
                  ([id, n]) =>
                    spec.labels[id] + '（' + settings.payoffs[result.choice][id] + ' × ' + n + '）',
                )
                .join(' + ')}
              ，求和后除以总权重 {total}。
            </p>
          </details>
        </>
      )}
    </section>
  );
}
