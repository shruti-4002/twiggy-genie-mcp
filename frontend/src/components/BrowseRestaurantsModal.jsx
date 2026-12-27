import React, { useEffect, useState } from "react";
import { ArrowLeft, Clock, Flame, Loader2, MessageSquarePlus, Search, Star, X } from "lucide-react";
import { api } from "../api";
import { CUISINES, DATASET_CITIES } from "../constants";

export function BrowseRestaurantsModal({ defaultCity, onClose, onAskGenie }) {
  const [city, setCity] = useState(defaultCity);
  const [cuisine, setCuisine] = useState("");
  const [query, setQuery] = useState("");
  const [openOnly, setOpenOnly] = useState(false);
  const [restaurants, setRestaurants] = useState([]);
  const [loading, setLoading] = useState(false);
  const [selectedMenu, setSelectedMenu] = useState(null);
  const [loadingMenu, setLoadingMenu] = useState(false);

  useEffect(() => {
    let active = true;
    const load = async () => {
      setLoading(true);
      try {
        const list = await api.getRestaurants({
          city: city || undefined,
          cuisine: cuisine || undefined,
          open_only: openOnly,
          q: query.trim() || undefined,
        });
        if (active) setRestaurants(list);
      } catch {
        if (active) setRestaurants([]);
      } finally {
        if (active) setLoading(false);
      }
    };
    const timer = window.setTimeout(load, 200);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [city, cuisine, openOnly, query]);

  const openRestaurantMenu = async (restId) => {
    setLoadingMenu(true);
    try {
      const menu = await api.getRestaurantMenu(restId);
      setSelectedMenu(menu);
    } finally {
      setLoadingMenu(false);
    }
  };

  const handleAskDish = (rest, dish) => {
    onAskGenie(`Order 1 ${dish.name} (dish ID ${dish.id}) from ${rest.name} (${rest.id})`);
    onClose();
  };

  return (
    <div className="fixed inset-0 z-50 bg-slate-900/40 backdrop-blur-xs flex items-center justify-center p-3 sm:p-5">
      <div className="bg-white rounded-2xl border border-slate-200 shadow-2xl w-full max-w-4xl h-[85vh] flex flex-col overflow-hidden">
        {/* Header */}
        <div className="px-5 py-4 border-b border-slate-200 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            {selectedMenu && (
              <button
                type="button"
                onClick={() => setSelectedMenu(null)}
                className="rounded-lg p-1.5 hover:bg-slate-100 text-slate-600"
              >
                <ArrowLeft className="w-4 h-4" />
              </button>
            )}
            <div>
              <h2 className="text-base font-bold text-slate-900">
                {selectedMenu ? selectedMenu.restaurant.name : "Browse Restaurants & Menus"}
              </h2>
              <p className="text-xs text-slate-500">
                {selectedMenu
                  ? `${selectedMenu.restaurant.cuisine} · ${selectedMenu.restaurant.city} · ${selectedMenu.dishes.length} dishes`
                  : "Explore all seeded restaurants across 6 cities"}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Body */}
        {!selectedMenu ? (
          <>
            <div className="px-5 py-3 border-b border-slate-100 bg-slate-50/70 flex flex-wrap items-center gap-2.5">
              <div className="relative flex-1 min-w-[180px]">
                <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="Search restaurant or dish..."
                  className="w-full rounded-xl border border-slate-200 bg-white pl-9 pr-3 py-1.5 text-xs focus:border-twiggy-500 focus:outline-none"
                />
              </div>

              <select
                value={city}
                onChange={(e) => setCity(e.target.value)}
                className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
              >
                <option value="">All Cities</option>
                {DATASET_CITIES.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>

              <select
                value={cuisine}
                onChange={(e) => setCuisine(e.target.value)}
                className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
              >
                <option value="">All Cuisines</option>
                {CUISINES.filter(Boolean).map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>

              <label className="inline-flex items-center gap-1.5 text-xs text-slate-600 cursor-pointer">
                <input
                  type="checkbox"
                  checked={openOnly}
                  onChange={(e) => setOpenOnly(e.target.checked)}
                  className="rounded border-slate-300 text-twiggy-500 focus:ring-twiggy-500"
                />
                Open only
              </label>
            </div>

            <div className="flex-1 overflow-y-auto p-5">
              {loading || loadingMenu ? (
                <div className="h-full flex items-center justify-center text-slate-400 text-sm gap-2">
                  <Loader2 className="w-5 h-5 animate-spin text-twiggy-500" />
                  Loading restaurants...
                </div>
              ) : restaurants.length === 0 ? (
                <div className="text-center text-sm text-slate-500 py-12">
                  No restaurants matched your filters.
                </div>
              ) : (
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  {restaurants.map((r) => (
                    <button
                      key={r.id}
                      type="button"
                      onClick={() => openRestaurantMenu(r.id)}
                      className="text-left rounded-2xl border border-slate-200 hover:border-twiggy-300 hover:shadow-md bg-white p-4 transition flex flex-col justify-between gap-2"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div>
                          <div className="font-semibold text-sm text-slate-900">{r.name}</div>
                          <div className="text-xs text-slate-500">
                            {r.cuisine} · {r.city}
                          </div>
                        </div>
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase ${
                            r.is_open
                              ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                              : "bg-red-50 text-red-700 border border-red-200"
                          }`}
                        >
                          {r.is_open ? "Open" : "Closed"}
                        </span>
                      </div>

                      <div className="flex items-center gap-3 text-xs text-slate-600 pt-1">
                        <span className="inline-flex items-center gap-1 font-medium text-amber-600">
                          <Star className="w-3.5 h-3.5 fill-amber-400 text-amber-400" />
                          {r.rating.toFixed(1)}
                        </span>
                        <span className="inline-flex items-center gap-1">
                          <Clock className="w-3.5 h-3.5 text-slate-400" />
                          {r.eta_minutes ?? r.prep_time} min
                        </span>
                        {r.avg_price != null && (
                          <span className="text-slate-500">~₹{Math.round(r.avg_price)} avg</span>
                        )}
                      </div>
                    </button>
                  ))}
                </div>
              )}
            </div>
          </>
        ) : (
          <div className="flex-1 overflow-y-auto p-5 space-y-3">
            {!selectedMenu.restaurant.is_open && (
              <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-2.5 text-xs text-red-700">
                This restaurant is currently closed ({selectedMenu.restaurant.open_hours}). Genie
                will block orders from closed kitchens.
              </div>
            )}

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              {selectedMenu.dishes.map((dish) => {
                const vegDot =
                  dish.veg_type === "veg"
                    ? "border-emerald-600 text-emerald-600"
                    : dish.veg_type === "egg"
                    ? "border-amber-600 text-amber-600"
                    : "border-rose-600 text-rose-600";
                return (
                  <div
                    key={dish.id}
                    className="rounded-2xl border border-slate-200 bg-white p-3.5 flex flex-col justify-between gap-2.5"
                  >
                    <div>
                      <div className="flex items-start justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <span
                            className={`w-3.5 h-3.5 border rounded-xs flex items-center justify-center text-[8px] font-bold shrink-0 ${vegDot}`}
                          >
                            ●
                          </span>
                          <span className="font-semibold text-sm text-slate-900">{dish.name}</span>
                        </div>
                        <span className="font-semibold text-sm text-slate-900">₹{dish.price}</span>
                      </div>

                      <div className="flex flex-wrap items-center gap-1.5 mt-2">
                        {dish.jain_friendly && (
                          <span className="rounded-full bg-emerald-50 border border-emerald-200 text-emerald-700 px-2 py-0.5 text-[10px] font-semibold">
                            Jain
                          </span>
                        )}
                        <span className="inline-flex items-center gap-0.5 rounded-full bg-slate-100 text-slate-600 px-2 py-0.5 text-[10px]">
                          <Flame className="w-2.5 h-2.5 text-orange-500" />
                          Spice {dish.spice_level}/5
                        </span>
                        {dish.allergens.map((a) => (
                          <span
                            key={a}
                            className="rounded-full bg-amber-50 border border-amber-200 text-amber-800 px-2 py-0.5 text-[10px]"
                          >
                            {a}
                          </span>
                        ))}
                      </div>
                    </div>

                    <button
                      type="button"
                      onClick={() => handleAskDish(selectedMenu.restaurant, dish)}
                      className="w-full inline-flex items-center justify-center gap-1.5 rounded-xl bg-twiggy-50 hover:bg-twiggy-100 text-twiggy-700 font-semibold py-1.5 text-xs transition"
                    >
                      <MessageSquarePlus className="w-3.5 h-3.5" />
                      Ask Genie to order
                    </button>
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
