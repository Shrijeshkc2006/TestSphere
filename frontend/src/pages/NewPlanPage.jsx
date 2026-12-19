import StrategyReview from '../components/StrategyReview';
import PlanFilm from '../components/PlanFilm';
import BrowserSimulation from '../components/BrowserSimulation';
import { useState, useRef, useEffect } from 'react';
import { useParams, useNavigate, Link } from 'react-router-dom';
import {
  Sparkles, FileText, CheckCircle2,
  Plus, Trash2, ArrowRight, ShieldCheck
} from 'lucide-react';
import { plansApi, projectAnalysisApi } from '../api/client.js';
import { readPreferences } from '../api/preferences';
import { Alert, Spinner, PageHeader } from '../components/ui.jsx';

const ACTION_TYPES = [
  'navigate', 'click', 'fill', 'select', 'check', 'uncheck',
  'assert_text', 'assert_visible', 'assert_url', 'wait', 'screenshot',
];

function StepRow({ step, index, onChange, onDelete }) {
  return (
    <div
      style={{
        border: '1px solid var(--border-primary)',
        borderRadius: 'var(--radius)',
        padding: '12px 14px',
        marginBottom: 8,
        background: 'var(--bg-elevated)',
      }}
    >
      <div className="flex items-center justify-between mb-2">
        <span
          style={{
            fontSize: '0.6875rem',
            fontWeight: 600,
            color: 'var(--accent)',
            background: 'var(--accent-bg)',
            padding: '2px 8px',
            borderRadius: 'var(--radius-sm)',
            border: '1px solid var(--accent-border)',
            fontFamily: 'var(--font-mono)',
          }}
        >
          Step {step.order}
        </span>
        <button
          className="btn-icon"
          onClick={() => onDelete(index)}
          title="Remove step"
          style={{ color: 'var(--failure)', width: 22, height: 22 }}
        >
          <Trash2 size={12} />
        </button>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
        <div className="form-group">
          <label className="form-label">Step Title</label>
          <input
            className="input"
            value={step.title}
            onChange={e => onChange(index, 'title', e.target.value)}
          />
        </div>
        <div className="form-group">
          <label className="form-label">Action Type</label>
          <select
            className="select"
            value={step.action_type}
            onChange={e => onChange(index, 'action_type', e.target.value)}
          >
            {ACTION_TYPES.map(a => <option key={a} value={a}>{a}</option>)}
          </select>
        </div>
        <div className="form-group">
          <label className="form-label">Selector</label>
          <input
            className="input font-mono text-xs"
            placeholder="#id, [data-testid], button:has-text('Submit')"
            value={step.selector || ''}
            onChange={e => onChange(index, 'selector', e.target.value)}
          />
        </div>
        <div className="form-group">
          <label className="form-label">Value / Expected Assertion</label>
          <input
            className="input font-mono text-xs"
            placeholder="Text to fill or expected assertion value"
            value={(['assert_url','assert_text'].includes(step.action_type) ? step.assertion : step.value) || ''}
            onChange={e => onChange(index, ['assert_url','assert_text'].includes(step.action_type) ? 'assertion' : 'value', e.target.value)}
          />
        </div>
      </div>
    </div>
  );
}

