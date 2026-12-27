import React from "react";
import {
  LogOut,
  MapPin,
  MessageSquarePlus,
  ShieldAlert,
  ShoppingBag,
  Store,
  UtensilsCrossed,
  Wallet,
} from "lucide-react";

export function Navbar({
  user,
  cartCount,
  onOpenProfile,
  onOpenRestaurants,
  onNewChat,
  onLogout,
  onOpenMobileCart,
}) {
  const dietBadgeColor =
    user.diet === "jain"
      ? "bg-emerald-50 text-emerald-700 border-emerald-200"
      : user.diet === "veg"
      ? "bg-green-50 text-green-700 border-green-200"
      : user.diet === "eggetarian"
      ? "bg-amber-50 text-amber-700 border-amber-200"
      : "bg-rose-50 text-rose-700 border-rose-200";

  return (
    <header className="sticky top-0 z-30 bg-white/95 backdrop-blur border-b border-slate-200/80">
      <div className="max-w-7xl mx-auto px-3 sm:px-6 h-16 flex items-center justify-between gap-3">
        {/* Brand + Safety Pills */}
        <div className="flex items-center gap-3 min-w-0">
          <div className="flex items-center gap-2 shrink-0">
            <div className="w-9 h-9 rounded-xl bg-gradient-to-br from-twiggy-500 to-twiggy-600 text-white flex items-center justify-center shadow-sm shadow-orange-500/20">
              <UtensilsCrossed className="w-4 h-4" />
            </div>
            <div className="hidden sm:block">
              <div className="text-sm font-bold tracking-tight text-slate-900 leading-none">
                Twiggy Genie
              </div>
              <div className="text-[11px] text-slate-500 mt-0.5">AI Food Concierge</div>
            </div>
          </div>

          <button
            type="button"
            onClick={onOpenProfile}
            title="Click to edit dietary profile, allergens, city & budget"
            className="flex items-center gap-1.5 overflow-x-auto no-scrollbar rounded-full border border-slate-200 bg-slate-50/80 hover:bg-slate-100 px-2 py-1 transition"
          >
            <span
              className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-semibold uppercase ${dietBadgeColor}`}
            >
              {user.diet}
            </span>
            {user.allergens.length > 0 && (
              <span className="inline-flex items-center gap-1 rounded-full border border-red-200 bg-red-50 text-red-700 px-2 py-0.5 text-[11px] font-medium whitespace-nowrap">
                <ShieldAlert className="w-3 h-3" />
                No {user.allergens.join(", ")}
              </span>
            )}
            <span className="hidden md:inline-flex items-center gap-1 text-[11px] font-medium text-slate-700 px-1.5 whitespace-nowrap">
              <Wallet className="w-3 h-3 text-slate-400" />₹{Math.round(user.budget)}
            </span>
            <span className="hidden sm:inline-flex items-center gap-1 text-[11px] font-medium text-slate-700 px-1.5 whitespace-nowrap">
              <MapPin className="w-3 h-3 text-twiggy-500" />
              {user.city}
            </span>
          </button>
        </div>

        {/* Actions */}
        <div className="flex items-center gap-1.5 sm:gap-2 shrink-0">
          <button
            type="button"
            onClick={onOpenRestaurants}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white hover:bg-slate-50 px-2.5 sm:px-3 py-1.5 text-xs font-medium text-slate-700 transition"
          >
            <Store className="w-3.5 h-3.5 text-twiggy-500" />
            <span className="hidden sm:inline">Browse Restaurants</span>
            <span className="sm:hidden">Menu</span>
          </button>

          <button
            type="button"
            onClick={onNewChat}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white hover:bg-slate-50 px-2.5 sm:px-3 py-1.5 text-xs font-medium text-slate-700 transition"
            title="Start a fresh chat session"
          >
            <MessageSquarePlus className="w-3.5 h-3.5 text-slate-500" />
            <span className="hidden sm:inline">New Chat</span>
          </button>

          <button
            type="button"
            onClick={onOpenMobileCart}
            className="lg:hidden relative inline-flex items-center gap-1 rounded-xl bg-twiggy-500 hover:bg-twiggy-600 text-white px-2.5 py-1.5 text-xs font-semibold transition"
          >
            <ShoppingBag className="w-3.5 h-3.5" />
            <span>{cartCount}</span>
          </button>

          <button
            type="button"
            onClick={onLogout}
            title="Logout"
            className="inline-flex items-center gap-1 rounded-xl border border-slate-200 bg-white hover:bg-red-50 hover:border-red-200 hover:text-red-600 px-2.5 py-1.5 text-xs font-medium text-slate-600 transition"
          >
            <LogOut className="w-3.5 h-3.5" />
            <span className="hidden md:inline">Logout</span>
          </button>
        </div>
      </div>
    </header>
  );
}
