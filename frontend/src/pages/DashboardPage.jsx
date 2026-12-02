import { useState, useEffect } from "react";
import { Link } from "react-router-dom";
import { ArrowUpRight, Folder, Plus, ChevronRight } from "lucide-react";
import { projectsApi } from "../api/client";
import BrowserSimulation from "../components/BrowserSimulation";
import { timeAgo } from "../api/time";
import { Badge, PageHeader, Alert, SkeletonCard } from "../components/ui";

function duration(ms) {
  if (ms == null) return "—";
  return ms < 1000 ? ms + " ms" : (ms / 1000).toFixed(1) + " s";
}
function SectionTitle({ title, to }) {
  return (
    <div className="ledger-heading">
      <h2>{title}</h2>
      <Link to={to}>
        View all <ArrowUpRight size={14} />
      </Link>
    </div>
  );
}

export default function DashboardPage() {
  const [workspace, setWorkspace] = useState(null),
    [error, setError] = useState("");
  useEffect(() => {
    let live = true;
    Promise.all([projectsApi.dashboard(), projectsApi.list()])
      .then(([stats, projects]) => {
        if (live) setWorkspace({ stats, projects });
      })
      .catch((e) => {
        if (live) setError(e.message);
      });
    return () => {
      live = false;
    };
  }, []);
  const stats = workspace?.stats;
  return (
    <div className="main-area">
      <PageHeader
        title="Overview"
        subtitle="Testing activity across your projects."
        actions={
          <Link className="btn btn-primary" to="/projects/new">
            <Plus size={15} /> New project
          </Link>
        }
      />
      <div className="page-content ledger">
        {error ? (
          <Alert type="error">{error}</Alert>
        ) : !workspace ? (
          <SkeletonCard />
        ) : (
          <>
            <dl className="ledger-stats">
              {[
                ["Projects", stats.total_projects],
                ["Runs", stats.total_runs],
                ["Pass rate", stats.total_runs ? stats.pass_rate + "%" : "—"],
                ["Failed runs", stats.total_failed],
                ["Avg. duration", duration(stats.avg_duration_ms)],
                ["Healed steps", stats.healed_steps],
              ].map(([key, value]) => (
                <div key={key}>
                  <dt>{key}</dt>
                  <dd>{value}</dd>
                </div>
              ))}
            </dl>
            <div className="ledger-columns">
              <section>
                <SectionTitle title="Recent runs" to="/runs" />
                {stats.recent_runs.length ? (
                  <ol className="execution-ledger">
                    {stats.recent_runs.map((run) => (
                      <li key={run.id}>
                        <Link to={"/runs/" + run.id}>
                          <i className={"history-dot state-" + run.status} />
                          <div className="run-title">
                            <strong>
                              {workspace.projects.find(
                                (p) => p.id === run.project_id,
                              )?.name || "Test run"}
                            </strong>
                            <small>
                              {run.id.slice(0, 8)} ·{" "}
                              {timeAgo(run.started_at || run.created_at)} ·{" "}
                              {run.passed_steps ?? 0}/{run.total_steps ?? 0}{" "}
                              passed
                            </small>
                          </div>
                          <span className="ledger-duration">
                            {duration(run.duration_ms)}
                          </span>
                          <Badge status={run.status} />
                          <ChevronRight size={14} />
                        </Link>
                      </li>
                    ))}
                  </ol>
                ) : (
                  <div className="ledger-empty">
                    <h3>No runs yet</h3>
                    <p>Approve a test plan to run your first browser test.</p>
                    <Link
                      to={
                        workspace.projects.length ? "/plans" : "/projects/new"
                      }
                    >
                      {workspace.projects.length
                        ? "Open test plans"
                        : "Create a project"}{" "}
                      →
                    </Link>
                  </div>
                )}
              </section>
              <section>
                <SectionTitle title="Projects" to="/projects" />
                {workspace.projects.length ? (
                  workspace.projects.slice(0, 5).map((p) => (
                    <Link
                      className="ledger-project"
                      key={p.id}
                      to={"/projects/" + p.id}
                    >
                      <Folder size={19} />
                      <span>
                        <strong>{p.name}</strong>
                        <small>
                          {p.target_url ||
                            p.framework ||
                            "Uploaded application"}
                        </small>
                      </span>
                      <ChevronRight size={14} />
                    </Link>
                  ))
                ) : (
                  <div className="ledger-empty">
                    <p>
                      Connect a URL or upload an application to create your
                      first project.
                    </p>
                  </div>
                )}
              </section>
            </div>
            <details className="console-demo">
              <summary>Try a browser test · example simulation</summary>
              <BrowserSimulation />
            </details>
          </>
        )}
      </div>
    </div>
  );
}
