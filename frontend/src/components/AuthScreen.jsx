import React, { useState } from "react";
import { ShieldCheck, UtensilsCrossed, AlertCircle, Loader2 } from "lucide-react";
import { api, ApiError } from "../api";
import { DATASET_ALLERGENS, DATASET_CITIES, DIET_OPTIONS } from "../constants";

export function AuthScreen({ onAuthenticated, initialNotice }) {
  const [tab, setTab] = useState("signin");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(initialNotice || null);

  // Sign In state
  const [loginEmail, setLoginEmail] = useState("");
  const [loginPassword, setLoginPassword] = useState("");

  // Sign Up state
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [city, setCity] = useState("Bengaluru");
  const [address, setAddress] = useState("");
  const [diet, setDiet] = useState("veg");
  const [allergens, setAllergens] = useState([]);
  const [budget, setBudget] = useState("");

  const toggleAllergen = (item) => {
    setAllergens((prev) =>
      prev.includes(item) ? prev.filter((a) => a !== item) : [...prev, item]
    );
  };

  const handleLogin = async (e) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const res = await api.login(loginEmail.trim(), loginPassword);
      onAuthenticated(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to sign in.");
    } finally {
      setLoading(false);
    }
  };

  const handleDemoLogin = async (demoEmail) => {
    setError(null);
    setLoading(true);
    try {
      const res = await api.login(demoEmail, "TwiggyDemo123!");
      onAuthenticated(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Demo login failed.");
    } finally {
      setLoading(false);
    }
  };

  const handleSignup = async (e) => {
    e.preventDefault();
    setError(null);
    const trimmedBudget = String(budget).trim();
    const parsedBudget = trimmedBudget === "" ? 500 : Number(trimmedBudget);
    if (!Number.isFinite(parsedBudget) || parsedBudget <= 0) {
      setError("Please enter a valid positive default budget (₹).");
      return;
    }
    setLoading(true);
    try {
      const res = await api.signup({
        name: name.trim() || "Twiggy User",
        email: email.trim(),
        password,
        city,
        address: address.trim() || `City Center, ${city}`,
        diet,
        allergens,
        budget: parsedBudget,
      });
      onAuthenticated(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Sign up failed.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-[#FAFAFA] flex flex-col items-center justify-center px-4 py-8">
      <div className="w-full max-w-md">
        {/* Brand Header */}
        <div className="text-center mb-6">
          <div className="inline-flex items-center justify-center w-12 h-12 rounded-2xl bg-gradient-to-br from-twiggy-500 to-twiggy-600 text-white shadow-md shadow-orange-500/20 mb-3">
            <UtensilsCrossed className="w-6 h-6" />
          </div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">Twiggy Genie</h1>
          <p className="text-sm text-slate-500 mt-1">
            Guarded AI food ordering with live MCP safety checks
          </p>
        </div>

        {/* 1-Click Demo Cards */}
        <div className="bg-white rounded-2xl border border-slate-200/80 shadow-sm p-4 mb-4">
          <div className="text-xs font-semibold uppercase tracking-wider text-slate-500 mb-2.5">
            1-Click Demo Accounts
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
            <button
              type="button"
              disabled={loading}
              onClick={() => handleDemoLogin("demo.veg@twiggy.app")}
              className="flex flex-col items-start text-left rounded-xl border border-orange-200 bg-orange-50/70 hover:bg-orange-100/80 px-3.5 py-2.5 transition disabled:opacity-60"
            >
              <span className="text-xs font-semibold text-twiggy-700">
                Try Veg Demo (No Peanuts)
              </span>
              <span className="text-[11px] text-slate-600 mt-0.5">
                Veg · No peanuts · ₹500 · Past orders
              </span>
            </button>
            <button
              type="button"
              disabled={loading}
              onClick={() => handleDemoLogin("demo.jain@twiggy.app")}
              className="flex flex-col items-start text-left rounded-xl border border-emerald-200 bg-emerald-50/70 hover:bg-emerald-100/80 px-3.5 py-2.5 transition disabled:opacity-60"
            >
              <span className="text-xs font-semibold text-emerald-800">Try Jain Demo</span>
              <span className="text-[11px] text-slate-600 mt-0.5">
                Jain strict · Bengaluru · ₹800
              </span>
            </button>
          </div>
        </div>

        {/* Auth Card */}
        <div className="bg-white rounded-2xl border border-slate-200/80 shadow-sm p-6">
          <div className="grid grid-cols-2 gap-1 p-1 rounded-xl bg-slate-100 mb-5">
            <button
              type="button"
              onClick={() => {
                setTab("signin");
                setError(null);
              }}
              className={`py-2 text-sm font-medium rounded-lg transition ${
                tab === "signin"
                  ? "bg-white text-slate-900 shadow-sm"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              Sign In
            </button>
            <button
              type="button"
              onClick={() => {
                setTab("signup");
                setError(null);
              }}
              className={`py-2 text-sm font-medium rounded-lg transition ${
                tab === "signup"
                  ? "bg-white text-slate-900 shadow-sm"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              Create Account
            </button>
          </div>

          {error && (
            <div className="mb-4 flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs text-red-700">
              <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
              <span>{error}</span>
            </div>
          )}

          {tab === "signin" ? (
            <form onSubmit={handleLogin} className="space-y-4">
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">Email</label>
                <input
                  type="email"
                  required
                  value={loginEmail}
                  onChange={(e) => setLoginEmail(e.target.value)}
                  placeholder="you@example.com"
                  className="w-full rounded-xl border border-slate-200 px-3.5 py-2.5 text-sm focus:border-twiggy-500 focus:outline-none focus:ring-2 focus:ring-twiggy-500/20"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">Password</label>
                <input
                  type="password"
                  required
                  value={loginPassword}
                  onChange={(e) => setLoginPassword(e.target.value)}
                  placeholder="••••••••"
                  className="w-full rounded-xl border border-slate-200 px-3.5 py-2.5 text-sm focus:border-twiggy-500 focus:outline-none focus:ring-2 focus:ring-twiggy-500/20"
                />
              </div>
              <button
                type="submit"
                disabled={loading}
                className="w-full inline-flex items-center justify-center gap-2 rounded-xl bg-twiggy-500 hover:bg-twiggy-600 text-white font-semibold py-2.5 text-sm transition disabled:opacity-60 shadow-sm"
              >
                {loading && <Loader2 className="w-4 h-4 animate-spin" />}
                Sign In to Twiggy Genie
              </button>
            </form>
          ) : (
            <form onSubmit={handleSignup} className="space-y-3.5">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium text-slate-700 mb-1">Name</label>
                  <input
                    type="text"
                    required
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    placeholder="Aarav Sharma"
                    className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm focus:border-twiggy-500 focus:outline-none"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-700 mb-1">City</label>
                  <select
                    value={city}
                    onChange={(e) => setCity(e.target.value)}
                    className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm bg-white focus:border-twiggy-500 focus:outline-none"
                  >
                    {DATASET_CITIES.map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">Email</label>
                <input
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="you@example.com"
                  className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm focus:border-twiggy-500 focus:outline-none"
                />
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium text-slate-700 mb-1">Password</label>
                  <input
                    type="password"
                    required
                    minLength={6}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="Min 6 chars"
                    className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm focus:border-twiggy-500 focus:outline-none"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-700 mb-1">
                    Default Budget (₹)
                  </label>
                  <input
                    type="number"
                    min={1}
                    step={50}
                    value={budget}
                    onChange={(e) => setBudget(e.target.value)}
                    placeholder="500"
                    className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm focus:border-twiggy-500 focus:outline-none"
                  />
                </div>
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">
                  Delivery Address
                </label>
                <input
                  type="text"
                  value={address}
                  onChange={(e) => setAddress(e.target.value)}
                  placeholder={`Area / Street, ${city}`}
                  className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm focus:border-twiggy-500 focus:outline-none"
                />
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1.5">
                  Dietary Preference
                </label>
                <div className="grid grid-cols-2 gap-2">
                  {DIET_OPTIONS.map((opt) => (
                    <button
                      key={opt.value}
                      type="button"
                      onClick={() => setDiet(opt.value)}
                      className={`text-left rounded-xl border px-3 py-2 transition ${
                        diet === opt.value
                          ? "border-twiggy-500 bg-twiggy-50 text-twiggy-700"
                          : "border-slate-200 hover:border-slate-300 text-slate-700"
                      }`}
                    >
                      <div className="text-xs font-semibold">{opt.label}</div>
                      <div className="text-[11px] text-slate-500">{opt.hint}</div>
                    </button>
                  ))}
                </div>
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1.5">
                  Allergens to Block (Enforced in Code)
                </label>
                <div className="flex flex-wrap gap-1.5">
                  {DATASET_ALLERGENS.map((item) => {
                    const active = allergens.includes(item);
                    return (
                      <button
                        key={item}
                        type="button"
                        onClick={() => toggleAllergen(item)}
                        className={`rounded-full px-2.5 py-1 text-xs font-medium border transition ${
                          active
                            ? "border-red-300 bg-red-50 text-red-700"
                            : "border-slate-200 bg-slate-50 text-slate-600 hover:bg-slate-100"
                        }`}
                      >
                        {active ? `✕ ${item}` : item}
                      </button>
                    );
                  })}
                </div>
              </div>

              <button
                type="submit"
                disabled={loading}
                className="w-full inline-flex items-center justify-center gap-2 rounded-xl bg-twiggy-500 hover:bg-twiggy-600 text-white font-semibold py-2.5 text-sm transition disabled:opacity-60 shadow-sm"
              >
                {loading && <Loader2 className="w-4 h-4 animate-spin" />}
                Create Guarded Account
              </button>
            </form>
          )}
        </div>

        <div className="mt-4 flex items-center justify-center gap-1.5 text-xs text-slate-400">
          <ShieldCheck className="w-3.5 h-3.5 text-emerald-500" />
          Diet, allergens, closed kitchens &amp; ₹2,000+ confirmations enforced server-side
        </div>
      </div>
    </div>
  );
}
