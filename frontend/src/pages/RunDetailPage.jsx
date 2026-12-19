import {SecurityResults} from '../components/SecurityAssessment';
import { useEffect, useState, useRef, useCallback } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import {
  CheckCircle2, XCircle, Clock, Loader2, SkipForward, Zap,
  ChevronDown, ChevronUp, X, RefreshCw
} from 'lucide-react';
import { runsApi, connectRunSocket } from '../api/client.js';
import ArtifactControl from '../components/ArtifactControl';
import { Badge, Spinner, Alert, PageHeader } from '../components/ui.jsx';

const STATUS_ICONS = {
  pending:  <Clock size={13} style={{ color: 'var(--text-muted)' }} />,
  queued:   <Clock size={13} style={{ color: 'var(--warning)' }} />,
  running:  <Loader2 size={13} style={{ color: 'var(--info)', animation: 'spin 1s linear infinite' }} />,
  passed:   <CheckCircle2 size={13} style={{ color: 'var(--success)' }} />,
  failed:   <XCircle size={13} style={{ color: 'var(--failure)' }} />,
  skipped:  <SkipForward size={13} style={{ color: 'var(--text-muted)' }} />,
  healed:   <Zap size={13} style={{ color: 'var(--healed)' }} />,
  cancelled: <X size={13} style={{ color: 'var(--text-muted)' }} />,
};

const FAIL_KIND_LABELS = {
  locator: 'Locator failure',
  assertion: 'Assertion failure',
  network: 'Network error',
  timeout: 'Timeout reached',
  app_error: 'Application exception',
  environment: 'Environment failure',
  ai_generation: 'AI generation error',
};

function msToHuman(ms) {
  if (!ms) return '—';
  if (ms < 1000) return `${ms}ms`;
  if (ms < 60000) return `${(ms / 1000).toFixed(1)}s`;
  return `${Math.floor(ms / 60000)}m ${Math.round((ms % 60000) / 1000)}s`;
}

