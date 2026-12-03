import { useState, useRef, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Upload, CheckCircle2, FileArchive, Monitor, AlertTriangle,
  ArrowRight, ArrowLeft, RefreshCw, ShieldCheck,
} from 'lucide-react';
import { uploadsApi, projectAnalysisApi } from '../api/client.js';
import { Alert, Spinner, ProgressBar, PageHeader, Badge } from '../components/ui.jsx';

function DropZone({ onFile, onClear, file, progress, uploading, uploadResult, uploadError }) {
  const inputRef = useRef();
  const [dragging, setDragging] = useState(false);

  const handleDrop = useCallback((e) => {
    e.preventDefault();
    setDragging(false);
    const f = e.dataTransfer.files[0];
    if (f) onFile(f);
  }, [onFile]);

  const isValid = uploadResult && uploadResult.validation_status === 'valid';

  return (
    <div>
      <div
        onDragOver={e => { e.preventDefault(); setDragging(true); }}
        onDragLeave={() => setDragging(false)}
        onDrop={handleDrop}
        onClick={() => !uploading && inputRef.current?.click()}
        className={`drop-zone ${dragging ? 'dragging' : ''}`}
        style={{
          borderStyle: file ? 'solid' : 'dashed',
          borderColor: uploadError
            ? 'var(--failure-border)'
            : isValid
              ? 'var(--success-border)'
              : undefined,
          background: uploadError
            ? 'var(--failure-bg)'
            : isValid
              ? 'var(--success-bg)'
              : undefined,
          cursor: uploading ? 'wait' : 'pointer',
        }}
      >
        <input
          ref={inputRef}
          type="file"
          accept=".zip"
          data-testid="zip-file-input"
          style={{ display: 'none' }}
          onChange={e => {
            if (e.target.files?.[0]) onFile(e.target.files[0]);
            e.target.value = '';
          }}
        />
        {file ? (
          <div>
            <FileArchive
              size={30}
              style={{
                color: uploadError ? 'var(--failure)' : isValid ? 'var(--success)' : 'var(--accent)',
                margin: '0 auto 8px',
              }}
            />
            <div style={{ fontWeight: 600, color: 'var(--text-primary)', fontSize: '0.875rem' }}>
              {file.name}
            </div>
            <div className="text-xs text-muted mt-1 font-mono">
              {(file.size / 1024 / 1024).toFixed(2)} MB · Click to replace ZIP
            </div>
          </div>
        ) : (
          <div>
            <Upload size={30} className="drop-zone-icon" />
            <h3 style={{ fontSize: '0.875rem', fontWeight: 600, color: 'var(--text-primary)' }}>
              Choose source code ZIP archive or drag and drop
            </h3>
            <p className="text-xs text-muted mt-1">
              Supports frontend, backend, and full-stack repositories (.zip up to 100 MB). Analyzed locally without executing uploaded code.
            </p>
          </div>
        )}
      </div>

      {uploading && (
        <div style={{ marginTop: 12 }}>
          <div className="flex items-center justify-between mb-2">
            <span className="text-xs text-secondary flex items-center gap-1.5">
              <Spinner size="sm" /> Uploading and validating ZIP archive…
            </span>
            <span className="text-xs font-mono text-muted">{progress}%</span>
          </div>
          <ProgressBar value={progress} max={100} color="accent" />
        </div>
      )}

      {uploadError && (
        <Alert type="error" style={{ marginTop: 12 }}>
          <div style={{ fontWeight: 600 }}>Source ZIP Validation Failed</div>
          <div className="text-xs mt-1">{uploadError}</div>
          {file && (
            <button
              type="button"
              className="btn btn-secondary btn-sm mt-2"
              onClick={(e) => { e.stopPropagation(); onClear(); }}
            >
              Clear Archive
            </button>
          )}
        </Alert>
      )}

      {isValid && (
        <div
          style={{
            marginTop: 12,
            padding: '11px 14px',
            background: 'var(--success-bg)',
            border: '1px solid var(--success-border)',
            borderRadius: 'var(--radius)',
            display: 'flex',
            alignItems: 'flex-start',
            justifyContent: 'space-between',
            gap: 10,
          }}
        >
          <div className="flex items-start gap-2.5">
            <CheckCircle2 size={16} style={{ color: 'var(--success)', flexShrink: 0, marginTop: 2 }} />
            <div>
              <div style={{ fontWeight: 600, fontSize: '0.8125rem', color: 'var(--success)' }}>
                Source Archive Verified
              </div>
              <div className="text-xs text-secondary mt-1">
                Detected Stack:{' '}
                <strong style={{ color: 'var(--text-primary)' }}>
                  {uploadResult.framework || 'Source Repository'}
                </strong>
                {uploadResult.package_manager && (
                  <>
                    {' · '}Package Manager:{' '}
                    <strong style={{ color: 'var(--text-primary)' }}>{uploadResult.package_manager}</strong>
                  </>
                )}
              </div>
            </div>
          </div>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={(e) => { e.stopPropagation(); onClear(); }}
          >
            Replace
          </button>
        </div>
      )}
    </div>
  );
}

