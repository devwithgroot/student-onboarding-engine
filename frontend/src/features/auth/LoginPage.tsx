import { useState, type FormEvent } from "react";
import { Navigate } from "react-router-dom";
import { useAuth } from "../../app/auth";
import { Button, ErrorBox, Field, inputClass } from "../../components/ui";

// The well-known local passwords only exist in local/CI seeds; hosted demos use secret ones.
const LOCAL_DEMO = ["localhost", "127.0.0.1"].includes(window.location.hostname);

export function LoginPage() {
  const { user, login } = useAuth();
  const [email, setEmail] = useState("admin@alcovia.test");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  if (user) return <Navigate to="/" replace />;

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(email, password);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center p-4">
      <form onSubmit={submit} className="w-full max-w-sm space-y-4 rounded-lg border border-slate-200 bg-white p-6 shadow-sm">
        <div>
          <h1 className="text-xl font-bold text-indigo-700">Alcovia admin</h1>
          <p className="text-sm text-slate-500">Sign in to run onboarding.</p>
        </div>
        <Field label="Email" htmlFor="email">
          <input id="email" className={inputClass} type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} required />
        </Field>
        <Field label="Password" htmlFor="password" hint={LOCAL_DEMO ? "Demo: admin123 (admin) or cro123 (CRO)" : undefined}>
          <input id="password" className={inputClass} type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
        </Field>
        {error ? <ErrorBox error={error} /> : null}
        <Button variant="primary" className="w-full" type="submit" loading={busy}>
          Sign in
        </Button>
      </form>
    </div>
  );
}
