import { useState, type FormEvent } from "react";
import { BrainCircuit, Eye, EyeOff, LoaderCircle } from "lucide-react";
import { useAuth } from "../../contexts/AuthContext";
import { forgotPassword, resetPassword } from "../../services/authService";
import "./auth.css";

type Mode = "login" | "register" | "forgot" | "reset";
export default function AuthPage() {
  const { login, register } = useAuth();
  const [mode, setMode] = useState<Mode>(() => (new URLSearchParams(window.location.search).has("reset_token") || new URLSearchParams(window.location.search).has("token")) ? "reset" : "login");
  const [email, setEmail] = useState(""); const [name, setName] = useState(""); const [password, setPassword] = useState("");
  const resetToken = new URLSearchParams(window.location.search).get("reset_token") || new URLSearchParams(window.location.search).get("token") || "";
  const [showPassword, setShowPassword] = useState(false); const [busy, setBusy] = useState(false); const [error, setError] = useState(""); const [notice, setNotice] = useState("");
  async function submit(event: FormEvent) { event.preventDefault(); setBusy(true); setError(""); setNotice(""); try {
    if (mode === "login") await login({ email, password });
    else if (mode === "register") await register({ email, full_name: name.trim(), password });
    else if (mode === "reset") { await resetPassword(resetToken, password); setPassword(""); setMode("login"); setNotice("Password reset successfully. You can now sign in."); }
    else { await forgotPassword(email); setNotice("If an account exists for this email, password reset instructions will be sent."); }
  } catch (err) { setError(err instanceof Error ? err.message : "Authentication failed."); } finally { setBusy(false); } }
  return <main className="auth-shell"><section className="auth-brand-panel"><div className="auth-brand"><span className="auth-brand-icon"><BrainCircuit size={27}/></span><span><b>Agent PPA</b><small>Personal AI Workspace</small></span></div><div className="auth-pitch"><span className="auth-kicker">YOUR PERSONAL PRODUCTIVITY ASSISTANT</span><h1>Think clearly.<br/>Get things done.</h1><p>A focused workspace for conversations, notes, and reliable AI-assisted workflows.</p><div className="auth-points"><span>Secure personal workspace</span><span>Human-approved tool execution</span><span>Persistent conversations and notes</span></div></div><small className="auth-brand-footer">Agent PPA · Your work, organized.</small></section><section className="auth-form-panel"><form className="auth-card" onSubmit={submit}><div className="auth-mobile-brand"><BrainCircuit/> Agent PPA</div><span className="auth-kicker">{mode === "register" ? "GET STARTED" : mode === "forgot" ? "ACCOUNT RECOVERY" : mode === "reset" ? "NEW PASSWORD" : "WELCOME BACK"}</span><h2>{mode === "register" ? "Create your account" : mode === "forgot" ? "Reset your password" : mode === "reset" ? "Choose a new password" : "Sign in to your workspace"}</h2><p className="auth-subtitle">{mode === "register" ? "Create a secure account to get started." : mode === "forgot" ? "Enter your email and we'll send reset instructions if the account exists." : mode === "reset" ? "Choose a new password for your account." : "Continue where you left off."}</p>
  {mode === "register" && <label>Full name<input autoComplete="name" required maxLength={120} value={name} onChange={e=>setName(e.target.value)} placeholder="Your name"/></label>}
  {mode !== "reset" && <label>Email address<input type="email" autoComplete="email" required value={email} onChange={e=>setEmail(e.target.value)} placeholder="you@example.com"/></label>}
  {mode !== "forgot" && <label>{mode === "reset" ? "New password" : "Password"}<span className="password-wrap"><input type={showPassword?"text":"password"} autoComplete={mode === "login" ? "current-password" : "new-password"} required minLength={mode === "login"?1:12} maxLength={1024} value={password} onChange={e=>setPassword(e.target.value)} placeholder={mode === "register"?"At least 12 characters":"Enter your password"}/><button type="button" aria-label={showPassword?"Hide password":"Show password"} onClick={()=>setShowPassword(v=>!v)}>{showPassword?<EyeOff size={17}/>:<Eye size={17}/>}</button></span>{mode !== "login" && <small className="field-hint">Use at least 12 characters.</small>}</label>}
  {error && <div className="auth-alert" role="alert">{error}</div>}{notice && <div className="auth-notice" role="status">{notice}</div>}
  <button className="auth-submit" disabled={busy}>{busy?<LoaderCircle className="spin" size={18}/>:null}{mode === "login"?"Sign in":mode === "register"?"Create account":mode === "reset"?"Reset password":"Send reset instructions"}</button>
  <div className="auth-links">{mode === "login" && <button type="button" onClick={()=>{setMode("forgot");setError("");}}>Forgot password?</button>}{(mode === "forgot" || mode === "reset") && <button type="button" onClick={()=>{setMode("login");setNotice("");setError("");}}>Back to sign in</button>}{mode !== "forgot" && <p>{mode === "login"?"New to Agent PPA?":"Already have an account?"} <button type="button" onClick={()=>{setMode(mode === "login"?"register":"login");setError("");setNotice("");}}>{mode === "login"?"Create an account":"Sign in"}</button></p>}</div>
  </form></section></main>;
}
