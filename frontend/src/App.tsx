import { Navigate, Route, Routes } from "react-router-dom";
import { useAuth } from "./auth/AuthProvider";
import { ServerBanner, StartupScreen } from "./components/ServerStatus";
import { AppShell } from "./layout/AppShell";
import { Channels } from "./pages/Channels";
import { Copilot } from "./pages/Copilot";
import { Exceptions } from "./pages/Exceptions";
import { Forecast } from "./pages/Forecast";
import { Ledger } from "./pages/Ledger";
import { LenderReportPage } from "./pages/LenderReport";
import { Login } from "./pages/Login";
import { Overview } from "./pages/Overview";
import { Payouts } from "./pages/Payouts";
import { Products } from "./pages/Products";
import { Share } from "./pages/Share";
import { Taxes } from "./pages/Taxes";

export default function App() {
  const { me, loading, unreachable, retry } = useAuth();
  // The lender report is public: no sign-in, no app shell.
  if (window.location.pathname.startsWith("/r/")) {
    return (
      <>
        <ServerBanner />
        <Routes>
          <Route path="/r/:token" element={<LenderReportPage />} />
        </Routes>
      </>
    );
  }
  if (loading || unreachable) return <StartupScreen failed={unreachable} onRetry={retry} />;
  if (!me) {
    return (
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route path="*" element={<Navigate to="/login" replace />} />
      </Routes>
    );
  }
  return (
    <Routes>
      <Route element={<AppShell />}>
        <Route index element={<Overview />} />
        <Route path="ledger" element={<Ledger />} />
        <Route path="channels" element={<Channels />} />
        <Route path="payouts" element={<Payouts />} />
        <Route path="exceptions" element={<Exceptions />} />
        <Route path="taxes" element={<Taxes />} />
        <Route path="copilot" element={<Copilot />} />
        <Route path="forecast" element={<Forecast />} />
        <Route path="share" element={<Share />} />
        <Route path="products" element={<Products />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
