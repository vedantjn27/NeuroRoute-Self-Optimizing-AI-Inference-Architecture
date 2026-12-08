import {
  ArrowUpRight,
  ChevronLeft,
  ChevronRight,
  BarChart3,
  BookOpen,
  FlaskConical,
  GitBranch,
  LayoutDashboard,
  LogOut,
  FileBarChart2,
  Menu,
  Moon,
  Server,
  Shield,
  Sparkles,
  Sun,
  X,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { NavLink, Outlet } from "react-router";

import { Brand } from "@/components/brand";
import { StatusIndicator } from "@/components/status-indicator";
import { Button } from "@/components/ui/button";
import { useSession } from "@/lib/session";
import { cn } from "@/lib/utils";
import "@/light-theme.css";

const navigation = [
  { to: "/app", label: "Overview", icon: LayoutDashboard, end: true },
  { to: "/app/playground", label: "Playground", icon: Sparkles, end: false },
  { to: "/app/traces", label: "Execution traces", icon: GitBranch, end: false },
  { to: "/app/analytics", label: "Analytics", icon: BarChart3, end: false },
  { to: "/app/reports", label: "Review reports", icon: FileBarChart2, end: false },
  {
    to: "/app/providers",
    label: "Providers & models",
    icon: Server,
    end: false,
  },
  { to: "/app/knowledge", label: "Knowledge base", icon: BookOpen, end: false },
  {
    to: "/app/benchmarks",
    label: "Benchmarks",
    icon: FlaskConical,
    end: false,
  },
  { to: "/app/admin", label: "Administration & connection", icon: Shield, end: false },
];

export function AppShell() {
  const [menuOpen, setMenuOpen] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(() => { try { return window.localStorage.getItem("neuroroute-sidebar-collapsed") === "true"; } catch { return false; } });
  const [theme, setTheme] = useState<"dark" | "light">(() => {
    try { return window.localStorage.getItem("neuroroute-theme") === "light" ? "light" : "dark"; }
    catch { return "dark"; }
  });
  const menuButton = useRef<HTMLButtonElement>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  const { account, adminOverride, disconnect, signOut } = useSession();
  useEffect(() => {
    if (!menuOpen) return;
    closeButton.current?.focus();
    const onKeyDown = (event: globalThis.KeyboardEvent) => {
      if (event.key === "Escape") {
        setMenuOpen(false);
        menuButton.current?.focus();
      }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [menuOpen]);
  useEffect(() => { try { window.localStorage.setItem("neuroroute-theme", theme); } catch { /* Theme still works for this page. */ } }, [theme]);
  useEffect(() => { try { window.localStorage.setItem("neuroroute-sidebar-collapsed", String(sidebarCollapsed)); } catch { /* The current view still works. */ } }, [sidebarCollapsed]);
  return (
    <div className={cn("app-layout", theme === "light" && "theme-light", sidebarCollapsed && "app-layout-sidebar-collapsed")}>
      <a href="#main-content" className="skip-link">
        Skip to content
      </a>
      <aside
        className={cn("app-sidebar", menuOpen && "app-sidebar-open")}
        aria-label="Dashboard navigation"
      >
        <div className="sidebar-top">
          <Brand />
          <button className="sidebar-collapse" type="button" onClick={() => setSidebarCollapsed(true)} aria-label="Hide sidebar" title="Hide sidebar"><ChevronLeft size={19} /></button>
          <button
            ref={closeButton}
            className="mobile-close"
            type="button"
            onClick={() => setMenuOpen(false)}
            aria-label="Close menu"
          >
            <X size={20} />
          </button>
        </div>
        <p className="sidebar-caption">WORKSPACE</p>
        <nav className="sidebar-nav">
          {navigation.map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              onClick={() => setMenuOpen(false)}
              className={({ isActive }) =>
                cn("sidebar-link", isActive && "sidebar-link-active")
              }
            >
              <Icon size={18} />
              <span>{label}</span>
            </NavLink>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <div className="sidebar-system">
            <span className="sidebar-caption">SYSTEM</span>
            <StatusIndicator verbose />
          </div>
          <Button variant="ghost" asChild className="sidebar-site-link">
            <NavLink to="/">
              Visit site <ArrowUpRight size={16} />
            </NavLink>
          </Button>
        </div>
      </aside>
      {menuOpen && (
        <button
          className="mobile-scrim"
          type="button"
          aria-label="Close navigation"
          onClick={() => setMenuOpen(false)}
        />
      )}
      <div className="app-main-column">
        <header className="app-header">
          {sidebarCollapsed && <button className="sidebar-expand" type="button" onClick={() => setSidebarCollapsed(false)} aria-label="Show sidebar" title="Show sidebar"><ChevronRight size={19} /></button>}
          <button
            ref={menuButton}
            className="mobile-menu"
            type="button"
            aria-label="Open navigation"
            aria-expanded={menuOpen}
            onClick={() => setMenuOpen(true)}
          >
            <Menu size={21} />
          </button>
          <span className="app-header-title">NeuroRoute Console</span>
          <div className="app-header-actions">
            <button className="theme-toggle" type="button" onClick={() => setTheme((current) => current === "dark" ? "light" : "dark")} aria-label={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"} title={theme === "dark" ? "Light theme" : "Dark theme"}>{theme === "dark" ? <Sun size={17} /> : <Moon size={17} />}</button>
            <span
              className={cn("session-label", "session-label-connected")}
            >
              {account?.name}{adminOverride ? " · Admin key" : ""}
            </span>
            {adminOverride && (
              <Button
                variant="ghost"
                size="sm"
                onClick={disconnect}
                aria-label="Disconnect API key"
              >
                <LogOut size={16} />{" "}
                <span className="header-action-text">Disconnect</span>
              </Button>
            )}
            <Button variant="ghost" size="sm" onClick={() => void signOut()} aria-label="Sign out"><LogOut size={16} /><span className="header-action-text">Sign out</span></Button>
          </div>
        </header>
        <main id="main-content" className="app-content">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
