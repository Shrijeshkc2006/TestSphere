import {useEffect, useState} from 'react';
import {runsApi} from '../api/client';

export function SecuritySetup({project, analysis, plans, onRun}) {
  const [catalog,setCatalog] = useState({});
  const [selected,setSelected] = useState([]);
  const [plan,setPlan] = useState('');
  const [error,setError] = useState('');
  const [busy,setBusy] = useState(false);
  useEffect(() => {
    let active = true;
    runsApi.securityCategories().then(entries => {
      if (active) { setCatalog(entries); setSelected(Object.keys(entries)); }
    }).catch(e => { if(active) setError(e.message); });
    return () => { active=false; };
  },[project.id]);
  async function start() {
    setBusy(true); setError('');
    try {
      const run = await runsApi.create({project_id:project.id, security_analysis_id:analysis.id,
        security_categories:selected, test_plan_id:plan || null});
      onRun(run.id);
    } catch(e) { setError(e.message); setBusy(false); }
  }
  return <section className="card" style={{padding:20}}>
    <h2>Security assessment</h2>
    <p>Inspect evidence saved by Project Intelligence. The assessment makes zero requests to the target.</p>
    {!analysis && <p>Run Project Intelligence before starting an assessment.</p>}
    {analysis && !analysis.analysis_data?.baseline_security_evidence && <p>This snapshot predates response capture. Re-run Project Intelligence to collect current evidence.</p>}
    {error && <p role="alert">{error}</p>}
    <fieldset disabled={busy} style={{margin:'16px 0',padding:12}}>
      <legend>Approved inspection categories</legend>
      {Object.entries(catalog).map(([id,label])=><label key={id} style={{display:'block',padding:4}}>
        <input type="checkbox" checked={selected.includes(id)} onChange={e=>setSelected(old=>e.target.checked?[...old,id]:old.filter(k=>k!==id))}/> {label}
      </label>)}
    </fieldset>
    <label className="form-label" htmlFor="with-functional">Include functional execution</label>
    <select className="input" id="with-functional" value={plan} disabled={busy} onChange={e=>setPlan(e.target.value)}>
      <option value="">Security assessment alone</option>{plans.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}
    </select>
    {plan && <p>The selected functional plan will run its approved browser steps against the project target.</p>}
    <button className="btn btn-primary mt-3" disabled={busy || !analysis || !selected.length} onClick={start}>
      {busy?'Starting…':'Approve and run selected checks'}
    </button>
  </section>;
}

export function SecurityResults({assessment}) {
  const [filter,setFilter]=useState('');
  if (!assessment) return null;
  const data=assessment.result;
  const findings=(data?.findings || []).filter(f=>!filter || f.verification_status===filter);
  return <section className="card" style={{padding:20,marginBottom:16}}>
    <h2>Security assessment</h2>
    <p role="status">{assessment.completed} of {assessment.selected.length} categories inspected</p>
    {data && <>
      <p>{data.checks_performed} recorded checks · {data.states.CONFIRMED} confirmed · {data.states.POTENTIAL} potential · {data.states.NEEDS_REVIEW} need review · {data.states.NOT_TESTED} untested</p>
      <p>{data.notice}</p>
      <label className="form-label" htmlFor="security-state">Filter by verification status</label>
      <select className="input" id="security-state" value={filter} onChange={e=>setFilter(e.target.value)}>
        <option value="">All results</option>{Object.keys(data.states).map(s=><option key={s}>{s}</option>)}
      </select>
      {Object.keys(data.categories).map(category=>{
        const rows=findings.filter(f=>f.category===category);
        return rows.length>0 && <details key={category} style={{padding:'10px 0'}}>
          <summary>{category} · {rows.length}</summary>
          {rows.map(f=><article key={f.id} style={{margin:'10px 0',borderTop:'1px solid var(--border-subtle)'}}>
            <strong>{f.title}</strong><p>{f.verification_status} · {f.severity} · {f.affected_url || f.component}</p>
            <p>{f.evidence}</p>{f.potential_impact && <p>{f.potential_impact}</p>}
            {f.recommended_remediation && <p>{f.recommended_remediation}</p>}
            {f.reproduction_steps.length>0 && <details><summary>Verify the evidence</summary><ol>{f.reproduction_steps.map((s,i)=><li key={i}>{s}</li>)}</ol></details>}
          </article>)}
        </details>;
      })}
    </>}
  </section>;
}
