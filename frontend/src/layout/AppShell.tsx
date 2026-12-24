import { NavLink, Outlet } from "react-router-dom";
import { useAuth } from "../auth/AuthProvider";
import { ServerBanner } from "../components/ServerStatus";

const TABS: { label: string; to?: string }[] = [
  { label: "Overview", to: "/" },
  { label: "Ledger", to: "/ledger" },
  { label: "Products", to: "/products" },
  { label: "Payouts", to: "/payouts" },
  { label: "Exceptions", to: "/exceptions" },
  { label: "Taxes", to: "/taxes" },
  { label: "Forecast", to: "/forecast" },
  { label: "Copilot", to: "/copilot" },
  { label: "Channels", to: "/channels" },
  { label: "Share", to: "/share" },
];

export function AppShell() {
  const { me, signOut } = useAuth();
  return (
    <div className="min-h-screen">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-10 focus:rounded-md focus:bg-white focus:px-3 focus:py-2 focus:text-sm">
        Skip to content
      </a>
      <header className="border-b border-stone-200 bg-white">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-4 py-3">
          <div className="flex items-center gap-2">
            <span className="text-xl font-semibold tracking-tight text-kita-700">Kita</span>
            {me?.is_demo && (
              <span className="rounded-full bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-800">
                Demo · synthetic data
              </span>
            )}
          </div>
          <div className="flex items-center gap-3 text-sm">
            <span className="font-medium">{me?.seller.name}</span>
            <button className="btn-ghost py-1" onClick={() => void signOut()}>
              Sign out
            </button>
          </div>
        </div>
        <nav className="mx-auto flex max-w-6xl gap-1 overflow-x-auto px-4" aria-label="Main">
          {TABS.map((t) =>
            t.to ? (
              <NavLink
                key={t.label}
                to={t.to}
                end={t.to === "/"}
                className={({ isActive }) =>
                  `whitespace-nowrap border-b-2 px-3 py-2 text-sm ${
                    isActive ? "border-kita-600 font-medium text-kita-700" : "border-transparent text-stone-600 hover:text-stone-900"
                  }`
                }
              >
                {t.label}
              </NavLink>
            ) : (
              <span
                key={t.label}
                className="cursor-not-allowed whitespace-nowrap border-b-2 border-transparent px-3 py-2 text-sm text-stone-400"
                title="Coming soon"
              >
                {t.label} <span className="text-[10px] uppercase">soon</span>
              </span>
            ),
          )}
        </nav>
      </header>
      <ServerBanner />
      <main id="main" tabIndex={-1} className="mx-auto max-w-6xl px-4 py-6 focus:outline-none">
        <Outlet />
      </main>
      <footer className="mx-auto max-w-6xl px-4 pb-8 text-xs muted">
        Kita is a portfolio project. All demo data is synthetic. Fee rates are illustrative. Not tax advice.
      </footer>
    </div>
  );
}
