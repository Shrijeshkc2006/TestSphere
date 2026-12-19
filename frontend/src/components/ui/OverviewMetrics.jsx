import { useId, useState } from "react";
import { ArrowUpRight, Clock3, Folder, Layers3, WandSparkles } from "lucide-react";
import { Link } from "react-router-dom";
import { apiDate } from "../../api/time";

const format = new Intl.NumberFormat();
const colors = ["#aeb9ff", "#ffae7c", "#687383"];

function duration(ms) {
  if (ms == null) return "—";
  return ms < 1000 ? ms + " ms" : (ms / 1000).toFixed(1) + " s";
}

function RunChart({ runs }) {
  const [metric, setMetric] = useState("Steps");
  const id = useId();
  const points = [...runs].reverse().filter(run => metric === "Steps" || run.duration_ms != null)
    .map(run => ({ run, value: metric === "Steps" ? run.total_steps : run.duration_ms / 1000 }));
  const max = Math.max(1, ...points.map(p => p.value));
  const chart = points.map((p, i) => ({
    ...p, x: points.length === 1 ? 300 : 10 + 580 * i / (points.length - 1),
    y: 134 - 120 * p.value / max,
  }));
  const path = chart.map(({x,y}, i) => (i ? "L" : "M") + x + " " + y).join(" ");
  const latest = chart.at(-1);
  const date = p => apiDate(p.run.created_at).toLocaleDateString(undefined, {month:"short", day:"numeric"});
  return <section className="ob-panel ob-activity">
    <div className="ob-heading"><h2>Run activity</h2><div className="ob-switch" aria-label="Chart metric">
      {["Steps","Duration"].map(m => <button key={m} aria-pressed={m === metric} onClick={() => setMetric(m)}>{m}</button>)}
    </div></div>
    <div className="ob-number">{latest ? metric === "Steps" ? format.format(latest.value) : duration(latest.run.duration_ms) : "—"}</div>
    <div className="ob-caption">{metric === "Steps" ? "Steps in latest run" : "Latest recorded duration"}</div>
    <div className="ob-plot">
      <svg viewBox="0 0 600 148" preserveAspectRatio="none" role="img" aria-label={metric + " across recent runs, oldest first"}>
        <defs><linearGradient id={id} x1="0" y1="0" x2="0" y2="1"><stop stopColor="#a5adff" stopOpacity=".62"/><stop offset="1" stopColor="#7985ff" stopOpacity=".04"/></linearGradient></defs>
        {[16,76,136].map(y => <path key={y} d={'M0 '+y+'H600'} stroke="#ffffff24" strokeDasharray="3 6"/>)}
        {chart.length > 1 && <><path d={path+' L'+latest.x+' 148 L'+chart[0].x+' 148 Z'} fill={'url(#'+id+')'}/><path d={path} fill="none" stroke="#c5ccff" strokeWidth="2.5" vectorEffect="non-scaling-stroke"/></>}
        {chart.map(p => <circle key={p.run.id} cx={p.x} cy={p.y} r="3.5" fill="#e2e5ff"><title>{date(p)} · {p.value} {metric === "Steps" ? "steps" : "seconds"}</title></circle>)}
      </svg>
      {!latest && <span>{runs.length ? "No durations recorded yet" : "Your first run will appear here"}</span>}
    </div>
    <div className="ob-axis"><span>{latest && date(chart[0])}</span><span>{points.length} recent {points.length === 1 ? "run" : "runs"}</span><span>{chart.length > 1 && date(latest)}</span></div>
  </section>;
}

function OutcomeGauge({ stats }) {
  const counts = [stats.total_passed, stats.total_failed, stats.total_runs - stats.total_passed - stats.total_failed];
  const ends = counts.map((_, i) => counts.slice(0,i+1).reduce((a,b) => a+b,0));
  return <section className="ob-panel ob-outcomes"><div className="ob-heading"><h2>Run outcomes</h2><span>All time</span></div>
    <div className="ob-gauge"><svg viewBox="0 0 240 130" aria-hidden="true">
      {Array.from({length:48}, (_, i) => {
        const group = ends.findIndex(end => (i+.5)*stats.total_runs/48 < end);
        return <line key={i} x1="120" x2="120" y1="5" y2="23" stroke={colors[group] || "#323648"} strokeWidth="4" transform={'rotate('+(-90+i*180/47)+' 120 120)'}/>;
      })}
    </svg><div><strong>{stats.total_runs ? stats.pass_rate+"%" : "—"}</strong><small>Pass rate</small></div></div>
    <div className="ob-outcome-list">{["Passed","Failed","Other"].map((name,i) => <div key={name}><i style={{background:colors[i]}}/>{name}<b>{format.format(counts[i])}</b></div>)}</div>
  </section>;
}

export default function OverviewMetrics({stats}) {
  const tiles = [
    {name:"Projects",value:stats.total_projects,icon:Folder,to:"/projects"},
    {name:"Total runs",value:stats.total_runs,icon:Layers3,to:"/runs"},
    {name:"Average duration",value:duration(stats.avg_duration_ms),icon:Clock3},
    {name:"Healed steps",value:stats.healed_steps,icon:WandSparkles},
  ];
  return <div className="ob-grid"><RunChart runs={stats.recent_runs}/><OutcomeGauge stats={stats}/>
    {tiles.map(({name,value,icon:Icon,to}) => {
      const Tag = to ? Link : "div";
      return <Tag key={name} {...(to ? {to} : {})} className="ob-panel ob-tile">
        <div className="ob-heading"><Icon size={18}/>{to && <ArrowUpRight size={15}/>}</div>
        <strong>{typeof value === "number" ? format.format(value) : value}</strong><span>{name}</span>
      </Tag>;
    })}
  </div>;
}
