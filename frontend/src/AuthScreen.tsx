import { FormEvent, useState } from "react";
import { authClient } from "./auth";

export function AuthScreen() {
  const [mode, setMode] = useState<"signin" | "signup">("signin");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!authClient) return;
    setBusy(true);
    setError("");
    try {
      if (mode === "signup") {
        const result = await authClient.signUp.email({
          email: email.trim(),
          password,
          name: name.trim() || email.split("@")[0] || "Student",
        });
        if (result.error) {
          throw new Error(result.error.message || "Could not create that account");
        }
      } else {
        const result = await authClient.signIn.email({
          email: email.trim(),
          password,
        });
        if (result.error) {
          throw new Error(result.error.message || "Could not sign in");
        }
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Authentication failed");
    } finally {
      setBusy(false);
    }
  };

  const google = async () => {
    if (!authClient) return;
    setBusy(true);
    setError("");
    try {
      await authClient.signIn.social({
        provider: "google",
        callbackURL: window.location.origin,
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Google sign-in failed");
      setBusy(false);
    }
  };

  return (
    <div className="auth-shell">
      <div className="auth-card stack">
        <div>
          <p className="caption">Japanese practice</p>
          <h1>Sensei</h1>
          <p className="section-copy">
            {mode === "signup"
              ? "Create an account to keep your vocabulary, grammar, and practice queue private."
              : "Sign in to keep your vocabulary, grammar, and practice queue private to your account."}
          </p>
        </div>

        {error && <div className="banner">{error}</div>}

        <form className="stack" onSubmit={submit}>
          {mode === "signup" && (
            <label className="field">
              Name
              <input
                type="text"
                autoComplete="name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Your name"
              />
            </label>
          )}
          <label className="field">
            Email
            <input
              type="email"
              autoComplete="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="you@example.com"
            />
          </label>
          <label className="field">
            Password
            <input
              type="password"
              autoComplete={mode === "signup" ? "new-password" : "current-password"}
              required
              minLength={8}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="At least 8 characters"
            />
          </label>
          <button className="btn primary" disabled={busy} type="submit">
            {busy ? "Please wait…" : mode === "signup" ? "Create account" : "Sign in"}
          </button>
        </form>

        <button className="btn quiet" disabled={busy} type="button" onClick={google}>
          Continue with Google
        </button>

        <p className="muted auth-switch">
          {mode === "signup" ? "Already studying here?" : "New to Sensei?"}{" "}
          <button
            className="linkish"
            type="button"
            onClick={() => {
              setMode(mode === "signup" ? "signin" : "signup");
              setError("");
            }}
          >
            {mode === "signup" ? "Sign in" : "Create an account"}
          </button>
        </p>
      </div>
    </div>
  );
}