function StepResultRow({ step }) {
  const [open, setOpen] = useState(step.status === 'failed');

  const status = step.status || 'pending';
  const isFailed = status === 'failed';
  const isHealed = status === 'healed';

  return (
    <div
      style={{
        border: `1px solid ${isFailed ? 'var(--failure-border)' : isHealed ? 'var(--healed-border)' : 'var(--border-primary)'}`,
        borderRadius: 'var(--radius)',
        marginBottom: 6,
        overflow: 'hidden',
        background: 'var(--bg-card)',
      }}
    >
      <button
        onClick={() => setOpen(o => !o)}
        style={{
          width: '100%',
          display: 'flex',
          alignItems: 'center',
          gap: 10,
          padding: '10px 14px',
          background: isFailed ? 'var(--failure-bg)' : isHealed ? 'var(--healed-bg)' : 'var(--bg-card)',
          border: 'none',
          cursor: 'pointer',
          textAlign: 'left',
          transition: 'background var(--transition-fast)',
        }}
      >
        <span style={{ display: 'flex', alignItems: 'center', flexShrink: 0 }}>
          {STATUS_ICONS[status] || <Clock size={13} />}
        </span>

        <span
          className="font-mono text-xs text-muted"
          style={{ width: 22, flexShrink: 0 }}
        >
          #{step.order}
        </span>

        <span style={{ fontWeight: 500, fontSize: '0.8125rem', flex: 1, color: 'var(--text-primary)' }}>
          {step.title}
        </span>

        {step.failure_kind && (
          <span
            className="badge"
            style={{
              background: 'var(--failure-bg)',
              color: 'var(--failure)',
              borderColor: 'var(--failure-border)',
              fontSize: '0.65rem',
            }}
          >
            {FAIL_KIND_LABELS[step.failure_kind] || step.failure_kind}
          </span>
        )}

        {step.heal_attempts?.length > 0 && (
          <span
            className="badge"
            style={{
              background: 'var(--healed-bg)',
              color: 'var(--healed)',
              borderColor: 'var(--healed-border)',
              fontSize: '0.65rem',
            }}
          >
            <Zap size={10} /> {step.heal_attempts.length} repair attempts
          </span>
        )}

        <span className="font-mono text-xs text-muted" style={{ flexShrink: 0 }}>
          {msToHuman(step.duration_ms)}
        </span>

        {open ? (
          <ChevronUp size={13} style={{ color: 'var(--text-muted)' }} />
        ) : (
          <ChevronDown size={13} style={{ color: 'var(--text-muted)' }} />
        )}
      </button>

      {open && (
        <div
          style={{
            padding: '14px',
            borderTop: `1px solid ${isFailed ? 'var(--failure-border)' : 'var(--border-subtle)'}`,
            background: 'var(--bg-elevated)',
          }}
        >
          {/* Error Message */}
          {step.error_message && (
            <div
              style={{
                background: 'var(--failure-bg)',
                border: '1px solid var(--failure-border)',
                borderRadius: 'var(--radius-sm)',
                padding: '10px 12px',
                marginBottom: 12,
              }}
            >
              <div style={{ fontWeight: 600, fontSize: '0.75rem', color: 'var(--failure)', marginBottom: 4 }}>
                FAILURE ERROR
              </div>
              <code
                style={{
                  fontSize: '0.75rem',
                  color: 'var(--failure)',
                  display: 'block',
                  whiteSpace: 'pre-wrap',
                  wordBreak: 'break-all',
                  background: 'transparent',
                  border: 'none',
                  padding: 0,
                }}
              >
                {step.error_message}
              </code>
            </div>
          )}

          {/* AI Root-Cause Explanation */}
          {step.ai_explanation && (
            <div
              style={{
                background: 'var(--warning-bg)',
                border: '1px solid var(--warning-border)',
                borderRadius: 'var(--radius-sm)',
                padding: '10px 12px',
                marginBottom: 12,
              }}
            >
              <div style={{ fontWeight: 600, fontSize: '0.75rem', color: 'var(--warning)', marginBottom: 4 }}>
                AI ROOT CAUSE DIAGNOSIS
              </div>
              <p style={{ fontSize: '0.8125rem', color: 'var(--warning)', lineHeight: 1.5 }}>
                {step.ai_explanation}
              </p>
            </div>
          )}

          {/* Self-Heal Attempts */}
          {step.heal_attempts?.length > 0 && (
            <div style={{ marginBottom: 12 }}>
              <div style={{ fontWeight: 600, fontSize: '0.6875rem', color: 'var(--text-muted)', marginBottom: 6, textTransform: 'uppercase' }}>
                SELF-HEALING LOG
              </div>
              {step.heal_attempts.map((h) => (
                <div
                  key={h.id}
                  style={{
                    display: 'flex',
                    alignItems: 'flex-start',
                    gap: 10,
                    padding: '8px 10px',
                    background: h.validation_passed ? 'var(--success-bg)' : 'var(--failure-bg)',
                    border: `1px solid ${h.validation_passed ? 'var(--success-border)' : 'var(--failure-border)'}`,
                    borderRadius: 'var(--radius-sm)',
                    marginBottom: 4,
                    fontSize: '0.75rem',
                  }}
                >
                  {h.validation_passed ? (
                    <CheckCircle2 size={13} style={{ color: 'var(--success)', flexShrink: 0, marginTop: 1 }} />
                  ) : (
                    <XCircle size={13} style={{ color: 'var(--failure)', flexShrink: 0, marginTop: 1 }} />
                  )}
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div className="flex items-center gap-2">
                      <span style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{h.strategy}</span>
                      <span className="text-muted font-mono">· Confidence: {Math.round((h.confidence || 0) * 100)}%</span>
                    </div>
                    <div className="font-mono text-xs mt-1" style={{ color: 'var(--text-secondary)', wordBreak: 'break-all' }}>
                      <span style={{ color: 'var(--failure)' }}>{h.original_selector}</span>
                      {' → '}
                      <span style={{ color: 'var(--success)' }}>{h.proposed_selector}</span>
                    </div>
                    {h.notes && (
                      <div className="text-xs text-muted mt-1">{h.notes}</div>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}

          {/* Screenshots Captured for this Step */}
          {step.artifacts?.filter(a => a.kind === 'screenshot').length > 0 && (
            <div style={{ marginBottom: 10 }}>
              <div style={{ fontWeight: 600, fontSize: '0.6875rem', color: 'var(--text-muted)', marginBottom: 6, textTransform: 'uppercase' }}>
                SCREENSHOT EVIDENCE
              </div>
              <div className="flex gap-2" style={{ flexWrap: 'wrap' }}>
                {step.artifacts.filter(a => a.kind === 'screenshot').map(art => (
                  <ArtifactControl key={art.id} artifact={art}/>
                ))}
              </div>
            </div>
          )}

          {/* Stack Trace */}
          {step.stack_trace && (
            <details style={{ marginTop: 8 }}>
              <summary
                className="font-mono text-xs text-muted"
                style={{ cursor: 'pointer', padding: '4px 0' }}
              >
                View Stack Trace
              </summary>
              <pre className="code-block" style={{ maxHeight: 180, marginTop: 4 }}>
                {step.stack_trace}
              </pre>
            </details>
          )}

        {[['Browser console',step.console_errors],['Failed requests',step.failed_network_requests]].map(([label,items])=>
          items?.length>0 && <details key={label}><summary>{label} ({items.length})</summary><pre className="code-block">{items.map(item=>typeof item==='string'?item:JSON.stringify(item,null,2)).join('\n')}</pre></details>)}
        {/* Step Execution Logs */}
          {step.logs?.length > 0 && (
            <details style={{ marginTop: 6 }}>
              <summary
                className="font-mono text-xs text-muted"
                style={{ cursor: 'pointer', padding: '4px 0' }}
              >
                Execution Logs ({step.logs.length})
              </summary>
              <div
                style={{
                  background: '#090B0E',
                  border: '1px solid var(--border-primary)',
                  borderRadius: 'var(--radius-sm)',
                  padding: '8px 12px',
                  marginTop: 4,
                  maxHeight: 140,
                  overflow: 'auto',
                }}
              >
                {step.logs.map((log, i) => (
                  <div
                    key={i}
                    className="font-mono"
                    style={{ fontSize: '0.6875rem', color: '#9299A5', marginBottom: 2 }}
                  >
                    {typeof log === 'string' ? log : JSON.stringify(log)}
                  </div>
                ))}
              </div>
            </details>
          )}
        </div>
      )}
    </div>
  );
}

export default function RunDetailPage() {
  const { runId } = useParams();
  const navigate = useNavigate();
  const [run, setRun] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [cancelling, setCancelling] = useState(false);
  const [events,setEvents]=useState([]);
  const [connected,setConnected]=useState(false);
  const requestNumber=useRef(0);
  const fetchRun = useCallback(async () => {
    const ticket=++requestNumber.current;
    try {
      const updated=await runsApi.get(runId);
      if(ticket===requestNumber.current){setRun(updated);setError('');}
    } catch(e){if(ticket===requestNumber.current)setError(e.message);}
    finally{if(ticket===requestNumber.current)setLoading(false);}
  },[runId]);

  useEffect(()=>{
    setRun(null);setLoading(true);setEvents([]);setConnected(false);
    fetchRun();
    const counter=requestNumber;
    return ()=>{counter.current++;};
  },[fetchRun]);
  const active=run?.id===runId && ['queued','running'].includes(run.status);
  useEffect(()=>{
    if(!active)return;
    let alive=true;
    const socket=connectRunSocket(runId,msg=>{
      if(!alive || !/^(run|step|security)[.]/.test(msg.type || ''))return;
      setConnected(true);
      setEvents(items=>[...items.slice(-39),{type:msg.type,title:msg.title || msg.category,status:msg.status,time:new Date().toLocaleTimeString()}]);
      fetchRun();
    },()=>{if(alive)setConnected(false);});
    const timer=setInterval(fetchRun,3500);
    return ()=>{alive=false;clearInterval(timer);socket.close();};
  },[runId,active,fetchRun]);

  // The worker commits the terminal status before it commits the evidence files.
  const waitingForReports = ['passed','failed'].includes(run?.status) && !run?.artifacts?.some(a=>a.kind.startsWith('report_'));
  useEffect(()=>{
    if(!waitingForReports) return;
    const timers=[1000,3000,6500,12000,24000].map(delay=>setTimeout(fetchRun,delay));
    return ()=>timers.forEach(clearTimeout);
  },[waitingForReports,fetchRun]);

  const handleCancel = async () => {
    setCancelling(true);
    try {
      const updated = await runsApi.cancel(runId);
      setRun(updated);
    } catch (e) {
      setError(e.message);
    } finally {
      setCancelling(false);
    }
  };

  if (loading) {
    return (
      <div className="main-area">
        <div className="page-content" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          <div className="stat-grid">
            {[...Array(6)].map((_, i) => <div key={i} className="skeleton" style={{ height: 60, borderRadius: 6 }} />)}
          </div>
        </div>
      </div>
    );
  }

  if (!run && error) {
    return (
      <div className="main-area">
        <div className="page-content">
          <Alert type="error">{error}</Alert>
        </div>
      </div>
    );
  }

  const total = run?.total_steps || 0;
  const passed = run?.passed_steps || 0;
  const failed = run?.failed_steps || 0;
  const healed = run?.healed_steps || 0;
  const skipped = run?.step_results?.filter(step=>step.status==='skipped').length || 0;
  const passRate = total > 0 ? Math.round((passed / total) * 100) : 0;
  const isActive = run?.status === 'running' || run?.status === 'queued';

  const artifacts = run?.artifacts || [];

  return (
    <div className="main-area">
      <PageHeader
        title={`Run ${runId.slice(0, 8)}…`}
        subtitle={
          <span className="flex items-center gap-2">
            {run?.security_assessment && !run.test_plan_id && run.status === 'passed'
              ? <span>Assessment completed</span> : <Badge status={run?.status} />}
            <span className="text-muted">·</span>
            <span className="text-xs text-muted font-mono">{run?.browser || 'chromium'}</span>
            <span className="text-muted">·</span>
            <span className="text-xs text-muted font-mono">{run?.viewport_width}×{run?.viewport_height}</span>
          </span>
        }
        back={() => navigate(`/projects/${run?.project_id}`)}
        actions={
          <div className="flex gap-2">
            {isActive && (
              <button
                className="btn btn-danger btn-sm"
                onClick={handleCancel}
                disabled={cancelling}
              >
                {cancelling ? <Spinner size="sm" /> : <><X size={12} /> Abort Execution</>}
              </button>
            )}
            <button className="btn btn-secondary btn-sm" onClick={fetchRun}>
              <RefreshCw size={12} /> Refresh
            </button>
          </div>
        }
      />

      <div className="page-content">
        {error && <Alert type="error" style={{ marginBottom: 16 }}>{error}</Alert>}

        <section className="run-overview"><span>{isActive?'EXECUTION MONITOR':'EXECUTION REPORT'}</span>
          <h2>{isActive ? (run?.status==='queued'?'Waiting for a worker':'Test in progress') : 'Run '+run?.status}</h2>
          <p>{run?.step_results?.find(s=>s.status==='running')?.title || (total ? passed+' of '+total+' steps passed' : 'Awaiting step results')}</p>
          {run?.step_results?.length>0 && <div className="step-track">{run.step_results.map(step=><i className={'segment-'+step.status} title={step.title+' · '+step.status} key={step.id}/>)}</div>}
        </section>
        {isActive && <p role="status" className="generation-status"><Spinner size="sm"/>{connected?'Live stream connected':'Checking execution status'}</p>}
        {events.length>0 && <section className="event-console" aria-label="Execution events"><h2>Execution events</h2>{events.slice(-6).map((ev,i)=><div key={i}><time>{ev.time}</time><span>{ev.title || ev.type}</span><strong>{ev.status}</strong></div>)}</section>}
        <dl className="ledger-stats report-stats">{[['Steps',total],['Passed',passed],['Failed',failed],['Skipped',skipped],['Healed',healed],['Pass rate',total?passRate+'%':'—'],['Duration',msToHuman(run?.duration_ms)]].map(([label,value])=><div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
        {run?.verification && <section aria-label="Functional verification">
          <h2>Functional assertions</h2>
          <p>{run.verification.functional_assertions_passed} passed · {run.verification.functional_assertions_failed} failed · {run.verification.navigation_passed} successful navigations</p>
        </section>}
        {/* Global Error Banner */}
        {run?.error_message && (
          <Alert type="error" style={{ marginBottom: 16 }}>
            {run.error_message}
          </Alert>
        )}

        {/* Ordered Step Results Section */}
        <div className="flex items-center justify-between mb-3">
          <h2 style={{ fontSize: '0.875rem', fontWeight: 600 }}>
            Execution Step Results {run?.step_results?.length > 0 && `(${run.step_results.length})`}
          </h2>
          <span className="text-xs text-muted">
            Ordered sequence of user interactions and assertions
          </span>
        </div>

        {(!run?.step_results || run.step_results.length === 0) ? (
          <div
            style={{
              padding: '36px',
              textAlign: 'center',
              border: '1px dashed var(--border-primary)',
              borderRadius: 'var(--radius)',
              color: 'var(--text-muted)',
              fontSize: '0.8125rem',
            }}
          >
            {isActive ? 'Waiting for Playwright worker to dispatch initial step…' : 'No step results recorded.'}
          </div>
        ) : (
          run.step_results.map((step, idx) => (
            <StepResultRow key={step.id || idx} step={step} index={idx} />
          ))
        )}

        <SecurityResults assessment={run?.security_assessment}/>
        {/* Artifacts & Evidence Gallery */}
        {artifacts.length>0 && <section className="evidence-gallery"><h2>Artifacts &amp; reports</h2><div>{artifacts.map(art=><ArtifactControl key={art.id} artifact={art}/>)}</div></section>}
      </div>
    </div>
  );
}
