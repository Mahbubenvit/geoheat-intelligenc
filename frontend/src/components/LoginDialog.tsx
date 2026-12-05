import { Loader2, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { ApiError } from "../api/client";
import { useAuth } from "../auth/AuthContext";

/** The API reports invalid fields as a list; show what is actually wrong. */
function errorText(err: unknown): string {
  if (err instanceof ApiError && err.code === "validation_error" && Array.isArray(err.details)) {
    return (err.details as { loc: string[]; msg: string }[])
      .map((d) => `${d.loc[d.loc.length - 1]}: ${d.msg.replace(/^Value error, /, "")}`)
      .join(". ");
  }
  return (err as Error).message;
}

const INPUT = "mt-1 h-9 w-full rounded-md border border-slate-300 px-2 outline-none focus:border-orange-400 focus:ring-2 focus:ring-orange-500/30";

export default function LoginDialog({ onClose }: { onClose: () => void }) {
  const { login, register } = useAuth();
  const [signUp, setSignUp] = useState(false);
  const [name, setName] = useState("");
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
            if (signUp) await register(name, email, password);
            else await login(email, password);
            onClose();
          } catch (err) {
            setError(errorText(err));
          } finally {
            setBusy(false);
          }
        }}
      >
        <div className="flex items-center justify-between">
          <h2 id="login-title" className="text-base font-semibold text-slate-900">
            {signUp ? "Create a GeoHeat account" : "Log in to GeoHeat"}
          </h2>
          <button type="button" onClick={onClose} aria-label="Close" className="rounded p-1 text-slate-400 hover:bg-slate-100">
            <X className="h-4 w-4" />
          </button>
        </div>
        {signUp && (
          <label className="block text-sm">
            <span className="text-slate-600">Name</span>
            <input required maxLength={120} autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} className={INPUT} />
          </label>
        )}
        <label className="block text-sm">
          <span className="text-slate-600">E-mail</span>
          <input type="email" required autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} className={INPUT} />
        </label>
        <label className="block text-sm">
          <span className="text-slate-600">Password</span>
          <input type="password" required minLength={signUp ? 10 : undefined} maxLength={128}
            autoComplete={signUp ? "new-password" : "current-password"} aria-describedby={signUp ? "password-rules" : undefined}
            value={password} onChange={(e) => setPassword(e.target.value)} className={INPUT} />
        </label>
        {signUp && <p id="password-rules" className="text-xs text-slate-500">At least 10 characters, mixing letters with digits or symbols.</p>}
        {error && <p role="alert" className="text-sm text-red-600">{error}</p>}
        <button type="submit" disabled={busy}
          className="inline-flex h-9 w-full items-center justify-center gap-2 rounded-md bg-orange-500 text-sm font-medium text-white hover:bg-orange-600 disabled:opacity-60">
          {busy && <Loader2 className="h-4 w-4 animate-spin" />} {signUp ? "Sign up" : "Log in"}
        </button>
        <p className="text-center text-sm text-slate-600">
          {signUp ? "Already have an account?" : "No account yet?"}{" "}
          <button type="button" onClick={() => { setSignUp(!signUp); setError(null); }} className="font-medium text-orange-700 underline">
            {signUp ? "Back to log in" : "Create one"}
          </button>
        </p>
        <p className="text-xs text-slate-500">Browsing the map needs no account. New accounts can view results and download reports.</p>
      </form>
    </dialog>
  );
}
