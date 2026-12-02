import { NavLink, useNavigate } from "react-router-dom";
import { useEffect, useState } from "react";
import { Orbit, Menu, X, LogOut } from "lucide-react";
import { useAuth } from "../AuthContext";
const sections = [
  ["/dashboard", "Overview"],
  ["/projects", "Projects"],
  ["/plans", "Test plans"],
  ["/runs", "Runs"],
  ["/settings", "Settings"],
];
export default function Sidebar() {
  const [open, setOpen] = useState(false);
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  useEffect(() => {
    if (!open) return;
    const close = (e) => {
      if (e.key === "Escape") setOpen(false);
    };
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, [open]);
  return (
    <header className="workspace-bar">
      <div>
        <NavLink
          to="/dashboard"
          className="workspace-brand"
          onClick={() => setOpen(false)}
        >
          <Orbit size={22} />
          TestSphere
        </NavLink>
        <nav
          id="workspace-nav"
          aria-label="Workspace"
          className={open ? "is-open" : ""}
        >
          {sections.map(([to, label]) => (
            <NavLink key={to} to={to} onClick={() => setOpen(false)}>
              {label}
            </NavLink>
          ))}
        </nav>
        <button
          className="session-exit"
          title="Sign out"
          aria-label="Sign out"
          onClick={() => {
            logout();
            navigate("/login");
          }}
        >
          <span>{user?.username}</span>
          <LogOut size={15} />
        </button>
        <button
          className="compact-menu"
          aria-label={open ? "Close navigation" : "Open navigation"}
          aria-controls="workspace-nav"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
        >
          {open ? <X size={20} /> : <Menu size={20} />}
        </button>
      </div>
    </header>
  );
}
