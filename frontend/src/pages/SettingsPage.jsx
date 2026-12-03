import { useState } from 'react';
import { readPreferences, savePreferences } from '../api/preferences';
import { apiDate } from '../api/time';
import { useAuth } from '../AuthContext.jsx';
import { User, Shield, Info, CheckCircle2, Sliders } from 'lucide-react';
import { Alert, PageHeader } from '../components/ui.jsx';

function Section({ icon: Icon, title, children }) {
  return (
    <div className="card mb-4" style={{ padding: '18px 20px' }}>
      <div
        className="flex items-center gap-2 mb-4"
        style={{ borderBottom: '1px solid var(--border-primary)', paddingBottom: 10 }}
      >
        <Icon size={15} style={{ color: 'var(--accent)' }} />
        <h2 style={{ fontSize: '0.875rem', fontWeight: 600, color: 'var(--text-primary)' }}>
          {title}
        </h2>
      </div>
      {children}
    </div>
  );
}

export default function SettingsPage() {
  const { user } = useAuth();
  const [saved, setSaved] = useState(false);

  const [defaults,setDefaults]=useState(readPreferences);
  function update(field,value){setSaved(false);setDefaults(previous=>({...previous,[field]:value}));}
  function showSaved(event){event.preventDefault();savePreferences(defaults);setSaved(true);}

  return (
    <div className="main-area">
      <PageHeader
        title="Settings"
        subtitle="Your account and defaults for new test runs."
      />

      <div className="page-content"><div className="settings-grid">
        {saved && (
          <Alert type="success" style={{ marginBottom: 16 }}>
            <span className="flex items-center gap-1.5">
              <CheckCircle2 size={14} /> Execution preferences successfully updated
            </span>
          </Alert>
        )}

        {/* Account Details */}
        <Section icon={User} title="Developer Account">
          <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            <div className="form-group">
              <label className="form-label">Username</label>
              <input
                className="input"
                defaultValue={user?.username || ''}
                readOnly
                style={{ background: 'var(--bg-elevated)', color: 'var(--text-secondary)', cursor: 'default' }}
              />
            </div>
            <div className="form-group">
              <label className="form-label">Email Address</label>
              <input
                className="input"
                defaultValue={user?.email || ''}
                readOnly
                style={{ background: 'var(--bg-elevated)', color: 'var(--text-secondary)', cursor: 'default' }}
              />
            </div>
            <div className="form-group">
              <label className="form-label">Account Identifier</label>
              <input
                className="input font-mono text-xs"
                defaultValue={user?.id || ''}
                readOnly
                style={{ background: 'var(--bg-elevated)', color: 'var(--text-muted)', cursor: 'default' }}
              />
            </div>
            <div className="form-group">
              <label className="form-label">Registration Timestamp</label>
              <input
                className="input font-mono text-xs"
                defaultValue={user?.created_at ? apiDate(user.created_at).toLocaleString() : 'Active session'}
                readOnly
                style={{ background: 'var(--bg-elevated)', color: 'var(--text-muted)', cursor: 'default' }}
              />
            </div>
          </div>
        </Section>

        {/* Execution Defaults */}
        <Section icon={Sliders} title="Execution defaults on this device">
          <form onSubmit={showSaved}>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
            <div className="form-group">
              <label className="form-label">Target Browser Engine</label>
              <select aria-label="Browser engine" className="select font-mono text-xs" value={defaults.browser} onChange={e=>update('browser',e.target.value)}>
                <option value="chromium">Chromium (Default)</option>
                <option value="firefox">Firefox</option>
                <option value="webkit">WebKit (Safari)</option>
              </select>
            </div>
            <div className="form-group">
              <label className="form-label">Viewport Dimensions</label>
              <select aria-label="Viewport dimensions" className="select font-mono text-xs" value={defaults.viewport} onChange={e=>update('viewport',e.target.value)}>
                <option value="1280x720">1280 × 720 (Desktop HD)</option>
                <option value="1920x1080">1920 × 1080 (Desktop FHD)</option>
                <option value="375x812">375 × 812 (Mobile Portrait)</option>
              </select>
            </div>
            <div className="form-group">
              <label className="form-label">Default Step Timeout (ms)</label>
              <input aria-label="Manual step timeout" type="number" className="input font-mono text-xs" value={defaults.timeout_ms} required min={1} onChange={e=>update("timeout_ms",e.target.valueAsNumber || "")}/>
            </div>
            <div className="form-group">
              <label className="form-label">Max Retries on Failure</label>
              <input aria-label="Manual step retries" type="number" className="input font-mono text-xs" value={defaults.retry_count} required min={0} max={5} onChange={e=>update("retry_count",e.target.value==="" ? "" : e.target.valueAsNumber)}/>
            </div>
          </div>

          <p className="text-xs text-muted mt-4">Browser and viewport apply to new runs. Timeout and retries apply to new manual steps. The worker manages screenshot capture and locator recovery.</p>
          <button className="btn btn-primary btn-sm mt-4" type="submit">Save Preferences</button>
          </form>
        </Section>

        <details className="technical-notes"><summary>Technical details and security</summary><div>        {/* Platform Security Checklist */}
        <Section icon={Shield} title="Platform Security Posture">
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            {[
              ['Authentication', 'API requests use your signed session token.'],
              ['Project ownership', 'Plans, runs and evidence belong to their project owner.'],
              ['Target validation', 'The API validates the URL when you create a project.'],
              ['Artifact access', 'Downloads require your authenticated session.'],
            ].map(([label, desc]) => (
              <div
                key={label}
                style={{
                  display: 'flex',
                  alignItems: 'flex-start',
                  gap: 10,
                  padding: '8px 10px',
                  background: 'var(--bg-elevated)',
                  borderRadius: 'var(--radius-sm)',
                  border: '1px solid var(--border-subtle)',
                }}
              >
                <CheckCircle2 size={14} style={{ color: 'var(--success)', flexShrink: 0, marginTop: 2 }} />
                <div>
                  <div style={{ fontWeight: 600, fontSize: '0.8125rem', color: 'var(--text-primary)' }}>
                    {label}
                  </div>
                  <div className="text-xs text-muted mt-0.5">{desc}</div>
                </div>
              </div>
            ))}
          </div>
        </Section>

        {/* System Stack Info */}
        <Section icon={Info} title="TestSphere Architecture">
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            {[
              ['Application', 'TestSphere'],
              ['API & Server', 'FastAPI · SQLAlchemy ORM · Uvicorn'],
              ['Plan generation', 'Groq (primary) · Gemini (optional) · deterministic fallback'],
              ['Browser testing', 'Playwright'],
              ['Task Pipeline', 'Celery Workers · Redis Broker (Optional)'],
            ].map(([k, v]) => (
              <div
                key={k}
                className="flex items-center justify-between"
                style={{ padding: '6px 0', borderBottom: '1px solid var(--border-subtle)' }}
              >
                <span className="text-xs text-muted">{k}</span>
                <span className="font-mono text-xs text-primary">{v}</span>
              </div>
            ))}
          </div>
        </Section>
</div></details>
      </div></div>
    </div>
  );
}
