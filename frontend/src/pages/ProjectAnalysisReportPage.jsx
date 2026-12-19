import { Fragment, useEffect, useState, useCallback, useMemo } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import {
  ShieldCheck, Boxes, Route as RouteIcon, MousePointer, Component as ComponentIcon,
  Server, Layers, Database, Crosshair, AlertTriangle, Download, RefreshCw,
  ArrowRight, CheckCircle2, XCircle, Info, ChevronDown, ChevronRight, Lock, FileText,
} from 'lucide-react';
import { projectsApi, projectAnalysisApi } from '../api/client.js';
import {
  Alert, Badge, EmptyState, PageHeader, SearchInput, SkeletonCard, Spinner,
} from '../components/ui.jsx';

const TABS = [
  { id: 'overview', label: 'Overview', icon: ShieldCheck },
  { id: 'architecture', label: 'Architecture', icon: Boxes },
  { id: 'routes', label: 'Pages & Routes', icon: RouteIcon },
  { id: 'elements', label: 'UI Explorer', icon: MousePointer },
  { id: 'components', label: 'Components', icon: ComponentIcon },
  { id: 'apis', label: 'API Explorer', icon: Server },
  { id: 'features', label: 'Features', icon: Layers },
  { id: 'database', label: 'Database', icon: Database },
  { id: 'selectors', label: 'Selectors', icon: Crosshair },
  { id: 'limitations', label: 'Evidence & Limitations', icon: AlertTriangle },
];

const MATCH_BADGE = {
  strong_match: { label: 'Strong Match', status: 'passed' },
  partial_match: { label: 'Partial Match', status: 'pending' },
  weak_match: { label: 'Weak Match', status: 'failed' },
  mismatch: { label: 'Mismatch', status: 'failed' },
  unable_to_determine: { label: 'Unable to Determine', status: 'failed' },
};

const ROUTE_STATUS_BADGE = {
  explored: { label: 'Explored', status: 'passed' },
  partial: { label: 'Partial', status: 'pending' },
  auth_required: { label: 'Auth Required', status: 'pending' },
  inaccessible: { label: 'Inaccessible', status: 'failed' },
  failed: { label: 'Failed', status: 'failed' },
  static_only_unvisited: { label: 'Static Only', status: 'neutral' },
};

const API_STATUS_BADGE = {
  verified_live: { label: 'Verified Live', status: 'passed' },
  auth_required: { label: 'Auth Required', status: 'pending' },
  failed_live: { label: 'Failed Live', status: 'failed' },
  observed_live_unmapped: { label: 'Observed Live', status: 'running' },
  source_only_not_tested: { label: 'Source Only (Untested)', status: 'neutral' },
};

const PAGE_SIZE = 25;

