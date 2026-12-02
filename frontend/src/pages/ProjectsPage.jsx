import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  FolderOpen, Plus, Globe, Monitor, Upload
} from 'lucide-react';
import { projectsApi } from '../api/client.js';
import { Badge, EmptyState, SkeletonCard, PageHeader, SearchInput } from '../components/ui.jsx';

import { timeAgo } from '../api/time';

const TYPE_CONFIG = {
  url: { label: 'Deployed URL', icon: Globe },
  local_url: { label: 'Local URL', icon: Monitor },
  zip_upload: { label: 'ZIP Archive', icon: Upload },
};

export default function ProjectsPage() {
  const [projects, setProjects] = useState([]);
  const [search, setSearch]     = useState('');
  const [typeFilter, setTypeFilter] = useState('all');
  const [loading, setLoading]   = useState(true);
  const [error, setError]       = useState('');
  const navigate = useNavigate();

  useEffect(()=>{
    let alive=true;
    projectsApi.list().then(list=>{if(alive)setProjects(list);})
      .catch(err=>{if(alive)setError(err.message);}).finally(()=>{if(alive)setLoading(false);});
    return ()=>{alive=false;};
  },[]);
  const filtered=projects.filter(p=>(typeFilter==='all' || p.project_type===typeFilter) &&
    [p.name,p.target_url].some(value=>value?.toLowerCase().includes(search.trim().toLowerCase())));

  return (
    <div className="main-area">
      <PageHeader
        title="Projects"
        subtitle={`${projects.length} configured test application${projects.length !== 1 ? 's' : ''}`}
        actions={
          <button className="btn btn-primary btn-sm" onClick={() => navigate('/projects/new')}>
            <Plus size={13} />
            <span>New Project</span>
          </button>
        }
      />

      <div className="page-content">
        {/* Controls Toolbar */}
        <div className="list-toolbar flex items-center justify-between gap-4 mb-4">
          <SearchInput
            value={search}
            onChange={e=>setSearch(e.target.value)}
            placeholder="Search projects by name or URL…"
            maxWidth={320}
          />

          {/* Type Filter Tabs */}
          <div className="tabs" style={{ marginBottom: 0, borderBottom: 'none' }}>
            {[
              { id: 'all', label: `All (${projects.length})` },
              { id: 'url', label: 'Deployed URLs' },
              { id: 'local_url', label: 'Local Dev' },
              { id: 'zip_upload', label: 'ZIP Archives' },
            ].map(tab => (
              <button
                key={tab.id}
                className={`tab-item ${typeFilter === tab.id ? 'active' : ''}`}
                onClick={() => setTypeFilter(tab.id)}
              >
                {tab.label}
              </button>
            ))}
          </div>
        </div>

        {loading ? (
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(320px, 1fr))', gap: 14 }}>
            {[...Array(6)].map((_, i) => <SkeletonCard key={i} />)}
          </div>
        ) : error ? (
          <div className="alert alert-error">{error}</div>
        ) : filtered.length === 0 ? (
          <EmptyState
            icon={FolderOpen}
            title={search || typeFilter !== 'all' ? 'No matching projects found' : 'No projects created yet'}
            description={
              search || typeFilter !== 'all'
                ? 'Try clearing your search term or selecting another project type filter.'
                : 'Create your first project to connect a target application and begin autonomous QA.'
            }
            action={
              !search && (
                <button className="btn btn-primary btn-sm" onClick={() => navigate('/projects/new')}>
                  <Plus size={13} /> Create Project
                </button>
              )
            }
          />
        ) : (
          <div className="project-directory">{filtered.map(p=>{
            const {label,icon:Icon}=TYPE_CONFIG[p.project_type] || {label:p.project_type,icon:Globe};
            return <Link to={'/projects/'+p.id} key={p.id} className="directory-row"><Icon size={20}/>
              <span className="directory-name"><strong>{p.name}</strong><small>{[p.target_url,p.description].filter(Boolean).join(' · ') || label}</small></span>
              <span className="directory-type">{[label,p.framework,p.package_manager].filter(Boolean).join(' · ')}</span>
              <Badge status={p.status}/><small className="directory-time">{timeAgo(p.updated_at || p.created_at)}</small></Link>
          })}</div>
        )}
      </div>
    </div>
  );
}
