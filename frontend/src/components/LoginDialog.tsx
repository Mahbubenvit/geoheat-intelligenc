import { Loader2, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { useAuth } from "../auth/AuthContext";

export default function LoginDialog({ onClose }: { onClose: () => void }) {
  const { login } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ref = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const d = ref.current;
    if (d && !d.open) d.showModal?.();
  }, []);

  return (
    <dialog
      ref={ref}
      onClose={onClose}
      aria-labelledby="login-title"
      className="m-auto w-full max-w-sm rounded-xl p-0 shadow-xl backdrop:bg-slate-900/50"
    >
      <form
        className="space-y-3 p-5"
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          setError(null);
          try {
            await login(email, password);
            onClose();
          } catch (err) {
            setError((err as Error).message);
          } finally {
            setBusy(false);
          }
        }}
      >
        <div className="flex items-center justify-between">
          <h2 id="login-title" className="text-base font-semibold text-slate-900">Log in to GeoHeat</h2>
          <button type="button" onClick={onClose} aria-label="Close" className="rounded p-1 text-slate-400 hover:bg-slate-100">
            <X className="h-4 w-4" />
          </button>
        </div>
        <label className="block text-sm">
          <span className="text-slate-600">E-mail</span>
          <input type="email" required autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)}
            className="mt-1 h-9 w-full rounded-md border border-slate-300 px-2 outline-none focus:border-orange-400 focus:ring-2 focus:ring-orange-500/30" />
        </label>
        <label className="block text-sm">
          <span className="text-slate-600">Password</span>
          <input type="password" required autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)}
            className="mt-1 h-9 w-full rounded-md border border-slate-300 px-2 outline-none focus:border-orange-400 focus:ring-2 focus:ring-orange-500/30" />
        </label>
        {error && <p role="alert" className="text-sm text-red-600">{error}</p>}
        <button type="submit" disabled={busy}
          className="inline-flex h-9 w-full items-center justify-center gap-2 rounded-md bg-orange-500 text-sm font-medium text-white hover:bg-orange-600 disabled:opacity-60">
          {busy && <Loader2 className="h-4 w-4 animate-spin" />} Log in
        </button>
        <p className="text-xs text-slate-500">
          Accounts are created with <code className="rounded bg-slate-100 px-1">python -m scripts.create_user</code> or the
          register endpoint. Browsing the map needs no account.
        </p>
      </form>
    </dialog>
  );
}