function triggerBlobDownload(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

function BreakdownBar({ title, segments }) {
  const total = segments.reduce((acc, s) => acc + (s.count || 0), 0);
  return (
    <div className="card" style={{ padding: '14px 16px' }}>
      <div className="flex items-center justify-between mb-2">
        <span style={{ fontSize: '0.8125rem', fontWeight: 600 }}>{title}</span>
        <span className="font-mono text-xs text-muted">{total} total</span>
      </div>
      <div
        style={{
          display: 'flex',
          height: 8,
          borderRadius: 4,
          overflow: 'hidden',
          background: 'var(--bg-elevated)',
          gap: 1,
          marginBottom: 10,
        }}
      >
        {total > 0 && segments.map((s) => (
          s.count > 0 ? (
            <div
              key={s.label}
              title={`${s.label}: ${s.count}`}
              style={{ width: `${Math.max(2, (s.count / total) * 100)}%`, background: s.color }}
            />
          ) : null
        ))}
      </div>
      <div className="flex flex-wrap gap-3">
        {segments.map((s) => (
          <span key={s.label} className="text-xs text-secondary flex items-center gap-1.5">
            <span style={{ width: 8, height: 8, borderRadius: 2, background: s.color, display: 'inline-block' }} />
            {s.label}: <strong className="font-mono text-primary">{s.count || 0}</strong>
          </span>
        ))}
      </div>
    </div>
  );
}

function Paginator({ total, page, pageSize = PAGE_SIZE, onChange }) {
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  if (total <= pageSize) return null;
  const start = (page - 1) * pageSize + 1;
  const end = Math.min(total, page * pageSize);
  return (
    <div className="flex items-center justify-between mt-3 pt-3" style={{ borderTop: '1px solid var(--border-subtle)' }}>
      <span className="text-xs text-muted font-mono">
        Showing {start}–{end} of {total}
      </span>
      <div className="flex items-center gap-2">
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          disabled={page <= 1}
          onClick={() => onChange(page - 1)}
        >
          Previous
        </button>
        <span className="text-xs font-mono text-secondary">
          Page {page} / {totalPages}
        </span>
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          disabled={page >= totalPages}
          onClick={() => onChange(page + 1)}
        >
          Next
        </button>
      </div>
    </div>
  );
}

export default function ProjectAnalysisReportPage() {
  const { id } = useParams();
  const navigate = useNavigate();

  const [project, setProject] = useState(null);
  const [analysis, setAnalysis] = useState(null);
  const [loading, setLoading] = useState(true);
  const [liveUrl, setLiveUrl] = useState('');
  const [reanalyzing, setReanalyzing] = useState(false);
  const [downloadingFmt, setDownloadingFmt] = useState('');
  const [error, setError] = useState('');

  // Interactive navigation & filter states
  const [tab, setTab] = useState('overview');
  const [search, setSearch] = useState('');
  const [pageIdx, setPageIdx] = useState(1);
  const [expandedRow, setExpandedRow] = useState(null);

  // Scoped tab filters
  const [routeStatusFilter, setRouteStatusFilter] = useState('all');
  const [uiRouteFilter, setUiRouteFilter] = useState('all');
  const [uiRoleFilter, setUiRoleFilter] = useState('all');
  const [uiTagFilter, setUiTagFilter] = useState('all');
  const [uiCompFilter, setUiCompFilter] = useState('all');
  const [compRoleFilter, setCompRoleFilter] = useState('all');
  const [apiMethodFilter, setApiMethodFilter] = useState('ALL');
  const [apiStatusFilter, setApiStatusFilter] = useState('all');
  const [featureStatusFilter, setFeatureStatusFilter] = useState('all');
  const [selectorTierFilter, setSelectorTierFilter] = useState('all');

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [proj, ana] = await Promise.all([
        projectsApi.get(id),
        projectAnalysisApi.getLatest(id).catch(err => (err.status === 404 ? null : Promise.reject(err))),
      ]);
      setProject(proj);
      setAnalysis(ana);
    } catch (e) {
      setError(e.message || 'Failed to load project analysis dashboard.');
    } finally {
      setLoading(false);
    }
  }, [id]);

  useEffect(() => { load(); }, [load]);

  const switchTab = (nextTab) => {
    setTab(nextTab);
    setSearch('');
    setPageIdx(1);
    setExpandedRow(null);
  };

  // Connected cross-entity navigation helpers
  const jumpToElements = ({ route = 'all', component = 'all', query = '' }) => {
    setUiRouteFilter(route);
    setUiRoleFilter('all');
    setUiTagFilter('all');
    setUiCompFilter(component);
    setTab('elements');
    setSearch(query);
    setPageIdx(1);
    setExpandedRow(null);
  };

  const jumpToComponent = (componentName) => {
    setCompRoleFilter('all');
    setTab('components');
    setSearch(componentName || '');
    setPageIdx(1);
    setExpandedRow(null);
  };

  const jumpToRoute = (routePath) => {
    setRouteStatusFilter('all');
    setTab('routes');
    setSearch(routePath || '');
    setPageIdx(1);
    setExpandedRow(null);
  };

  const jumpToDatabase = (modelName) => {
    setTab('database');
    setSearch(modelName || '');
    setPageIdx(1);
    setExpandedRow(null);
  };

  const jumpToFeatures = (featureName) => {
    setFeatureStatusFilter('all');
    setTab('features');
    setSearch(featureName || '');
    setPageIdx(1);
    setExpandedRow(null);
  };

  const jumpToApis = (query = '') => {
    setApiMethodFilter('ALL');
    setApiStatusFilter('all');
    setTab('apis');
    setSearch(query);
    setPageIdx(1);
    setExpandedRow(null);
  };

  const handleReanalyze = async () => {
    setReanalyzing(true);
    setError('');
    try {
      const updated = await projectAnalysisApi.analyzeExisting(id, liveUrl.trim() ? { target_url: liveUrl.trim() } : {});
      if (updated.target_url) setProject(old => ({ ...old, target_url: updated.target_url }));
      setLiveUrl('');
      setAnalysis(updated);
    } catch (e) {
      setError(e.message || 'Re-analysis failed.');
    } finally {
      setReanalyzing(false);
    }
  };

  const handleDownload = async (fmt) => {
    setDownloadingFmt(fmt);
    setError('');
    try {
      const blob = await projectAnalysisApi.download(id, fmt);
      const slug = (project?.name || 'project').toLowerCase().replace(/[^a-z0-9_-]+/g, '-');
      triggerBlobDownload(blob, `${slug}-analysis-report.${fmt}`);
    } catch (e) {
      setError(e.message || `Download failed (${fmt.toUpperCase()}).`);
    } finally {
      setDownloadingFmt('');
    }
  };

  // Safe extraction of structured intelligence sections (compatible with v1.0 & v2.0 schemas)
  const data = analysis?.analysis_data || {};
  const overview = data.overview || {};
  const counts = overview.counts || {};
  const match = data.match_validation || {
    match_status: analysis?.match_status || 'unable_to_determine',
    confidence: analysis?.match_confidence || 0,
    summary: analysis?.summary || '',
    supporting_evidence: [],
    conflicting_evidence: [],
    missing_evidence: [],
    signals: [],
  };
  const matchBadge = MATCH_BADGE[match.match_status] || { label: match.match_status, status: 'neutral' };

  const structure = data.project_structure || {};
  const pagesRoutes = data.pages_and_routes || {};
  const apis = data.api_inventory || {};
  const uiInv = data.ui_element_inventory || {};
  const selInv = data.selector_inventory || {};
  const featInv = data.features_and_functionality || {};
  const dbModels = useMemo(
    () => (data.database?.models || featInv.db_models || []),
    [data.database, featInv.db_models]
  );
  const componentsList = useMemo(
    () => (data.components || uiInv.static_components || []),
    [data.components, uiInv.static_components]
  );
  const limInv = data.analysis_limitations || {};
  const q = search.trim().toLowerCase();

  // Derived filter option sets
  const liveElements = useMemo(() => uiInv.live_elements || [], [uiInv.live_elements]);
  const uiRoutesOptions = useMemo(
    () => [...new Set(liveElements.map(e => e.page_route).filter(Boolean))],
    [liveElements]
  );
  const uiRolesOptions = useMemo(
    () => [...new Set(liveElements.map(e => e.role).filter(Boolean))].sort(),
    [liveElements]
  );
  const uiTagsOptions = useMemo(
    () => [...new Set(liveElements.map(e => e.tag).filter(Boolean))].sort(),
    [liveElements]
  );
  const uiCompOptions = useMemo(
    () => [...new Set(liveElements.map(e => e.source_component).filter(Boolean))].sort(),
    [liveElements]
  );

  // Filtered datasets
  const filteredRoutes = useMemo(() => {
    return (pagesRoutes.combined || []).filter((r) => {
      const st = (r.accessibility_status || (r.auth_restricted ? 'auth_required' : (r.live_explored ? 'explored' : 'static_only_unvisited')));
      const normBucket = st.startsWith('explored') ? 'explored' : st;
      if (routeStatusFilter !== 'all' && normBucket !== routeStatusFilter) return false;
      if (!q) return true;
      return [r.route, r.title, r.static_source, r.component, ...(r.connected_components || [])]
        .some(v => v && String(v).toLowerCase().includes(q));
    });
  }, [pagesRoutes.combined, routeStatusFilter, q]);

  const filteredUiElements = useMemo(() => {
    return liveElements.filter((el) => {
      if (uiRouteFilter !== 'all' && el.page_route !== uiRouteFilter) return false;
      if (uiRoleFilter !== 'all' && el.role !== uiRoleFilter) return false;
      if (uiTagFilter !== 'all' && el.tag !== uiTagFilter) return false;
      if (uiCompFilter !== 'all' && el.source_component !== uiCompFilter) return false;
      if (!q) return true;
      return [
        el.page_route, el.accessible_name, el.text, el.placeholder, el.primary_selector,
        el.data_testid, el.source_component, el.parent_context?.parent_heading,
      ].some(v => v && String(v).toLowerCase().includes(q));
    });
  }, [liveElements, uiRouteFilter, uiRoleFilter, uiTagFilter, uiCompFilter, q]);

  const filteredComponents = useMemo(() => {
    return componentsList.filter((c) => {
      if (compRoleFilter !== 'all' && c.role !== compRoleFilter) return false;
      if (!q) return true;
      return [
        c.name, c.source_file,
        ...(c.routes || []),
        ...(c.testids || []),
        ...(c.child_components || []).map(x => typeof x === 'string' ? x : x.name),
      ].some(v => v && String(v).toLowerCase().includes(q));
    });
  }, [componentsList, compRoleFilter, q]);

  const filteredApis = useMemo(() => {
    return (apis.endpoints || []).filter((ep) => {
      if (apiMethodFilter !== 'ALL' && (ep.method || '').toUpperCase() !== apiMethodFilter) return false;
      const st = ep.verification_status || (ep.observed_in_live_run ? 'verified_live' : 'source_only_not_tested');
      if (apiStatusFilter !== 'all' && st !== apiStatusFilter) return false;
      if (!q) return true;
      return [
        ep.path, ep.method, ep.source_file, ep.framework,
        ...(ep.related_db_models || []),
        ...(ep.related_features || []),
        ...(ep.frontend_callers || []).map(c => c.component || c.source_file),
      ].some(v => v && String(v).toLowerCase().includes(q));
    });
  }, [apis.endpoints, apiMethodFilter, apiStatusFilter, q]);

  const filteredFeatures = useMemo(() => {
    return (featInv.features || []).filter((f) => {
      const st = f.status || 'inferred';
      if (featureStatusFilter !== 'all' && st !== featureStatusFilter) return false;
      if (!q) return true;
      return [f.name, ...(f.related_routes || []), ...(f.related_components || []), ...(f.related_db_models || [])]
        .some(v => v && String(v).toLowerCase().includes(q));
    });
  }, [featInv.features, featureStatusFilter, q]);

  const filteredDbModels = useMemo(() => {
    return dbModels.filter((m) => {
      if (!q) return true;
      return [m.name, m.orm, m.source_file, ...(m.fields || []), ...(m.related_apis || [])]
        .some(v => v && String(v).toLowerCase().includes(q));
    });
  }, [dbModels, q]);

  const allSelectorRows = useMemo(() => {
    const verified = selInv.selectors || [];
    const unmatched = selInv.unmatched || [];
    if (selectorTierFilter === 'unmatched') return unmatched;
    if (selectorTierFilter === 'all') return [...verified, ...unmatched];
    return verified.filter((s) => {
      const tier = s.tier || (s.is_scoped_unique ? 'scoped_unique' : (s.is_unique ? 'unique_global' : 'ambiguous'));
      return tier === selectorTierFilter;
    });
  }, [selInv.selectors, selInv.unmatched, selectorTierFilter]);

  const filteredSelectors = useMemo(() => {
    if (!q) return allSelectorRows;
    return allSelectorRows.filter((s) =>
      [s.selector, s.page_route, s.source_component, s.source_file, s.element_label, s.parent_heading]
        .some(v => v && String(v).toLowerCase().includes(q))
    );
  }, [allSelectorRows, q]);

  const filteredDeps = useMemo(() => {
    return (structure.dependencies || []).filter((d) =>
      !q || d.name.toLowerCase().includes(q) || d.source_file.toLowerCase().includes(q)
    );
  }, [structure.dependencies, q]);

  if (loading) {
    return (
      <div className="main-area">
        <div className="page-content" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          <div className="stat-grid">{[...Array(4)].map((_, i) => <SkeletonCard key={i} />)}</div>
        </div>
      </div>
    );
  }

  const routeExploredCount = counts.routes_explored ?? (pagesRoutes.combined || []).filter(r => r.live_explored && !r.auth_restricted).length;
  const routeAuthCount = counts.routes_auth_required ?? (pagesRoutes.combined || []).filter(r => r.auth_restricted).length;
  const routeFailedCount = (limInv.failed_routes || []).length;
  const routeStaticOnlyCount = Math.max(0, (pagesRoutes.combined || []).length - routeExploredCount - routeAuthCount - routeFailedCount);

  return (
    <div className="main-area">
      <PageHeader
        title={`Project Intelligence — ${project?.name || overview.project_name || 'Report'}`}
        subtitle={
          <span className="flex items-center gap-2 flex-wrap">
            <Badge status={matchBadge.status}>
              {matchBadge.label} ({match.confidence}%)
            </Badge>
            {analysis?.analysis_version && (
              <span className="badge badge-neutral">Schema v{analysis.analysis_version}</span>
            )}
            {overview.target_url && (
              <span className="font-mono text-xs text-muted">{overview.target_url}</span>
            )}
            {overview.zip_filename && (
              <span className="font-mono text-xs text-muted">· {overview.zip_filename}</span>
            )}
          </span>
        }
        back={() => navigate(`/projects/${id}`)}
        actions={
          <div className="flex items-center gap-2 flex-wrap">
            {(project?.upload_id || project?.target_url) && (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={reanalyzing}
                onClick={handleReanalyze}
              >
                {reanalyzing ? <Spinner size="sm" /> : <RefreshCw size={13} />}
                <span>Re-run Analysis</span>
              </button>
            )}
            {analysis && (
              <>
                <button
                  type="button"
                  data-testid="download-json-btn"
                  className="btn btn-secondary btn-sm"
                  disabled={!!downloadingFmt}
                  onClick={() => handleDownload('json')}
                >
                  <Download size={13} /> {downloadingFmt === 'json' ? 'JSON…' : 'JSON'}
                </button>
                <button
                  type="button"
                  data-testid="download-html-btn"
                  className="btn btn-secondary btn-sm"
                  disabled={!!downloadingFmt}
                  onClick={() => handleDownload('html')}
                >
                  <Download size={13} /> {downloadingFmt === 'html' ? 'HTML…' : 'HTML'}
                </button>
                <button
                  type="button"
                  data-testid="download-pdf-btn"
                  className="btn btn-secondary btn-sm"
                  disabled={!!downloadingFmt}
                  onClick={() => handleDownload('pdf')}
                >
                  <Download size={13} /> {downloadingFmt === 'pdf' ? 'PDF…' : 'PDF'}
                </button>
              </>
            )}
            <button
              type="button"
              data-testid="proceed-test-plans-btn"
              className="btn btn-primary btn-sm"
              onClick={() => navigate(`/projects/${id}/plans/new`)}
            >
              <span>Proceed to Test Plans</span>
              <ArrowRight size={13} />
            </button>
          </div>
        }
      />

      <div className="page-content">
        {project?.upload_id && !project.target_url && <form className="card" style={{padding:16, marginBottom:16}}
          onSubmit={e => { e.preventDefault(); handleReanalyze(); }}>
          <label className="form-label" htmlFor="source-live-url">Add a running URL to verify the source findings in a browser</label>
          <div className="flex gap-2"><input id="source-live-url" className="input" type="url" required value={liveUrl}
            onChange={e => setLiveUrl(e.target.value)} placeholder="http://localhost:5175" />
          <button className="btn btn-secondary" disabled={reanalyzing || !liveUrl.trim()}>Analyze URL</button></div>
        </form>}
        {error && <Alert type="error" style={{ marginBottom: 16 }}>{error}</Alert>}

        {!analysis ? (
          <EmptyState
            icon={FileText}
            title="No Project Analysis Found"
            description={
              (project?.upload_id || project?.target_url)
                ? 'Analyze the available source or running application to build Project Intelligence.'
                : 'This project was created without both a source code ZIP archive and a running target URL.'
            }
            action={
              (project?.upload_id || project?.target_url) ? (
                <button className="btn btn-primary btn-sm" onClick={handleReanalyze} disabled={reanalyzing}>
                  {reanalyzing ? <Spinner size="sm" /> : <RefreshCw size={13} />} Run Local Analysis
                </button>
              ) : (
                <button className="btn btn-primary btn-sm" onClick={() => navigate(`/projects/${id}/plans/new`)}>
                  Proceed to Test Plans <ArrowRight size={13} />
                </button>
              )
            }
          />
        ) : (
          <>
            <dl className="ledger-stats">
              {[
                ['Tech Stack', overview.framework_summary || 'Unknown'],
                ['Source Files', counts.source_files ?? 0],
                ['Routes (Explored / Static)', `${counts.live_pages ?? 0} / ${counts.static_routes ?? 0}`],
                ['Components', counts.ui_components ?? componentsList.length],
                ['UI Elements', counts.live_elements ?? liveElements.length],
                ['APIs (Live / Total)', `${counts.apis_verified_live ?? 0} / ${counts.api_endpoints ?? 0}`],
                ['DB Models', counts.db_models ?? dbModels.length],
                ['Features (Confirmed)', `${counts.features_confirmed ?? 0} / ${counts.features_total ?? (featInv.features || []).length}`],
              ].map(([k, v]) => (
                <div key={k}><dt>{k}</dt><dd>{v}</dd></div>
              ))}
            </dl>

            <div className="tabs" style={{ marginTop: 14, flexWrap: 'wrap' }}>
              {TABS.map((t) => {
                const Icon = t.icon;
                return (
                  <button
                    key={t.id}
                    data-testid={`tab-${t.id}`}
                    className={`tab-item ${tab === t.id ? 'active' : ''}`}
                    onClick={() => switchTab(t.id)}
                  >
                    <Icon size={13} />
                    <span>{t.label}</span>
                  </button>
                );
              })}
            </div>

            {/* 1. OVERVIEW */}
            {tab === 'overview' && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(280px, 1fr))', gap: 14 }}>
                  <BreakdownBar
                    title="Route Exploration Coverage"
                    segments={[
                      { label: 'Explored', count: routeExploredCount, color: 'var(--success)' },
                      { label: 'Auth Required', count: routeAuthCount, color: 'var(--warning)' },
                      { label: 'Failed / Inaccessible', count: routeFailedCount, color: 'var(--failure)' },
                      { label: 'Static Only', count: routeStaticOnlyCount, color: 'var(--text-muted)' },
                    ]}
                  />
                  <BreakdownBar
                    title="Selector Reliability Distribution"
                    segments={[
                      { label: 'Unique Global', count: selInv.unique_global_count ?? counts.unique_selectors ?? 0, color: 'var(--success)' },
                      { label: 'Scoped Unique', count: selInv.scoped_unique_count ?? 0, color: 'var(--accent)' },
                      { label: 'Ambiguous', count: selInv.ambiguous_count ?? counts.ambiguous_selectors ?? 0, color: 'var(--warning)' },
                      { label: 'Unmatched Static', count: selInv.unmatched_count ?? 0, color: 'var(--failure)' },
                    ]}
                  />
                  <BreakdownBar
                    title="API Verification Status"
                    segments={[
                      { label: 'Verified Live', count: apis.by_status?.verified_live ?? 0, color: 'var(--success)' },
                      { label: 'Auth Required', count: apis.by_status?.auth_required ?? 0, color: 'var(--warning)' },
                      { label: 'Failed', count: apis.by_status?.failed_live ?? 0, color: 'var(--failure)' },
                      { label: 'Source Only', count: apis.by_status?.source_only_not_tested ?? 0, color: 'var(--text-muted)' },
                    ]}
                  />
                </div>

                <div className="card">
                  <div className="flex items-center justify-between gap-3 mb-2">
                    <h3 style={{ fontSize: '0.9375rem', fontWeight: 600 }}>ZIP-vs-Running Site Match Validation</h3>
                    <Badge status={matchBadge.status}>
                      {matchBadge.label} · {match.confidence}% Confidence
                    </Badge>
                  </div>
                  <p className="text-xs text-secondary mb-4">{match.summary}</p>

                  {match.signals?.length > 0 && (
                    <div className="table-wrap mb-4">
                      <table className="data-table">
                        <thead>
                          <tr><th>Signal</th><th>Status</th><th>Detail</th><th>Weight</th></tr>
                        </thead>
                        <tbody>
                          {match.signals.map((sig, i) => (
                            <tr key={i}>
                              <td style={{ fontWeight: 500 }}>{sig.signal}</td>
                              <td>
                                <Badge status={sig.status === 'matched' ? 'passed' : sig.status === 'conflict' ? 'failed' : 'pending'}>
                                  {sig.status}
                                </Badge>
                              </td>
                              <td className="text-xs">{sig.detail}</td>
                              <td className="font-mono text-xs">{sig.weight > 0 ? `+${sig.weight}` : sig.weight}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}

                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: 12 }}>
                    <div className="card" style={{ background: 'var(--bg-elevated)', padding: '12px 14px' }}>
                      <div className="text-xs flex items-center gap-1.5 mb-2" style={{ color: 'var(--success)', fontWeight: 600 }}>
                        <CheckCircle2 size={13} /> Supporting Evidence ({match.supporting_evidence?.length || 0})
                      </div>
                      {match.supporting_evidence?.length ? (
                        <ul style={{ paddingLeft: 16 }}>
                          {match.supporting_evidence.map((e, i) => <li key={i} className="text-xs text-secondary mb-1">{e}</li>)}
                        </ul>
                      ) : <div className="text-xs text-muted">None recorded</div>}
                    </div>
                    <div className="card" style={{ background: 'var(--bg-elevated)', padding: '12px 14px' }}>
                      <div className="text-xs flex items-center gap-1.5 mb-2" style={{ color: 'var(--failure)', fontWeight: 600 }}>
                        <XCircle size={13} /> Conflicting Evidence ({match.conflicting_evidence?.length || 0})
                      </div>
                      {match.conflicting_evidence?.length ? (
                        <ul style={{ paddingLeft: 16 }}>
                          {match.conflicting_evidence.map((e, i) => <li key={i} className="text-xs text-secondary mb-1">{e}</li>)}
                        </ul>
                      ) : <div className="text-xs text-muted">No contradictions detected</div>}
                    </div>
                    <div className="card" style={{ background: 'var(--bg-elevated)', padding: '12px 14px' }}>
                      <div className="text-xs flex items-center gap-1.5 mb-2" style={{ color: 'var(--warning)', fontWeight: 600 }}>
                        <Info size={13} /> Missing Signals ({match.missing_evidence?.length || 0})
                      </div>
                      {match.missing_evidence?.length ? (
                        <ul style={{ paddingLeft: 16 }}>
                          {match.missing_evidence.map((e, i) => <li key={i} className="text-xs text-muted mb-1">{e}</li>)}
                        </ul>
                      ) : <div className="text-xs text-muted">All match signals evaluated</div>}
                    </div>
                  </div>
                </div>
              </div>
            )}

            {/* 2. ARCHITECTURE */}
            {tab === 'architecture' && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
                <div className="card">
                  <h3 style={{ fontSize: '0.9375rem', fontWeight: 600, marginBottom: 10 }}>
                    Stack, Languages &amp; Modules
                  </h3>
                  <div className="flex flex-wrap gap-2 mb-3">
                    <span className="badge badge-passed">Package Manager: {structure.package_manager || 'npm'}</span>
                    <span className="badge badge-neutral">AI Calls Used: {data.metadata?.ai_calls_used ?? 0}</span>
                    {Object.entries(structure.languages || {}).map(([lang, cnt]) => (
                      <span key={lang} className="badge badge-neutral">{lang}: {cnt}</span>
                    ))}
                  </div>
                  <div className="flex flex-wrap gap-2">
                    {Object.entries(structure.module_breakdown || {}).map(([mod, cnt]) => (
                      <span key={mod} className="badge badge-queued">{mod}/ ({cnt} files)</span>
                    ))}
                  </div>
                </div>

                {structure.entry_points?.length > 0 && (
                  <div className="card">
                    <h3 style={{ fontSize: '0.9375rem', fontWeight: 600, marginBottom: 8 }}>Application Entry Points</h3>
                    <div className="table-wrap">
                      <table className="data-table">
                        <thead><tr><th>Kind</th><th>Path</th><th>Role</th></tr></thead>
                        <tbody>
                          {structure.entry_points.map((ep, i) => (
                            <tr key={i}>
                              <td><Badge status="neutral">{ep.kind}</Badge></td>
                              <td className="font-mono text-xs">{ep.path}</td>
                              <td className="text-xs text-secondary">{ep.role}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}

                <div className="card">
                  <div className="flex items-center justify-between mb-3 gap-3">
                    <h3 style={{ fontSize: '0.9375rem', fontWeight: 600 }}>
                      Dependencies ({filteredDeps.length})
                    </h3>
                    <SearchInput
                      value={search}
                      onChange={e => { setSearch(e.target.value); setPageIdx(1); }}
                      placeholder="Filter dependencies or manifests…"
                      maxWidth={280}
                    />
                  </div>
                  <div className="table-wrap">
                    <table className="data-table">
                      <thead><tr><th>Package</th><th>Version</th><th>Scope</th><th>Manifest</th></tr></thead>
                      <tbody>
                        {filteredDeps.slice((pageIdx - 1) * PAGE_SIZE, pageIdx * PAGE_SIZE).map((d, i) => (
                          <tr key={i}>
                            <td className="font-mono text-xs">{d.name}</td>
                            <td className="font-mono text-xs text-muted">{d.version}</td>
                            <td><Badge status="neutral">{d.scope}</Badge></td>
                            <td className="font-mono text-xs text-muted">{d.source_file}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  <Paginator total={filteredDeps.length} page={pageIdx} onChange={setPageIdx} />
                </div>

                <div className="card">
                  <h3 style={{ fontSize: '0.9375rem', fontWeight: 600, marginBottom: 8 }}>
                    Folder Tree &amp; Environment Config Filenames (Secrets Redacted)
                  </h3>
                  {structure.environment_files?.length > 0 && (
                    <p className="text-xs text-secondary mb-2">
                      <strong>Detected Env Files:</strong> <code>{structure.environment_files.join(', ')}</code>
                    </p>
                  )}
                  <pre
                    className="font-mono text-xs"
                    style={{
                      background: 'var(--bg-elevated)',
                      border: '1px solid var(--border-primary)',
                      borderRadius: 'var(--radius)',
                      padding: 12,
                      overflow: 'auto',
                      maxHeight: 300,
                    }}
                  >
                    {JSON.stringify(structure.folder_tree || {}, null, 2)}
                  </pre>
                </div>
              </div>
            )}

            {/* 3. PAGES & ROUTES */}
            {tab === 'routes' && (
              <div className="card">
                <div className="flex items-center justify-between flex-wrap mb-3 gap-3">
                  <h3 style={{ fontSize: '0.9375rem', fontWeight: 600 }}>
                    Pages &amp; Routes ({filteredRoutes.length})
                  </h3>
                  <div className="flex items-center gap-2 flex-wrap">
                    <select
                      className="select"
                      style={{ width: 170 }}
                      value={routeStatusFilter}
                      onChange={e => { setRouteStatusFilter(e.target.value); setPageIdx(1); }}
                    >
                      <option value="all">All Statuses</option>
                      <option value="explored">Explored</option>
                      <option value="auth_required">Auth Required</option>
                      <option value="inaccessible">Inaccessible</option>
                      <option value="failed">Failed</option>
                      <option value="static_only_unvisited">Static Only</option>
                    </select>
                    <SearchInput
                      value={search}
                      onChange={e => { setSearch(e.target.value); setPageIdx(1); }}
                      placeholder="Filter routes, titles, components…"
                      maxWidth={260}
                    />
                  </div>
                </div>

                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr><th></th><th>Route</th><th>Accessibility Status</th><th>HTTP</th><th>Page Title</th><th>Elements</th><th>APIs</th></tr>
                    </thead>
                    <tbody>
                      {filteredRoutes.map((r, routeIdx) => {
                        const rawSt = r.accessibility_status || (r.auth_restricted ? 'auth_required' : (r.live_explored ? 'explored' : 'static_only_unvisited'));
                        const bucket = rawSt.startsWith('explored') ? 'explored' : rawSt;
                        const stMeta = ROUTE_STATUS_BADGE[bucket] || { label: rawSt, status: 'neutral' };
                        const routeKey = `${r.route}-${routeIdx}`;
                        const isOpen = expandedRow === routeKey;

                        return (
                          <Fragment key={routeKey}>
                            <tr
                              style={{ cursor: 'pointer' }}
                              onClick={() => setExpandedRow(isOpen ? null : routeKey)}
                            >
                              <td style={{ width: 24 }}>
                                {isOpen ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                              </td>
                              <td className="font-mono text-xs">{r.route}</td>
                              <td><Badge status={stMeta.status}>{stMeta.label}</Badge></td>
                              <td className="font-mono text-xs">{r.http_status || '—'}</td>
                              <td className="text-xs">{r.title || '—'}</td>
                              <td className="font-mono text-xs">{r.element_count || 0}</td>
                              <td className="font-mono text-xs">{(r.api_calls || []).length}</td>
                            </tr>
                            {isOpen && (
                              <tr key={`${routeKey}-detail`}>
                                <td colSpan={7} style={{ background: 'var(--bg-elevated)', padding: '14px 16px' }}>
                                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 12 }}>
                                    <div>
                                      <div className="text-xs text-muted mb-1">Source &amp; Target</div>
                                      <div className="text-xs font-mono">Source: {r.static_source || 'Discovered link'}</div>
                                      {r.final_route && <div className="text-xs font-mono mt-0.5">Final Route: {r.final_route}</div>}
                                      {r.load_time_ms != null && <div className="text-xs font-mono mt-0.5">Load Time: {r.load_time_ms} ms</div>}
                                      {r.element_count > 0 && (
                                        <button
                                          type="button"
                                          className="btn btn-secondary btn-sm mt-2"
                                          onClick={(e) => { e.stopPropagation(); jumpToElements({ route: r.route }); }}
                                        >
                                          Inspect {r.element_count} Elements on {r.route}
                                        </button>
                                      )}
                                    </div>
                                    <div>
                                      <div className="text-xs text-muted mb-1">Connected Components</div>
                                      <div className="flex flex-wrap gap-1.5">
                                        {(r.connected_components || []).length ? r.connected_components.map((cName) => (
                                          <button
                                            key={cName}
                                            type="button"
                                            className="badge badge-queued"
                                            style={{ cursor: 'pointer' }}
                                            onClick={(e) => { e.stopPropagation(); jumpToComponent(cName); }}
                                          >
                                            {cName}
                                          </button>
                                        )) : <span className="text-xs text-muted">None mapped</span>}
                                      </div>
                                      {r.sections?.length > 0 && (
                                        <div className="text-xs text-muted mt-2">
                                          Visible Sections: {r.sections.map(s => s.heading || s.tag).filter(Boolean).slice(0, 5).join(', ')}
                                        </div>
                                      )}
                                    </div>
                                    <div>
                                      <div className="text-xs text-muted mb-1">Route API Calls &amp; Errors</div>
                                      {(r.api_calls || []).length ? (
                                        <ul style={{ paddingLeft: 16 }}>
                                          {r.api_calls.slice(0, 6).map((ac, idx) => (
                                            <li key={idx} className="text-xs font-mono">
                                              {ac.method} {ac.path} ({ac.status})
                                            </li>
                                          ))}
                                        </ul>
                                      ) : <div className="text-xs text-muted">No XHR/fetch traffic captured on this route</div>}
                                      {r.console_errors?.length > 0 && (
                                        <div className="text-xs mt-1" style={{ color: 'var(--failure)' }}>
                                          Console/Nav Errors: {r.console_errors[0]}
                                        </div>
                                      )}
                                    </div>
                                  </div>
                                </td>
                              </tr>
                            )}
                          </Fragment>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </div>
            )}

            {/* 4. UI EXPLORER */}
            {tab === 'elements' && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
                <div className="card">
                  <div className="flex items-center justify-between flex-wrap gap-3 mb-3">
                    <h3 style={{ fontSize: '0.9375rem', fontWeight: 600 }}>
                      UI Element Explorer ({filteredUiElements.length} matched)
                    </h3>
                    <div className="flex items-center gap-2 flex-wrap">
                      <select
                        className="select"
                        style={{ width: 140 }}
                        value={uiRouteFilter}
                        onChange={e => { setUiRouteFilter(e.target.value); setPageIdx(1); }}
                      >
                        <option value="all">All Routes</option>
                        {uiRoutesOptions.map(rt => <option key={rt} value={rt}>{rt}</option>)}
                      </select>
                      <select
                        className="select"
                        style={{ width: 130 }}
                        value={uiRoleFilter}
                        onChange={e => { setUiRoleFilter(e.target.value); setPageIdx(1); }}
                      >
                        <option value="all">All Roles</option>
                        {uiRolesOptions.map(rl => <option key={rl} value={rl}>{rl}</option>)}
                      </select>
                      <select
                        className="select"
                        style={{ width: 120 }}
                        value={uiTagFilter}
                        onChange={e => { setUiTagFilter(e.target.value); setPageIdx(1); }}
                      >
                        <option value="all">All Tags</option>
                        {uiTagsOptions.map(tg => <option key={tg} value={tg}>{tg}</option>)}
                      </select>
                      <select
                        className="select"
                        style={{ width: 155 }}
                        value={uiCompFilter}
                        onChange={e => { setUiCompFilter(e.target.value); setPageIdx(1); }}
                      >
                        <option value="all">All Components</option>
                        {uiCompOptions.map(cp => <option key={cp} value={cp}>{cp}</option>)}
                      </select>
                      <SearchInput
                        value={search}
                        onChange={e => { setSearch(e.target.value); setPageIdx(1); }}
                        placeholder="Search label, testid, parent…"
                        maxWidth={220}
                      />
                    </div>
                  </div>

                  <div className="table-wrap">
                    <table className="data-table">
                      <thead>
                        <tr><th>Page</th><th>Tag / Role</th><th>Label / Text</th><th>Primary Selector</th><th>Component</th><th>Match / Confidence</th></tr>
                      </thead>
                      <tbody>
                        {filteredUiElements.slice((pageIdx - 1) * PAGE_SIZE, pageIdx * PAGE_SIZE).map((el, i) => {
                          const rowKey = el.element_id || `${el.page_route}-${i}`;
                          const isOpen = expandedRow === rowKey;
                          return (
                            <Fragment key={rowKey}>
                              <tr
                                style={{ cursor: 'pointer' }}
                                onClick={() => setExpandedRow(isOpen ? null : rowKey)}
                              >
                                <td className="font-mono text-xs">{el.page_route}</td>
                                <td className="font-mono text-xs">{el.tag}{el.role ? ` (${el.role})` : ''}</td>
                                <td className="text-xs">{el.accessible_name || el.text || el.placeholder || '—'}</td>
                                <td className="font-mono text-xs">{el.primary_selector || '—'}</td>
                                <td className="text-xs">
                                  {el.source_component ? (
                                    <button
                                      type="button"
                                      className="badge badge-queued"
                                      style={{ cursor: 'pointer' }}
                                      onClick={(e) => { e.stopPropagation(); jumpToComponent(el.source_component); }}
                                    >
                                      {el.source_component}
                                    </button>
                                  ) : <span className="text-muted">—</span>}
                                </td>
                                <td>
                                  <Badge status={el.primary_match_count === 1 ? 'passed' : 'pending'}>
                                    {el.is_scoped_unique
                                      ? `Scoped (1) · ${Math.round((el.confidence || 0.9) * 100)}%`
                                      : el.primary_match_count === 1
                                        ? `Unique (1) · ${Math.round((el.confidence || 0.95) * 100)}%`
                                        : `Matches ${el.primary_match_count || 0}`}
                                  </Badge>
                                </td>
                              </tr>
                              {isOpen && (
                                <tr key={`${rowKey}-details`}>
                                  <td colSpan={6} style={{ background: 'var(--bg-elevated)', padding: '12px 16px' }}>
                                    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 12 }}>
                                      <div>
                                        <div className="text-xs text-muted mb-1">Attributes &amp; State</div>
                                        <div className="text-xs font-mono">Visible: {String(el.visible)} · Enabled: {String(el.enabled)}</div>
                                        {el.data_testid && <div className="text-xs font-mono">data-testid: {el.data_testid}</div>}
                                        {el.global_match_count > 1 && (
                                          <div className="text-xs" style={{ color: 'var(--warning)' }}>
                                            Global selector ambiguity: matches {el.global_match_count} elements page-wide
                                          </div>
                                        )}
                                      </div>
                                      <div>
                                        <div className="text-xs text-muted mb-1">Parent DOM Container Context</div>
                                        {el.parent_context ? (
                                          <>
                                            <div className="text-xs font-mono">{el.parent_context.parent_selector}</div>
                                            {el.parent_context.parent_heading && (
                                              <div className="text-xs text-primary mt-0.5">Heading: {el.parent_context.parent_heading}</div>
                                            )}
                                            {el.parent_context.surrounding_text && (
                                              <div className="text-xs text-muted mt-0.5">{el.parent_context.surrounding_text}</div>
                                            )}
                                          </>
                                        ) : <div className="text-xs text-muted">Top-level / no semantic container wrapper</div>}
                                      </div>
                                      {el.select_options && (
                                        <div>
                                          <div className="text-xs text-muted mb-1">Select Options ({el.select_options.length})</div>
                                          <div className="text-xs font-mono">
                                            {el.select_options.map(o => `${o.label} (${o.value})`).join(' · ')}
                                          </div>
                                        </div>
                                      )}
                                    </div>
                                  </td>
                                </tr>
                              )}
                            </Fragment>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                  <Paginator total={filteredUiElements.length} page={pageIdx} onChange={setPageIdx} />
                </div>
              </div>
            )}

            {/* 5. COMPONENT EXPLORER */}
            {tab === 'components' && (
              <div className="card">
                <div className="flex items-center justify-between flex-wrap gap-3 mb-3">
                  <h3 style={{ fontSize: '0.9375rem', fontWeight: 600 }}>
                    Component Explorer &amp; Hierarchy ({filteredComponents.length})
                  </h3>
                  <div className="flex items-center gap-2">
                    <select
                      className="select"
                      style={{ width: 145 }}
                      value={compRoleFilter}
                      onChange={e => setCompRoleFilter(e.target.value)}
                    >
                      <option value="all">All Roles</option>
                      <option value="page">Pages</option>
                      <option value="layout">Layouts</option>
                      <option value="component">Components</option>
                    </select>
                    <SearchInput
                      value={search}
                      onChange={e => setSearch(e.target.value)}
                      placeholder="Filter components, routes, testids…"
                      maxWidth={260}
                    />
                  </div>
                </div>

                {filteredComponents.length === 0 ? (
                  <EmptyState icon={ComponentIcon} title="No Matching Components" description="Try clearing the role filter or search term." />
                ) : (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                    {filteredComponents.map((c) => (
                      <div
                        key={c.component_id || c.source_file}
                        className="card"
                        style={{ background: 'var(--bg-elevated)', padding: '14px 16px' }}
                      >
                        <div className="flex items-center justify-between flex-wrap gap-2 mb-2">
                          <div className="flex items-center gap-2">
                            <strong style={{ fontSize: '0.9rem' }}>{c.name}</strong>
                            <Badge status="neutral">{c.role}</Badge>
                            <span className="font-mono text-xs text-muted">{c.source_file}</span>
                          </div>
                          {c.live_element_count > 0 && (
                            <button
                              type="button"
                              className="btn btn-secondary btn-sm"
                              onClick={() => jumpToElements({ component: c.name })}
                            >
                              {c.live_element_count} Live Elements
                            </button>
                          )}
                        </div>

                        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 10 }}>
                          <div>
                            <div className="text-xs text-muted mb-1">Parent Components</div>
                            {(c.parent_components || []).length ? (
                              <div className="flex flex-wrap gap-1.5">
                                {c.parent_components.map((p, idx) => (
                                  <button
                                    key={idx}
                                    type="button"
                                    className="badge badge-neutral"
                                    style={{ cursor: 'pointer' }}
                                    onClick={() => jumpToComponent(typeof p === 'string' ? p : p.name)}
                                  >
                                    {typeof p === 'string' ? p : p.name}
                                  </button>
                                ))}
                              </div>
                            ) : <span className="text-xs text-muted">Root / Route Entry</span>}
                          </div>

                          <div>
                            <div className="text-xs text-muted mb-1">Child Components</div>
                            {(c.child_components || []).length ? (
                              <div className="flex flex-wrap gap-1.5">
                                {c.child_components.map((ch, idx) => (
                                  <button
                                    key={idx}
                                    type="button"
                                    className="badge badge-queued"
                                    style={{ cursor: 'pointer' }}
                                    onClick={() => jumpToComponent(typeof ch === 'string' ? ch : ch.name)}
                                  >
                                    {typeof ch === 'string' ? ch : ch.name}
                                  </button>
                                ))}
                              </div>
                            ) : <span className="text-xs text-muted">Leaf component</span>}
                          </div>

                          <div>
                            <div className="text-xs text-muted mb-1">Appears On Routes</div>
                            {(c.routes || []).length ? (
                              <div className="flex flex-wrap gap-1.5">
                                {c.routes.map((rt) => (
                                  <button
                                    key={rt}
                                    type="button"
                                    className="badge badge-passed"
                                    style={{ cursor: 'pointer' }}
                                    onClick={() => jumpToRoute(rt)}
                                  >
                                    {rt}
                                  </button>
                                ))}
                              </div>
                            ) : <span className="text-xs text-muted">Shared / indirect</span>}
                          </div>

                          <div>
                            <div className="text-xs text-muted mb-1">API Callers &amp; TestIDs</div>
                            {(c.api_callers || []).length > 0 && (
                              <div className="text-xs font-mono text-secondary mb-1">
                                APIs: {c.api_callers.map(a => `${a.method} ${a.path}`).slice(0, 4).join(', ')}
                              </div>
                            )}
                            <div className="text-xs font-mono text-muted">
                              TestIDs: {(c.testids || []).slice(0, 5).join(', ') || 'None'}
                            </div>
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}

            {/* 6. API EXPLORER */}
            {tab === 'apis' && (
              <div className="card">
                <div className="flex items-center justify-between flex-wrap gap-3 mb-3">
                  <div>
                    <h3 style={{ fontSize: '0.9375rem', fontWeight: 600 }}>
                      API Explorer ({filteredApis.length} endpoints)
                    </h3>
                    <p className="text-xs text-muted">
                      Read-only crawl sent {apis.mutating_requests_sent ?? 0} mutating request(s). Method + path matching strictly separates passive GET loads from untested write endpoints.
                    </p>
                  </div>
                  <div className="flex items-center gap-2 flex-wrap">
                    <select
                      className="select"
                      style={{ width: 115 }}
                      value={apiMethodFilter}
                      onChange={e => { setApiMethodFilter(e.target.value); setPageIdx(1); }}
                    >
                      {['ALL', 'GET', 'POST', 'PUT', 'PATCH', 'DELETE'].map(m => (
                        <option key={m} value={m}>{m}</option>
                      ))}
                    </select>
                    <select
                      className="select"
                      style={{ width: 185 }}
                      value={apiStatusFilter}
                      onChange={e => { setApiStatusFilter(e.target.value); setPageIdx(1); }}
                    >
                      <option value="all">All Statuses</option>
                      <option value="verified_live">Verified Live</option>
                      <option value="auth_required">Auth Required</option>
                      <option value="failed_live">Failed Live</option>
                      <option value="observed_live_unmapped">Observed Live Unmapped</option>
                      <option value="source_only_not_tested">Source Only (Not Tested)</option>
                    </select>
                    <SearchInput
                      value={search}
                      onChange={e => { setSearch(e.target.value); setPageIdx(1); }}
                      placeholder="Filter path, model, caller…"
                      maxWidth={220}
                    />
                  </div>
                </div>

                {filteredApis.length === 0 ? (
                  <EmptyState icon={Server} title="No Matching API Endpoints" description="Adjust filters or search terms." />
                ) : (
                  <>
                    <div className="table-wrap">
                      <table className="data-table">
                        <thead>
                          <tr><th>Method</th><th>Path</th><th>Status</th><th>Auth</th><th>Callers</th><th>DB Models</th><th>Features / Evidence</th></tr>
                        </thead>
                        <tbody>
                          {filteredApis.slice((pageIdx - 1) * PAGE_SIZE, pageIdx * PAGE_SIZE).map((ep, i) => {
                            const stKey = ep.verification_status || (ep.observed_in_live_run ? 'verified_live' : 'source_only_not_tested');
                            const stBadge = API_STATUS_BADGE[stKey] || { label: stKey, status: 'neutral' };
                            return (
                              <tr key={`${ep.api_id || ep.path}-${i}`}>
                                <td><Badge status="queued">{ep.method}</Badge></td>
                                <td className="font-mono text-xs">
                                  <div>{ep.path}</div>
                                  <div className="text-muted">{ep.source_file || ep.framework}</div>
                                </td>
                                <td>
                                  <Badge status={stBadge.status}>
                                    {stBadge.label}{ep.observed_status ? ` (${ep.observed_status})` : ''}
                                  </Badge>
                                </td>
                                <td>
                                  {ep.auth_required
                                    ? <Badge status="pending"><Lock size={10} style={{ marginRight: 3 }} />Required</Badge>
                                    : <span className="text-xs text-muted">Public / Open</span>}
                                </td>
                                <td className="text-xs">
                                  {(ep.frontend_callers || []).length ? ep.frontend_callers.map((fc, idx) => (
                                    <div key={idx} className="font-mono">{fc.component || fc.source_file}</div>
                                  )) : <span className="text-muted">—</span>}
                                </td>
                                <td>
                                  <div className="flex flex-wrap gap-1">
                                    {(ep.related_db_models || []).length ? ep.related_db_models.map((m) => (
                                      <button
                                        key={m}
                                        type="button"
                                        className="badge badge-neutral"
                                        style={{ cursor: 'pointer' }}
                                        onClick={() => jumpToDatabase(m)}
                                      >
                                        {m}
                                      </button>
                                    )) : <span className="text-xs text-muted">—</span>}
                                  </div>
                                </td>
                                <td className="text-xs">
                                  <div className="flex flex-wrap gap-1 mb-1">
                                    {(ep.related_features || []).map((fn) => (
                                      <button
                                        key={fn}
                                        type="button"
                                        className="badge badge-passed"
                                        style={{ cursor: 'pointer' }}
                                        onClick={() => jumpToFeatures(fn)}
                                      >
                                        {fn}
                                      </button>
                                    ))}
                                  </div>
                                  {ep.evidence && <div className="text-muted">{ep.evidence}</div>}
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                    <Paginator total={filteredApis.length} page={pageIdx} onChange={setPageIdx} />
                  </>
                )}
              </div>
            )}

            {/* 7. FEATURES */}
            {tab === 'features' && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
                {data.testing_recommendations?.length > 0 && <details className="card">
                  <summary>Prioritized testing opportunities ({data.testing_recommendations.length})</summary>
                  <ol>{data.testing_recommendations.map((entry, i) => <li key={i}>
                    <strong>{entry.feature} · {entry.priority}</strong> {entry.objective}. {entry.expected} <code>{entry.evidence}</code>
                  </li>)}</ol>
                </details>}
                <div className="card">
                  <div className="flex items-center justify-between flex-wrap gap-3 mb-4">
                    <h3 style={{ fontSize: '0.9375rem', fontWeight: 600 }}>
                      Feature Intelligence ({filteredFeatures.length})
                    </h3>
                    <div className="flex items-center gap-2">
                      <select
                        className="select"
                        style={{ width: 155 }}
                        value={featureStatusFilter}
                        onChange={e => setFeatureStatusFilter(e.target.value)}
                      >
                        <option value="all">All Features</option>
                        <option value="confirmed">Confirmed Only</option>
                        <option value="inferred">Inferred Only</option>
                      </select>
                      <SearchInput
                        value={search}
                        onChange={e => setSearch(e.target.value)}
                        placeholder="Filter features or models…"
                        maxWidth={240}
                      />
                    </div>
                  </div>

                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(340px, 1fr))', gap: 14 }}>
                    {filteredFeatures.map((f, i) => {
                      const isConf = (f.status || 'inferred') === 'confirmed';
                      const confPct = typeof f.confidence === 'number'
                        ? (f.confidence <= 1 ? Math.round(f.confidence * 100) : Math.round(f.confidence))
                        : null;
                      return (
                        <div key={f.feature_id || i} className="card" style={{ background: 'var(--bg-elevated)', padding: '14px 16px' }}>
                          <div className="flex items-center justify-between gap-2 mb-2">
                            <strong style={{ fontSize: '0.9rem' }}>{f.name}</strong>
                            <Badge status={isConf ? 'passed' : 'pending'}>
                              {isConf ? 'Confirmed' : 'Inferred'}{confPct != null ? ` · ${confPct}%` : ''}
                            </Badge>
                          </div>

                          <div className="mb-2">
                            <div className="text-xs text-muted mb-1">Evidence</div>
                            {Array.isArray(f.evidence) ? (
                              <ul style={{ paddingLeft: 16 }}>
                                {f.evidence.map((ev, idx) => <li key={idx} className="text-xs text-secondary mb-0.5">{ev}</li>)}
                              </ul>
                            ) : (
                              <p className="text-xs text-secondary">{f.evidence}</p>
                            )}
                          </div>

                          {!!f.actions?.length && <details>
                            <summary>Controls, workflows and testing opportunities</summary>
                            <p>{f.description}</p>
                            {f.actions.map(a => <p key={a.evidence}><code>{a.route}</code> {a.section} {a.control} <code>{a.selector}</code> {a.component}</p>)}
                            {f.workflows?.map(w => <p key={w.from+w.via}>{w.from} → {w.label} → {w.to}</p>)}
                            {f.opportunities?.map((o,i) => <p key={i}>{o.category} · {o.objective} · {o.expected}</p>)}
                          </details>}
                          {f.gaps?.length > 0 && (
                            <div className="mb-2">
                              <div className="text-xs" style={{ color: 'var(--warning)' }}>Unverified / Gaps</div>
                              <ul style={{ paddingLeft: 16 }}>
                                {f.gaps.map((g, idx) => <li key={idx} className="text-xs text-muted">{g}</li>)}
                              </ul>
                            </div>
                          )}

                          <div className="flex flex-wrap gap-1.5 mt-3 pt-2" style={{ borderTop: '1px solid var(--border-subtle)' }}>
                            {(f.related_routes || []).slice(0, 4).map(rt => (
                              <button key={rt} type="button" className="badge badge-passed" style={{ cursor: 'pointer' }} onClick={() => jumpToRoute(rt)}>
                                {rt}
                              </button>
                            ))}
                            {(f.related_components || []).slice(0, 3).map(cp => (
                              <button key={cp} type="button" className="badge badge-queued" style={{ cursor: 'pointer' }} onClick={() => jumpToComponent(cp)}>
                                {cp}
                              </button>
                            ))}
                            {(f.related_db_models || []).slice(0, 3).map(md => (
                              <button key={md} type="button" className="badge badge-neutral" style={{ cursor: 'pointer' }} onClick={() => jumpToDatabase(md)}>
                                {md}
                              </button>
                            ))}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              </div>
            )}

            {/* 8. DATABASE */}
            {tab === 'database' && (
              <div className="card">
                <div className="flex items-center justify-between flex-wrap gap-3 mb-3">
                  <h3 style={{ fontSize: '0.9375rem', fontWeight: 600 }}>
                    Database Models &amp; Schema Relationships ({filteredDbModels.length})
                  </h3>
                  <SearchInput
                    value={search}
                    onChange={e => setSearch(e.target.value)}
                    placeholder="Filter model name or field…"
                    maxWidth={260}
                  />
                </div>
                {filteredDbModels.length === 0 ? (
                  <EmptyState icon={Database} title="No Database Models Detected" description="No Prisma, SQLAlchemy, or SQL table definitions matched." />
                ) : (
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(320px, 1fr))', gap: 12 }}>
                    {filteredDbModels.map((m) => (
                      <div key={m.model_id || m.name} className="card" style={{ background: 'var(--bg-elevated)', padding: '14px 16px' }}>
                        <div className="flex items-center justify-between gap-2 mb-1">
                          <strong className="font-mono" style={{ fontSize: '0.9375rem' }}>{m.name}</strong>
                          <Badge status="neutral">{m.orm}</Badge>
                        </div>
                        <div className="font-mono text-xs text-muted mb-2">{m.source_file}</div>

                        {m.fields?.length > 0 && (
                          <div className="mb-2">
                            <div className="text-xs text-muted mb-1">Fields ({m.fields.length})</div>
                            <div className="text-xs font-mono text-secondary">{m.fields.join(', ')}</div>
                          </div>
                        )}

                        {m.relationships?.length > 0 && (
                          <div className="mb-2">
                            <div className="text-xs text-muted mb-1">Relations</div>
                            <div className="flex flex-wrap gap-1.5">
                              {m.relationships.map((rel, idx) => (
                                <button
                                  key={idx}
                                  type="button"
                                  className="badge badge-queued"
                                  style={{ cursor: 'pointer' }}
                                  onClick={() => jumpToDatabase(rel.target_model)}
                                >
                                  {rel.field} → {rel.target_model}
                                </button>
                              ))}
                            </div>
                          </div>
                        )}

                        {(m.related_apis?.length > 0 || m.related_features?.length > 0) && (
                          <div className="pt-2 mt-2 flex flex-wrap gap-1.5" style={{ borderTop: '1px solid var(--border-subtle)' }}>
                            {(m.related_apis || []).slice(0, 3).map((ap, idx) => (
                              <button
                                key={idx}
                                type="button"
                                className="badge badge-neutral"
                                style={{ cursor: 'pointer' }}
                                onClick={() => jumpToApis(ap.split(' ').pop() || '')}
                              >
                                {ap}
                              </button>
                            ))}
                            {(m.related_features || []).slice(0, 2).map((fn) => (
                              <button
                                key={fn}
                                type="button"
                                className="badge badge-passed"
                                style={{ cursor: 'pointer' }}
                                onClick={() => jumpToFeatures(fn)}
                              >
                                {fn}
                              </button>
                            ))}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}

            {/* 9. SELECTOR INTELLIGENCE */}
            {tab === 'selectors' && (
              <div className="card">
                <div className="flex items-center justify-between flex-wrap gap-3 mb-3">
                  <div>
                    <h3 style={{ fontSize: '0.9375rem', fontWeight: 600 }}>
                      Selector Intelligence ({filteredSelectors.length})
                    </h3>
                    <p className="text-xs text-muted">
                      Distinguishes globally unique selectors, parent-scoped unique selectors for repeating cards, ambiguous matches, and static-only unmatched test IDs.
                    </p>
                  </div>
                  <SearchInput
                    value={search}
                    onChange={e => { setSearch(e.target.value); setPageIdx(1); }}
                    placeholder="Filter selectors, pages, components…"
                    maxWidth={250}
                  />
                </div>

                <div className="flex flex-wrap gap-2 mb-3">
                  {[
                    { id: 'all', label: `All (${(selInv.selectors?.length || 0) + (selInv.unmatched?.length || 0)})` },
                    { id: 'unique_global', label: `Unique Global (${selInv.unique_global_count ?? selInv.unique_count ?? 0})` },
                    { id: 'scoped_unique', label: `Scoped Unique (${selInv.scoped_unique_count ?? 0})` },
                    { id: 'ambiguous', label: `Globally Ambiguous (${selInv.ambiguous_count ?? 0})` },
                    { id: 'weak', label: `Weak (${selInv.weak_count ?? 0})` },
                    { id: 'unmatched', label: `Unmatched Static (${selInv.unmatched_count ?? 0})` },
                  ].map((b) => (
                    <button
                      key={b.id}
                      type="button"
                      className={`btn btn-sm ${selectorTierFilter === b.id ? 'btn-primary' : 'btn-secondary'}`}
                      onClick={() => { setSelectorTierFilter(b.id); setPageIdx(1); }}
                    >
                      {b.label}
                    </button>
                  ))}
                </div>

                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr><th>Selector</th><th>Classification</th><th>Page</th><th>Matches (Scoped / Global)</th><th>Confidence</th><th>Source Component</th></tr>
                    </thead>
                    <tbody>
                      {filteredSelectors.slice((pageIdx - 1) * PAGE_SIZE, pageIdx * PAGE_SIZE).map((s, i) => {
                        const tier = s.tier || (s.verified_in_live_dom === false ? 'unmatched' : (s.is_scoped_unique ? 'scoped_unique' : (s.is_unique ? 'unique_global' : 'ambiguous')));
                        return (
                          <tr key={`${s.selector}-${s.page_route || ''}-${i}`}>
                            <td className="font-mono text-xs">
                              <div>{s.selector}</div>
                              {s.parent_heading && <div className="text-muted">Container: {s.parent_heading}</div>}
                              {s.reason && <div className="text-muted">{s.reason}</div>}
                            </td>
                            <td>
                              <Badge status={tier === 'unique_global' || tier === 'scoped_unique' ? 'passed' : tier === 'ambiguous' ? 'pending' : 'failed'}>
                                {tier.replace('_', ' ')} ({s.strategy})
                              </Badge>
                            </td>
                            <td className="font-mono text-xs">{s.page_route || 'Unvisited'}</td>
                            <td className="font-mono text-xs">
                              {s.verified_in_live_dom === false
                                ? '0 (not in live DOM)'
                                : `${s.match_count} (global: ${s.global_match_count ?? s.match_count})`}
                            </td>
                            <td className="font-mono text-xs">
                              {typeof s.confidence === 'number' ? `${Math.round(s.confidence * 100)}%` : '—'}
                            </td>
                            <td className="text-xs">
                              {s.source_component ? (
                                <button
                                  type="button"
                                  className="badge badge-queued"
                                  style={{ cursor: 'pointer' }}
                                  onClick={() => jumpToComponent(s.source_component)}
                                >
                                  {s.source_component}
                                </button>
                              ) : <span className="text-muted font-mono">Runtime DOM</span>}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
                <Paginator total={filteredSelectors.length} page={pageIdx} onChange={setPageIdx} />
              </div>
            )}

            {/* 10. EVIDENCE & LIMITATIONS */}
            {tab === 'limitations' && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: 12 }}>
                  <div className="card" style={{ background: 'var(--bg-elevated)', padding: '14px 16px' }}>
                    <div className="text-xs text-muted mb-1">Auth-Restricted Routes ({(limInv.auth_restricted_routes || []).length})</div>
                    {(limInv.auth_restricted_routes || []).length ? (
                      <div className="flex flex-wrap gap-1.5 mt-1">
                        {limInv.auth_restricted_routes.map(rt => (
                          <button key={rt} type="button" className="badge badge-pending" style={{ cursor: 'pointer' }} onClick={() => jumpToRoute(rt)}>
                            {rt}
                          </button>
                        ))}
                      </div>
                    ) : <div className="text-xs text-secondary">None detected</div>}
                  </div>

                  <div className="card" style={{ background: 'var(--bg-elevated)', padding: '14px 16px' }}>
                    <div className="text-xs text-muted mb-1">Static-Only / Unvisited Routes ({(limInv.static_only_routes || []).length})</div>
                    {(limInv.static_only_routes || []).length ? (
                      <div className="flex flex-wrap gap-1.5 mt-1">
                        {limInv.static_only_routes.map(rt => (
                          <span key={rt} className="badge badge-neutral">{rt}</span>
                        ))}
                      </div>
                    ) : <div className="text-xs text-secondary">All static routes visited or sampled</div>}
                  </div>

                  <div className="card" style={{ background: 'var(--bg-elevated)', padding: '14px 16px' }}>
                    <div className="text-xs text-muted mb-1">Failed / Inaccessible Routes ({(limInv.failed_routes || []).length})</div>
                    {(limInv.failed_routes || []).length ? (
                      <div className="flex flex-wrap gap-1.5 mt-1">
                        {limInv.failed_routes.map(rt => (
                          <span key={rt} className="badge badge-failed">{rt}</span>
                        ))}
                      </div>
                    ) : <div className="text-xs text-secondary">No failed route navigations</div>}
                  </div>
                </div>

                <div className="card">
                  <h3 style={{ fontSize: '0.9375rem', fontWeight: 600, marginBottom: 8 }}>Inspected Evidence vs Inferred Assumptions</h3>
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(280px, 1fr))', gap: 12 }}>
                    <div className="card" style={{ background: 'var(--bg-elevated)', padding: '12px 14px' }}>
                      <div className="text-xs mb-2" style={{ fontWeight: 600, color: 'var(--success)' }}>Direct Static Evidence</div>
                      <ul style={{ paddingLeft: 16 }}>
                        {(limInv.evidence || []).map((e, i) => <li key={i} className="text-xs text-secondary mb-1">{e}</li>)}
                      </ul>
                    </div>
                    <div className="card" style={{ background: 'var(--bg-elevated)', padding: '12px 14px' }}>
                      <div className="text-xs mb-2" style={{ fontWeight: 600, color: 'var(--warning)' }}>Unverified Assumptions</div>
                      {(limInv.assumptions || []).length ? (
                        <ul style={{ paddingLeft: 16 }}>
                          {limInv.assumptions.map((a, i) => <li key={i} className="text-xs text-secondary mb-1">{a}</li>)}
                        </ul>
                      ) : <div className="text-xs text-muted">No unverified assumptions recorded.</div>}
                    </div>
                  </div>
                </div>

                <div className="card">
                  <h3 style={{ fontSize: '0.9375rem', fontWeight: 600, marginBottom: 8 }}>Discovery Scope &amp; Safety Constraints</h3>
                  <ul style={{ paddingLeft: 18 }}>
                    {(limInv.static_limitations || []).map((l, i) => <li key={`s-${i}`} className="text-xs text-secondary mb-1">{l}</li>)}
                    {(limInv.runtime_limitations || []).map((l, i) => <li key={`r-${i}`} className="text-xs text-secondary mb-1">{l}</li>)}
                  </ul>
                </div>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}