export default function NewPlanPage() {
  const { projectId } = useParams();
  const navigate = useNavigate();
  const [mode, setMode] = useState('auto');
  const [name, setName] = useState('');
  const [requirements, setRequirements] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [generatedPlan, setGeneratedPlan] = useState(null);
  const [steps, setSteps] = useState([]);
  const [projectAnalysis, setProjectAnalysis] = useState(null);
  const generatingRef = useRef(false);

  useEffect(() => {
    let alive = true;
    projectAnalysisApi.getLatest(projectId)
      .then((res) => { if (alive) setProjectAnalysis(res); })
      .catch(() => {});
    return () => { alive = false; };
  }, [projectId]);

  const handleGenerate = async () => {
    if (generatingRef.current || loading) return;
    if (requirements.trim().length < 10) {
      setError('Describe the journey in at least 10 characters.');
      return;
    }
    generatingRef.current = true;
    setError('');
    setLoading(true);
    try {
      const plan = await plansApi.generate({
        project_id: projectId,
        requirements,
        name: name || undefined,
      });
      setGeneratedPlan(plan);
      setSteps(plan.steps.map(s => ({ ...s })));
      setName(plan.name);
    } catch (e) {
      if (e.status === 429) {
        setError(e.message || 'AI rate or quota limit exceeded (429). Please wait before retrying; your existing plans and draft input are preserved.');
      } else if (e.status === 503) {
        setError(e.message || 'AI service is temporarily unavailable or not configured (503). Check your backend AI configuration and retry; your draft input is preserved.');
      } else if (e.status === 504) {
        setError(e.message || 'AI generation timed out (504). Try narrowing your requirements or retrying shortly; your draft input is preserved.');
      } else if (e.status === 502) {
        setError(e.message || 'AI returned an invalid response or connectivity failure (502). Please verify your connection and retry.');
      } else {
        setError(e.message);
      }
    } finally {
      generatingRef.current = false;
      setLoading(false);
    }
  };

  const handleCreateManual = async () => {
    if (!name.trim()) {
      setError('Plan name is required.');
      return;
    }
    setError('');
    setLoading(true);
    try {
      const defaults=readPreferences();
      const plan = await plansApi.create({
        project_id: projectId,
        name,
        requirements: requirements || undefined,
        steps: steps.map(s => ({
          order: s.order,
          title: s.title,
          action_type: s.action_type,
          selector: s.selector,
          value: s.value,
          assertion: s.assertion,
          description: s.description,
          timeout_ms: s.timeout_ms ?? defaults.timeout_ms,
          retry_count: s.retry_count ?? defaults.retry_count,
          is_sensitive: s.is_sensitive ?? false,
        })),
      });
      navigate(`/plans/${plan.id}`);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  };

  const handleStepChange = (idx, field, value) => {
    setSteps(prev => prev.map((s, i) => i === idx ? { ...s, [field]: value } : s));
  };

  const handleDeleteStep = (idx) => {
    setSteps(prev => prev.filter((_, i) => i !== idx).map((s, i) => ({ ...s, order: i + 1 })));
  };

  const handleAddStep = () => {
    setSteps(prev => [
      ...prev,
      {
        order: prev.length + 1,
        title: 'New test step',
        action_type: 'click',
        selector: '',
        value: '',
      },
    ]);
  };

  return (
    <div className="main-area">
      <PageHeader
        title="New Test Plan"
        subtitle="Generate a strategy from project evidence or write your own test."
        back={() => navigate(`/projects/${projectId}`)}
      />

      <div className="page-content"><div className="plan-studio" style={mode === 'auto' ? {gridTemplateColumns: 'minmax(0, 1fr)'} : undefined}><div>
        {/* Generation Mode Selector */}
        <div className="plan-switch flex gap-2 mb-5">
          {[
            { id: 'auto', icon: ShieldCheck, label: 'Autonomous strategy' },
            { id: 'ai', icon: Sparkles, label: 'Write a requirement' },
            { id: 'manual', icon: FileText, label: 'Build steps manually' },
          ].map(m => {
            const Icon = m.icon;
            const isSelected = mode === m.id;
            return (
              <button
                key={m.id}
                onClick={() => setMode(m.id)}
                className={`btn btn-sm ${isSelected ? 'btn-primary' : 'btn-secondary'}`}
              >
                <Icon size={14} />
                <span>{m.label}</span>
              </button>
            );
          })}
        </div>

        {mode === 'auto' ? <StrategyReview key={projectId} projectId={projectId} onApproved={id => navigate(`/plans/${id}`)} /> : <div className="card" style={{ padding: '24px' }}>
          {error && <Alert type="error" style={{ marginBottom: 16 }}>{error}</Alert>}

          {/* Plan Name */}
          <div className="form-group mb-5">
            <label className="form-label" htmlFor="plan-name">
              Plan Title {mode === 'manual' && '*'}
            </label>
            <input
              id="plan-name"
              className="input"
              placeholder={mode === 'ai' ? 'Leave blank to let AI suggest a concise name' : 'e.g. User Authentication Flow'}
              value={name}
              onChange={e => setName(e.target.value)}
            />
          </div>

          {/* AI Mode */}
          {mode === 'ai' && !generatedPlan && (
            <>
              <div className="form-group mb-4">
                <label className="form-label" htmlFor="requirements">
                  What should the browser test?
                </label>
                <p className="text-xs text-muted mb-2">
                  Describe the action and the result you expect.
                </p>
                {!requirements && <button type="button" className="example-prompt" onClick={()=>setRequirements('Open the checkout page, click Place order, and verify that Order confirmed is visible.')}>Use checkout example ↗</button>}
                <textarea
                  id="requirements"
                  className="textarea brief-input"
                  rows={6}
                  placeholder="A customer can place an order from checkout and see an order confirmation."
                  value={requirements}
                  onChange={e => setRequirements(e.target.value)}
                />
              </div>

              <button
                className="btn btn-primary"
                disabled={loading || !requirements.trim()}
                onClick={handleGenerate}
              >
                {loading ? (
                  <>
                    <Spinner size="sm" />
                    <span>Synthesizing Test Plan…</span>
                  </>
                ) : (
                  <>
                    <Sparkles size={14} />
                    <span>Generate Test Plan</span>
                  </>
                )}
              </button>
            </>
          )}

          {/* AI Generated Plan Review */}
          {mode === 'ai' && generatedPlan && (
            <div>
              <div
                style={{
                  background: 'var(--success-bg)',
                  border: '1px solid var(--success-border)',
                  borderRadius: 'var(--radius)',
                  padding: '12px 14px',
                  marginBottom: 16,
                  display: 'flex',
                  alignItems: 'flex-start',
                  gap: 10,
                }}
              >
                <CheckCircle2 size={16} style={{ color: 'var(--success)', flexShrink: 0, marginTop: 1 }} />
                <div>
                  <div style={{ fontWeight: 600, fontSize: '0.8125rem', color: 'var(--success)' }}>
                    {generatedPlan.ai_assumptions?.some(a=>/demo smoke test plan|fallback/i.test(a)) ? 'Fallback smoke plan' : 'Generated plan'} · {generatedPlan.total_test_cases || generatedPlan.test_cases?.length || 0} test cases · {generatedPlan.steps?.length || 0} steps
                  </div>
                  {generatedPlan.ai_assumptions?.length > 0 && (
                    <ul style={{ marginTop: 6, paddingLeft: 16 }}>
                      {generatedPlan.ai_assumptions.map((a, i) => (
                        <li key={i} className="text-xs text-muted">Assumption: {a}</li>
                      ))}
                    </ul>
                  )}
                  {generatedPlan.ai_warnings?.length > 0 && (
                    <ul style={{ marginTop: 4, paddingLeft: 16 }}>
                      {generatedPlan.ai_warnings.map((w, i) => (
                        <li key={i} className="text-xs" style={{ color: 'var(--warning)' }}>⚠ {w}</li>
                      ))}
                    </ul>
                  )}
                </div>
              </div>

              {generatedPlan.test_cases?.length > 0 && (
                <div style={{ marginBottom: 16 }}>
                  <h3 style={{ fontSize: '0.875rem', fontWeight: 600, marginBottom: 8 }}>
                    Generated Test Cases ({generatedPlan.total_test_cases || generatedPlan.test_cases.length})
                  </h3>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 8, maxHeight: 320, overflowY: 'auto', paddingRight: 4 }}>
                    {generatedPlan.test_cases.map((tc, i) => (
                      <div key={tc.id || i} style={{ border: '1px solid var(--border-primary)', borderRadius: 'var(--radius)', padding: '10px 12px', background: 'var(--bg-elevated)' }}>
                        <div className="flex items-center justify-between gap-2 mb-1">
                          <span style={{ fontWeight: 600, fontSize: '0.8125rem' }}>
                            <code style={{ marginRight: 6, color: 'var(--accent)' }}>{tc.id}</code>
                            {tc.name}
                          </span>
                          <span className="text-xs font-mono text-muted">
                            {tc.test_type} · {tc.category} · {tc.priority}
                          </span>
                        </div>
                        {tc.description && <p className="text-xs text-muted" style={{ marginBottom: 4 }}>{tc.description}</p>}
                        {tc.expected_result && (
                          <div className="text-xs" style={{ color: 'var(--success)' }}>
                            Expected: {tc.expected_result}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              )}

              <h3 style={{ fontSize: '0.875rem', fontWeight: 600, marginBottom: 10 }}>
                Synthesized Steps ({steps.length})
              </h3>

              <div style={{ marginBottom: 16 }}>
                {steps.map((step, idx) => (
                  <StepRow
                    key={idx}
                    step={step}
                    index={idx}
                    onChange={handleStepChange}
                    onDelete={handleDeleteStep}
                  />
                ))}
              </div>

              <div className="flex items-center justify-between">
                <button className="btn btn-secondary btn-sm" onClick={handleAddStep}>
                  <Plus size={13} /> Add Step
                </button>
                <button
                  className="btn btn-primary btn-sm"
                  disabled={loading || !steps.length || !name.trim()}
                  onClick={() => name===generatedPlan.name && JSON.stringify(steps)===JSON.stringify(generatedPlan.steps) ? navigate(`/plans/${generatedPlan.id}`) : handleCreateManual()}
                >
                  {name===generatedPlan.name && JSON.stringify(steps)===JSON.stringify(generatedPlan.steps) ? 'Inspect & approve plan' : 'Save edited copy'} <ArrowRight size={13} />
                </button>
              </div>
            </div>
          )}

          {/* Manual Step Builder */}
          {mode === 'manual' && (
            <div>
              <div className="form-group mb-4">
                <label className="form-label" htmlFor="manual-req">
                  Description / Goal
                </label>
                <textarea
                  id="manual-req"
                  className="textarea"
                  rows={2}
                  placeholder="Optional context for this test plan"
                  value={requirements}
                  onChange={e => setRequirements(e.target.value)}
                />
              </div>

              <div className="flex items-center justify-between mb-3">
                <h3 style={{ fontSize: '0.875rem', fontWeight: 600 }}>Test Steps ({steps.length})</h3>
                <button className="btn btn-secondary btn-sm" onClick={handleAddStep}>
                  <Plus size={13} /> Add Step
                </button>
              </div>

              {steps.length === 0 ? (
                <div
                  style={{
                    padding: '24px',
                    textAlign: 'center',
                    border: '1px dashed var(--border-primary)',
                    borderRadius: 'var(--radius)',
                    color: 'var(--text-muted)',
                    fontSize: '0.8125rem',
                    marginBottom: 16,
                  }}
                >
                  Click "Add Step" to define ordered actions and assertions.
                </div>
              ) : (
                <div style={{ marginBottom: 16 }}>
                  {steps.map((step, idx) => (
                    <StepRow
                      key={idx}
                      step={step}
                      index={idx}
                      onChange={handleStepChange}
                      onDelete={handleDeleteStep}
                    />
                  ))}
                </div>
              )}

              <button
                className="btn btn-primary"
                disabled={loading || !name.trim() || steps.length === 0}
                onClick={handleCreateManual}
              >
                {loading ? <Spinner size="sm" /> : 'Create Test Plan'}
              </button>
            </div>
          )}
        </div>}</div>
        {mode==='ai' ? <div className="studio-monitor">
          {projectAnalysis && (
            <div
              className="card"
              data-testid="intelligence-linked-banner"
              style={{ padding: '12px 14px', marginBottom: 12, background: 'var(--bg-elevated)' }}
            >
              <div className="flex items-center justify-between gap-2 mb-1">
                <span className="text-xs flex items-center gap-1.5" style={{ color: 'var(--success)', fontWeight: 600 }}>
                  <ShieldCheck size={14} /> Project Intelligence Active
                </span>
                <Link to={`/projects/${projectId}/analysis`} className="text-xs font-mono" style={{ color: 'var(--accent)' }}>
                  View Dashboard
                </Link>
              </div>
              <div className="text-xs text-muted">
                {projectAnalysis.analysis_data?.overview?.counts?.live_pages ?? 0} live routes ·{' '}
                {projectAnalysis.analysis_data?.overview?.counts?.unique_selectors ?? 0} unique selectors ·{' '}
                {projectAnalysis.analysis_data?.overview?.counts?.api_endpoints ?? 0} APIs indexed. Relevant context is selected per requirement in 1 AI call.
              </div>
            </div>
          )}
          <PlanFilm key={generatedPlan?.id || 'example'} plan={generatedPlan} steps={steps}/>
          {loading && <p role="status" className="generation-status"><Spinner size="sm"/> Requesting your plan…</p>}
          {!generatedPlan && <details className="console-demo">
            <summary>Try the example in a browser simulation</summary>
            <BrowserSimulation />
          </details>}
        </div> : mode === 'auto' ? null : <aside className="plan-outline"><span>PLAN OUTLINE</span><h2>{name || 'Untitled plan'}</h2>
          {steps.length ? <ol>{steps.map((s,i)=><li key={i}><strong>{s.title}</strong><small>{s.action_type}</small></li>)}</ol> : <p>{mode==='ai'?'Generated steps will appear here for review.':'Add a step to start building your browser journey.'}</p>}
        </aside>}</div></div>
    </div>
  );
}
