import { useEffect, useState } from 'react';
import { autonomousApi } from '../api/client';
import { Spinner } from './ui.jsx';

export default function StrategyReview({ projectId, onApproved }) {
  const [strategy, setStrategy] = useState(null);
  const [cases, setCases] = useState([]);
  const [validation, setValidation] = useState([]);
  const [choices, setChoices] = useState([]);
  const [edit, setEdit] = useState(null);
  const [busy, setBusy] = useState(true);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  function load(s) {
    setStrategy(s);
    setCases(s?.review?.cases || s?.cases || []);
    setValidation(s?.validation || []);
    setChoices((s?.cases || []).map((_, i) => s.review?.approved.includes(i) ? 'approved' : s.review?.rejected.includes(i) ? 'rejected' : 'undecided'));
    setEdit(null);
  }
  useEffect(() => {
    let alive = true;
    autonomousApi.latest(projectId).then(s => { if (alive) load(s); })
      .catch(e => { if (alive) setError(e.message); }).finally(() => { if (alive) setBusy(false); });
    return () => { alive = false; };
  }, [projectId]);

  async function perform(fn) {
    setBusy(true); setError(''); setMessage('');
    try { await fn(); } catch (e) { setError(e.message); } finally { setBusy(false); }
  }
  function choose(indices, value) {
    setChoices(old => old.map((v, i) => indices.includes(i) ? value : v));
  }
  const indices = choice => choices.flatMap((v, i) => v === choice ? [i] : []);
  const payload = () => ({ cases, approved: indices('approved'), rejected: indices('rejected') });
  const call = (action, body) => autonomousApi.review(projectId, strategy.id, action, body);
  function applyEdit() {
    return perform(async () => {
      const next = [...cases]; next[edit.index] = JSON.parse(edit.value);
      const results = await call('validate', { cases: next });
      setCases(next); setValidation(results); setEdit(null);
      setChoices(old => old.map((v, i) => i === edit.index || results[i].status !== 'VALID' && v === 'approved' ? 'undecided' : v));
    });
  }
  return <section className="card" style={{padding: 24}} aria-label="Autonomous strategy">
    <h2>Plan from project evidence</h2>
    <p className="text-muted">Generate a strategy from Project Intelligence, review what each check proves, then run your approved plan.</p>
    {error && <p role="alert">{error}</p>}
    {message && <p role="status">{message}</p>}
    <button className="btn btn-secondary" disabled={busy || edit !== null} onClick={() => perform(async () => load(await autonomousApi.generate(projectId)))}>
      {busy ? <Spinner size="sm"/> : strategy ? 'Generate another strategy' : 'Generate strategy'}
    </button>
    {strategy && <fieldset disabled={busy} style={{border:0, padding:0, marginTop:18}}>
      <p>{cases.length} proposals · {validation.filter(v => v.status === 'VALID').length} valid · {indices('approved').length} selected</p>
      {[...new Set(cases.map(c => typeof c.category === 'string' ? c.category : 'unclassified'))].map(category => {
        const members = cases.map((c,i) => ({c,i})).filter(({c}) => (typeof c.category === 'string' ? c.category : 'unclassified') === category);
        const valid = members.filter(({i}) => validation[i].status === 'VALID').map(({i}) => i);
        return <section key={category} style={{marginTop:20}}>
          <h3 style={{textTransform:'capitalize'}}>{category}</h3>
          <div className="flex gap-2"><button className="btn btn-sm btn-secondary" disabled={!valid.length} onClick={() => choose(valid,'approved')}>Approve valid cases</button>
          <button className="btn btn-sm btn-secondary" onClick={() => choose(members.map(m => m.i),'rejected')}>Reject category</button></div>
          {members.map(({c,i}) => <article key={i} style={{borderBottom:'1px solid var(--border-subtle)',padding:'14px 0'}}>
            <strong>{typeof c.objective === 'string' ? c.objective : 'Incomplete proposal'}</strong>
            <p>{validation[i].status} · {String(c.priority || 'unknown')} priority · {String(c.risk || 'unknown')} risk</p>
            <p>{typeof c.expected === 'string' && c.expected}</p>
            {validation[i].note && <p>{validation[i].note}</p>}
            {validation[i].reasons.map((r,j) => <p key={j}>{r}</p>)}
            <details><summary>Steps and evidence</summary><ol>{Array.isArray(c.steps) && c.steps.map((ref,j) => {
              const op = strategy.evidence.operations[ref];
              return <li key={j}>{String(ref)} · {op ? op.route + ' · ' + op.label : 'Unknown evidence'}</li>;
            })}</ol><pre style={{whiteSpace:'pre-wrap'}}>{JSON.stringify(c,null,2)}</pre></details>
            <div className="flex gap-2 mt-2"><select className="input" aria-label={'Decision for case '+(i+1)} value={choices[i]} onChange={e => choose([i],e.target.value)}>
              <option value="undecided">Undecided</option><option value="approved" disabled={validation[i].status !== 'VALID'}>Approved</option>
              <option value="rejected">Rejected</option></select>
              <button className="btn btn-sm btn-secondary" onClick={() => setEdit({index:i,value:JSON.stringify(c,null,2)})}>Edit case</button></div>
            {edit?.index === i && <div><textarea className="textarea" aria-label="Proposed case JSON" rows={12} value={edit.value} onChange={e => setEdit({...edit,value:e.target.value})}/>
              <button className="btn btn-secondary" onClick={applyEdit}>Validate changes</button> <button className="btn btn-secondary" onClick={() => setEdit(null)}>Cancel</button></div>}
          </article>)}</section>;
      })}
      <details className="mt-3"><summary>Available evidence and coverage gaps</summary>
      <ul>{strategy.gaps.map((g,i) => <li key={i}>{g}</li>)}</ul>
      {Object.entries(strategy.evidence.operations).map(([id,op]) => <div key={id}>{id} · {op.route} · {op.label}</div>)}</details>
      <div className="flex gap-2 mt-3"><button className="btn btn-secondary" disabled={edit !== null} onClick={() => perform(async () => {
        await call('save',payload()); setMessage('Review saved.');
      })}>Save review</button><button className="btn btn-primary" disabled={!indices('approved').length || edit !== null}
        onClick={() => perform(async () => onApproved((await call('approve',payload())).id))}>Create approved plan</button></div>
    </fieldset>}
  </section>;
}