const MATCH_STATUS_LABEL = {
  strong_match: 'Strong Match',
  partial_match: 'Partial Match',
  weak_match: 'Weak Match',
  mismatch: 'Mismatch Detected',
  unable_to_determine: 'Unable to Determine',
};

const MATCH_BADGE_MAP = {
  strong_match: 'passed',
  partial_match: 'pending',
  weak_match: 'failed',
  mismatch: 'failed',
  unable_to_determine: 'failed',
};

export default function NewProjectPage() {
  const navigate = useNavigate();
  const [form, setForm] = useState({
    name: '',
    description: '',
    target_url: '',
  });
  const [file, setFile] = useState(null);
  const [uploading, setUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [uploadResult, setUploadResult] = useState(null);
  const [uploadError, setUploadError] = useState('');

  const [analyzing, setAnalyzing] = useState(false);
  const [analysisPhase, setAnalysisPhase] = useState('');
  const [error, setError] = useState('');
  const [matchConfirmation, setMatchConfirmation] = useState(null);

  const handleClearFile = () => {
    setFile(null);
    setUploadResult(null);
    setUploadError('');
    setUploadProgress(0);
    setMatchConfirmation(null);
  };

  const handleFile = async (f) => {
    if (!f) return;
    if (!f.name.toLowerCase().endsWith('.zip')) {
      setFile(f);
      setUploadResult(null);
      setUploadError('Only .zip source archives are accepted.');
      return;
    }
    setFile(f);
    setUploading(true);
    setUploadError('');
    setUploadResult(null);
    setUploadProgress(0);
    setMatchConfirmation(null);

    try {
      const res = await uploadsApi.upload(f, setUploadProgress);
      if (res.validation_status !== 'valid') {
        const msg = (res.validation_errors || ['Uploaded archive failed validation.']).join(' ');
        setUploadError(msg);
        setUploadResult(null);
      } else {
        setUploadResult(res);
        if (!form.name.trim()) {
          const baseName = f.name.replace(/\.zip$/i, '').replace(/[-_]+/g, ' ').trim();
          if (baseName) {
            setForm(prev => ({ ...prev, name: baseName }));
          }
        }
      }
    } catch (e) {
      setUploadError(e.message || 'Archive upload failed.');
    } finally {
      setUploading(false);
    }
  };

  const canSubmit = Boolean(
    form.name.trim()
    && uploadResult?.id
    && uploadResult?.validation_status === 'valid'
    && form.target_url.trim()
    && !uploading
    && !analyzing
  );

  const runAnalyzeAndCreate = async (forceCreate = false) => {
    setAnalyzing(true);
    setError('');
    setAnalysisPhase('Validating ZIP & probing running application via local Playwright engine…');
    try {
      const res = await projectAnalysisApi.analyzeAndCreate({
        name: form.name.trim(),
        description: form.description.trim() || null,
        upload_id: uploadResult.id,
        target_url: form.target_url.trim(),
        force_create: forceCreate,
      });

      if (res.created && res.project?.id) {
        navigate(`/projects/${res.project.id}/analysis`);
        return;
      }

      if (res.requires_confirmation && res.match_validation) {
        setMatchConfirmation(res.match_validation);
        setAnalyzing(false);
        setAnalysisPhase('');
        return;
      }

      setError('Project analysis completed without creating a project record.');
    } catch (e) {
      setError(e.message || 'Project validation and analysis failed.');
    } finally {
      setAnalyzing(false);
      setAnalysisPhase('');
    }
  };

  return (
    <div className="main-area">
      <PageHeader
        title="New Project — Upload & Local Analysis"
        subtitle="Provide your source code ZIP and running local application URL so TestSphere can validate, inspect, and understand your application before test planning."
        back={() => navigate('/projects')}
      />

      <div className="page-content">
        <div className="wizard-shell" style={{ maxWidth: 780 }}>
          <div className="card" style={{ padding: '24px 26px' }}>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr', gap: 14 }}>
                <div className="form-group">
                  <label className="form-label" htmlFor="proj-name">
                    Project Name *
                  </label>
                  <input
                    id="proj-name"
                    data-testid="project-name-input"
                    className="input"
                    placeholder="e.g. ShopSphere E-Commerce"
                    value={form.name}
                    onChange={e => setForm(f => ({ ...f, name: e.target.value }))}
                  />
                </div>

                <div className="form-group">
                  <label className="form-label" htmlFor="proj-desc">
                    Description (optional)
                  </label>
                  <textarea
                    id="proj-desc"
                    data-testid="project-description-input"
                    className="textarea"
                    rows={2}
                    placeholder="Brief overview of what this application does or testing scope"
                    value={form.description}
                    onChange={e => setForm(f => ({ ...f, description: e.target.value }))}
                  />
                </div>
              </div>

              {/* Mandatory Input A: Source Code ZIP */}
              <div
                style={{
                  borderTop: '1px solid var(--border-subtle)',
                  paddingTop: 18,
                }}
              >
                <div className="flex items-center justify-between mb-2">
                  <label className="form-label" style={{ marginBottom: 0 }}>
                    1. Source Code Archive (.zip) *
                  </label>
                  <span className="text-xs text-muted">Mandatory</span>
                </div>
                <p className="text-xs text-muted mb-3">
                  Upload a ZIP of your project root (or a nested top folder). Secret <code>.env</code> values are never extracted or stored.
                </p>
                <DropZone
                  file={file}
                  onFile={handleFile}
                  onClear={handleClearFile}
                  progress={uploadProgress}
                  uploading={uploading}
                  uploadResult={uploadResult}
                  uploadError={uploadError}
                />
              </div>

              {/* Mandatory Input B: Running Local Application URL */}
              <div
                style={{
                  borderTop: '1px solid var(--border-subtle)',
                  paddingTop: 18,
                }}
              >
                <div className="flex items-center justify-between mb-2">
                  <label className="form-label" htmlFor="proj-url" style={{ marginBottom: 0 }}>
                    2. Running Application URL *
                  </label>
                  <span className="text-xs text-muted">Mandatory</span>
                </div>
                <div
                  className="text-xs text-muted mb-2 flex items-start gap-2"
                  style={{
                    background: 'var(--bg-elevated)',
                    border: '1px solid var(--border-primary)',
                    borderRadius: 'var(--radius)',
                    padding: '9px 12px',
                  }}
                >
                  <Monitor size={14} style={{ color: 'var(--accent)', flexShrink: 0, marginTop: 2 }} />
                  <div>
                    Start your application locally first, then enter its reachable URL (e.g.{' '}
                    <code>http://localhost:5175</code> or <code>http://127.0.0.1:3000</code>). If TestSphere backend runs inside Docker, use{' '}
                    <code>http://host.docker.internal:PORT</code>.
                  </div>
                </div>
                <input
                  id="proj-url"
                  data-testid="target-url-input"
                  className="input font-mono text-xs"
                  placeholder="http://localhost:5175"
                  value={form.target_url}
                  onChange={e => {
                    setForm(f => ({ ...f, target_url: e.target.value }));
                    setMatchConfirmation(null);
                  }}
                />
              </div>

              {analyzing && (
                <div
                  style={{
                    padding: '14px 16px',
                    background: 'var(--accent-bg)',
                    border: '1px solid var(--accent-border)',
                    borderRadius: 'var(--radius)',
                  }}
                >
                  <div className="flex items-center gap-2.5">
                    <Spinner size="sm" />
                    <div>
                      <div style={{ fontWeight: 600, fontSize: '0.8125rem', color: 'var(--text-primary)' }}>
                        Running Local Analysis Engine (0 AI Calls)
                      </div>
                      <div className="text-xs text-secondary mt-0.5">
                        {analysisPhase || 'Inspecting source files, exploring live DOM read-only, correlating components, and building HTML/PDF/JSON reports…'}
                      </div>
                    </div>
                  </div>
                </div>
              )}

              {error && (
                <Alert type="error">
                  <div style={{ fontWeight: 600 }}>Validation / Analysis Error</div>
                  <div className="text-xs mt-1">{error}</div>
                </Alert>
              )}

              {/* Explicit mismatch / weak match confirmation gate — never auto-approved */}
              {matchConfirmation && (
                <div
                  style={{
                    border: '1px solid var(--warning-border)',
                    background: 'var(--warning-bg)',
                    borderRadius: 'var(--radius)',
                    padding: '16px 18px',
                  }}
                >
                  <div className="flex items-center justify-between gap-2 mb-2">
                    <div className="flex items-center gap-2">
                      <AlertTriangle size={17} style={{ color: 'var(--warning)' }} />
                      <strong style={{ fontSize: '0.875rem', color: 'var(--text-primary)' }}>
                        Source-to-Live Match Verification Warning
                      </strong>
                    </div>
                    <Badge status={MATCH_BADGE_MAP[matchConfirmation.match_status] || 'failed'}>
                      {MATCH_STATUS_LABEL[matchConfirmation.match_status] || matchConfirmation.match_status} · {matchConfirmation.confidence}%
                    </Badge>
                  </div>

                  <p className="text-xs text-secondary mb-3">{matchConfirmation.summary}</p>

                  {matchConfirmation.conflicting_evidence?.length > 0 && (
                    <div className="mb-2">
                      <div className="text-xs" style={{ fontWeight: 600, color: 'var(--failure)' }}>
                        Conflicting Evidence:
                      </div>
                      <ul style={{ paddingLeft: 18, marginTop: 4 }}>
                        {matchConfirmation.conflicting_evidence.map((ev, idx) => (
                          <li key={idx} className="text-xs text-primary">{ev}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {matchConfirmation.supporting_evidence?.length > 0 && (
                    <div className="mb-2">
                      <div className="text-xs" style={{ fontWeight: 600, color: 'var(--success)' }}>
                        Supporting Evidence:
                      </div>
                      <ul style={{ paddingLeft: 18, marginTop: 4 }}>
                        {matchConfirmation.supporting_evidence.map((ev, idx) => (
                          <li key={idx} className="text-xs text-secondary">{ev}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {matchConfirmation.missing_evidence?.length > 0 && (
                    <div className="mb-3">
                      <div className="text-xs text-muted" style={{ fontWeight: 600 }}>
                        Missing Signals:
                      </div>
                      <ul style={{ paddingLeft: 18, marginTop: 4 }}>
                        {matchConfirmation.missing_evidence.map((ev, idx) => (
                          <li key={idx} className="text-xs text-muted">{ev}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                  <div className="flex items-center justify-end gap-2 mt-3">
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() => setMatchConfirmation(null)}
                    >
                      Fix ZIP or URL
                    </button>
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      data-testid="confirm-override-btn"
                      disabled={analyzing}
                      onClick={() => runAnalyzeAndCreate(true)}
                    >
                      <ShieldCheck size={13} /> Save Project &amp; Inspect Report Anyway
                    </button>
                  </div>
                </div>
              )}
            </div>
          </div>

          <div className="flex items-center justify-between mt-5">
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => navigate('/projects')}
              disabled={analyzing}
            >
              <ArrowLeft size={13} /> Cancel
            </button>

            <button
              type="button"
              data-testid="analyze-create-btn"
              className="btn btn-primary btn-sm"
              disabled={!canSubmit}
              onClick={() => runAnalyzeAndCreate(false)}
            >
              {analyzing ? (
                <>
                  <Spinner size="sm" /> Analyzing Project…
                </>
              ) : matchConfirmation ? (
                <>
                  <RefreshCw size={13} /> Re-validate Match &amp; Analyze
                </>
              ) : (
                <>
                  Validate, Analyze &amp; Create Project <ArrowRight size={13} />
                </>
              )}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
