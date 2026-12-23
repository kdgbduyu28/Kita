import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { ApiError } from "../api/client";
import { useAuth } from "../auth/AuthProvider";

function turnstileToken(): string | undefined {
  const input = document.querySelector<HTMLInputElement>('input[name="cf-turnstile-response"]');
  return input?.value || undefined;
}

export function Login() {
  const { signInDemo, signIn, signUp } = useAuth();
  const [mode, setMode] = useState<"signin" | "signup">("signin");
  const [shopName, setShopName] = useState("");
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await action();
      navigate("/");
    } catch (e) {
      setError(e instanceof ApiError ? e.detail : "Something went wrong. Try again.");
    } finally {
      setBusy(false);
    }
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    void run(() => (mode === "signin" ? signIn(email, password, turnstileToken()) : signUp(shopName, email, password, turnstileToken())));
  }

  return (
    <main className="flex min-h-screen items-center justify-center px-4">
      <div className="w-full max-w-sm space-y-6">
        <div>
          <h1 className="text-3xl font-semibold tracking-tight text-kita-700">Kita</h1>
          <p className="mt-2 text-stone-600">See where your online selling money went, across every channel.</p>
        </div>
        <div className="card space-y-3">
          <button className="btn-primary w-full" disabled={busy} onClick={() => void run(signInDemo)}>
            Try the demo
          </button>
          <p className="text-xs muted">
            Signs you in as Lakbay Bags, a made-up shop selling on Shopee, Lazada, TikTok Shop and its own website.
          </p>
        </div>
        <form className="card space-y-3" onSubmit={onSubmit}>
          {mode === "signup" && (
            <label className="block text-sm">
              Shop name
              <input className="field mt-1 w-full" value={shopName} onChange={(e) => setShopName(e.target.value)} required minLength={2} />
            </label>
          )}
          <label className="block text-sm">
            Email
            <input className="field mt-1 w-full" type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
          </label>
          <label className="block text-sm">
            Password
            <input className="field mt-1 w-full" type="password" autoComplete={mode === "signin" ? "current-password" : "new-password"} value={password} onChange={(e) => setPassword(e.target.value)} required minLength={mode === "signup" ? 10 : 1} />
          </label>
          {/* Sign-in needs the check after 3 failed attempts; sign-up always does. One widget serves both modes. */}
          {import.meta.env.VITE_TURNSTILE_SITE_KEY && (
            <div className="cf-turnstile" data-sitekey={import.meta.env.VITE_TURNSTILE_SITE_KEY} />
          )}
          <button className="btn-ghost w-full" type="submit" disabled={busy}>
            {mode === "signin" ? "Sign in" : "Create account"}
          </button>
          <button type="button" className="w-full text-xs text-kita-700 hover:underline" onClick={() => setMode(mode === "signin" ? "signup" : "signin")}>
            {mode === "signin" ? "New here? Create an account" : "Have an account? Sign in"}
          </button>
        </form>
        {error && (
          <p role="alert" className="text-sm text-red-700">
            {error}
          </p>
        )}
      </div>
    </main>
  );
}
