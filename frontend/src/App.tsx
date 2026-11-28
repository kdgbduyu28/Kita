import { Navigate, Route, Routes } from "react-router-dom";
import { useAuth } from "./auth/AuthProvider";
import { AppShell } from "./layout/AppShell";
import { Channels } from "./pages/Channels";
import { Ledger } from "./pages/Ledger";
import { Login } from "./pages/Login";
import { Overview } from "./pages/Overview";

export default function App() {
  const { me, loading } = useAuth();
  if (loading) return <div className="p-8 muted">Loading…</div>;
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
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
