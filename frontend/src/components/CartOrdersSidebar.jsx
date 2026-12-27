import React, { useState } from "react";
import {
  AlertTriangle,
  Clock,
  Minus,
  Plus,
  RefreshCw,
  RotateCcw,
  ShoppingBag,
  Trash2,
  X,
} from "lucide-react";
import { aggregateOrderItems, api, getOrderId, getOrderItems } from "../api";
import { LiveOrderCard } from "./LiveOrderCard";

export function CartOrdersSidebar({
  token,
  userBudget,
  cart,
  orders,
  usualOrder,
  streaming,
  onCartChanged,
  onOrderUpdated,
  onRefreshOrders,
  onSendChatPrompt,
  mobileOpen,
  onCloseMobile,
}) {
  const [tab, setTab] = useState("cart");
  const [busyId, setBusyId] = useState(null);
  const [trackedOrderId, setTrackedOrderId] = useState(null);

  const items = cart?.items || [];
  const total = cart?.total_amount || 0;
  const budgetRatio = userBudget > 0 ? Math.min(100, (total / userBudget) * 100) : 0;
  const overBudget = total > userBudget;

  const handleQty = async (itemId, nextQty) => {
    setBusyId(itemId);
    try {
      const updated =
        nextQty <= 0
          ? await api.removeCartItem(token, itemId)
          : await api.updateCartItem(token, itemId, nextQty);
      onCartChanged(updated);
    } finally {
      setBusyId(null);
    }
  };

  const handleClear = async () => {
    setBusyId("clear");
    try {
      const updated = await api.clearCart(token);
      onCartChanged(updated);
    } finally {
      setBusyId(null);
    }
  };

  const activeTrackedOrder = orders.find((o) => getOrderId(o) === trackedOrderId) || null;

  const content = (
    <div className="h-full flex flex-col bg-white rounded-2xl border border-slate-200/80 shadow-sm overflow-hidden">
      {/* Header Tabs */}
      <div className="p-3 border-b border-slate-200/80 flex items-center justify-between gap-2">
        <div className="grid grid-cols-2 gap-1 p-1 rounded-xl bg-slate-100 flex-1">
          <button
            type="button"
            onClick={() => setTab("cart")}
            className={`py-1.5 text-xs font-semibold rounded-lg transition flex items-center justify-center gap-1.5 ${
              tab === "cart" ? "bg-white text-slate-900 shadow-sm" : "text-slate-600"
            }`}
          >
            <ShoppingBag className="w-3.5 h-3.5 text-twiggy-500" />
            Cart ({items.reduce((acc, i) => acc + i.quantity, 0)})
          </button>
          <button
            type="button"
            onClick={() => {
              setTab("orders");
              onRefreshOrders();
            }}
            className={`py-1.5 text-xs font-semibold rounded-lg transition flex items-center justify-center gap-1.5 ${
              tab === "orders" ? "bg-white text-slate-900 shadow-sm" : "text-slate-600"
            }`}
          >
            Orders ({orders.length})
          </button>
        </div>
        {onCloseMobile && (
          <button
            type="button"
            onClick={onCloseMobile}
            className="lg:hidden rounded-lg p-1.5 text-slate-500 hover:bg-slate-100"
          >
            <X className="w-4 h-4" />
          </button>
        )}
      </div>

      {/* Body */}
      {tab === "cart" ? (
        <div className="flex-1 flex flex-col overflow-hidden">
          {items.length === 0 ? (
            <div className="flex-1 flex flex-col items-center justify-center text-center p-6 text-slate-400">
              <ShoppingBag className="w-10 h-10 mb-2 text-slate-300" />
              <div className="text-sm font-medium text-slate-600">Your cart is empty</div>
              <p className="text-xs text-slate-400 mt-1">
                Ask Genie for dishes in your city and safe options will appear here.
              </p>
            </div>
          ) : (
            <>
              <div className="px-4 py-3 bg-orange-50/60 border-b border-orange-100 flex items-center justify-between gap-2">
                <div className="min-w-0">
                  <div className="text-xs font-bold text-slate-900 truncate">
                    {cart?.restaurant_name || "Selected Restaurant"}
                  </div>
                  {cart?.eta_minutes && (
                    <div className="inline-flex items-center gap-1 text-[11px] text-slate-500">
                      <Clock className="w-3 h-3 text-twiggy-500" />
                      {cart.eta_minutes} mins est.
                    </div>
                  )}
                </div>
                <button
                  type="button"
                  disabled={busyId === "clear"}
                  onClick={handleClear}
                  className="text-[11px] font-medium text-red-600 hover:text-red-700"
                >
                  Clear
                </button>
              </div>

              <div className="flex-1 overflow-y-auto divide-y divide-slate-100 px-4">
                {items.map((item) => (
                  <div key={item.id} className="py-3 flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="text-xs font-semibold text-slate-900 truncate">
                        {item.dish_name}
                      </div>
                      <div className="text-[11px] text-slate-500 mt-0.5">
                        ₹{item.unit_price.toFixed(0)} each
                      </div>
                    </div>

                    <div className="flex items-center gap-1.5 shrink-0">
                      <div className="inline-flex items-center rounded-lg border border-slate-200 bg-slate-50">
                        <button
                          type="button"
                          disabled={busyId === item.id}
                          onClick={() => handleQty(item.id, item.quantity - 1)}
                          className="p-1 text-slate-600 hover:text-slate-900"
                        >
                          <Minus className="w-3 h-3" />
                        </button>
                        <span className="px-2 text-xs font-semibold text-slate-900">
                          {item.quantity}
                        </span>
                        <button
                          type="button"
                          disabled={busyId === item.id}
                          onClick={() => handleQty(item.id, item.quantity + 1)}
                          className="p-1 text-slate-600 hover:text-slate-900"
                        >
                          <Plus className="w-3 h-3" />
                        </button>
                      </div>
                      <button
                        type="button"
                        disabled={busyId === item.id}
                        onClick={() => handleQty(item.id, 0)}
                        className="p-1 text-slate-400 hover:text-red-600"
                        title="Remove"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  </div>
                ))}
              </div>

              <div className="p-4 border-t border-slate-200/80 bg-slate-50/70 space-y-3">
                {/* Budget progress bar */}
                <div>
                  <div className="flex justify-between text-[11px] mb-1">
                    <span className={overBudget ? "font-semibold text-amber-700" : "text-slate-500"}>
                      Budget usage (₹{Math.round(userBudget)} cap)
                    </span>
                    <span className="font-semibold text-slate-700">
                      ₹{total.toFixed(0)} / ₹{Math.round(userBudget)}
                    </span>
                  </div>
                  <div className="h-1.5 w-full rounded-full bg-slate-200 overflow-hidden">
                    <div
                      className={`h-full rounded-full transition-all ${
                        overBudget ? "bg-amber-500" : "bg-emerald-500"
                      }`}
                      style={{ width: `${budgetRatio}%` }}
                    />
                  </div>
                  {overBudget && (
                    <div className="mt-1.5 flex items-center gap-1 text-[11px] text-amber-700">
                      <AlertTriangle className="w-3 h-3 shrink-0" />
                      Exceeds your default budget
                    </div>
                  )}
                </div>

                <div className="space-y-1 text-xs text-slate-600">
                  <div className="flex justify-between">
                    <span>Subtotal</span>
                    <span>₹{(cart?.subtotal || 0).toFixed(2)}</span>
                  </div>
                  <div className="flex justify-between">
                    <span>Delivery</span>
                    <span>₹{(cart?.delivery_fee || 0).toFixed(2)}</span>
                  </div>
                  <div className="flex justify-between">
                    <span>Tax (5%)</span>
                    <span>₹{(cart?.tax || 0).toFixed(2)}</span>
                  </div>
                  <div className="flex justify-between text-sm font-bold text-slate-900 pt-1 border-t border-slate-200">
                    <span>Total</span>
                    <span>₹{total.toFixed(2)}</span>
                  </div>
                </div>

                <button
                  type="button"
                  disabled={streaming}
                  onClick={() => {
                    onSendChatPrompt("Preview my cart for checkout");
                    onCloseMobile?.();
                  }}
                  className="w-full rounded-xl bg-twiggy-500 hover:bg-twiggy-600 text-white py-2.5 text-xs font-semibold transition disabled:opacity-50 shadow-sm"
                >
                  Preview &amp; Checkout
                </button>
              </div>
            </>
          )}
        </div>
      ) : (
        <div className="flex-1 overflow-y-auto p-4 space-y-3">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-500 uppercase tracking-wider">
              Your Orders
            </span>
            <button
              type="button"
              onClick={onRefreshOrders}
              className="inline-flex items-center gap-1 text-xs text-twiggy-600 hover:text-twiggy-700 font-medium"
            >
              <RefreshCw className="w-3 h-3" />
              Refresh
            </button>
          </div>

          {usualOrder && (
            <button
              type="button"
              disabled={streaming}
              onClick={() => {
                onSendChatPrompt(`Order my usual from ${usualOrder.restaurant_name}`);
                onCloseMobile?.();
              }}
              className="w-full text-left rounded-xl border border-orange-200 bg-orange-50/60 hover:bg-orange-100/70 p-3 transition flex items-center justify-between gap-2"
            >
              <div className="min-w-0">
                <div className="text-[11px] font-bold text-twiggy-700 flex items-center gap-1">
                  <RotateCcw className="w-3 h-3" />
                  Reorder Usual
                </div>
                <div className="text-xs font-semibold text-slate-800 truncate">
                  {usualOrder.restaurant_name}
                </div>
              </div>
              <span className="text-xs font-bold text-twiggy-700 shrink-0">
                ₹{usualOrder.total_amount.toFixed(0)}
              </span>
            </button>
          )}

          {activeTrackedOrder && (
            <div>
              <div className="flex items-center justify-between mb-1">
                <span className="text-[11px] font-semibold text-slate-500">
                  {activeTrackedOrder.status === "DELIVERED" ||
                  activeTrackedOrder.status === "CANCELLED"
                    ? "Order Details"
                    : "Live Tracking"}
                </span>
                <button
                  type="button"
                  onClick={() => setTrackedOrderId(null)}
                  className="text-[11px] text-slate-400 hover:text-slate-600"
                >
                  Hide
                </button>
              </div>
              <LiveOrderCard
                initialOrder={activeTrackedOrder}
                token={token}
                onOrderUpdated={onOrderUpdated}
              />
            </div>
          )}

          {orders.length === 0 ? (
            <div className="text-center text-xs text-slate-400 py-8">No orders placed yet.</div>
          ) : (
            <div className="space-y-2.5">
              {orders.map((ord) => {
                const oid = getOrderId(ord);
                const ordItems = aggregateOrderItems(getOrderItems(ord));
                const isTerminal = ord.status === "DELIVERED" || ord.status === "CANCELLED";
                const badgeClass =
                  ord.status === "CANCELLED"
                    ? "bg-red-50 text-red-700 border-red-200"
                    : ord.status === "DELIVERED"
                    ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                    : "bg-orange-50 text-twiggy-700 border-orange-200";
                return (
                  <div
                    key={oid}
                    className="rounded-xl border border-slate-200 p-3 space-y-2 bg-white"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="text-xs font-bold text-slate-900 truncate">
                          {ord.restaurant_name}
                        </div>
                        <div className="text-[11px] text-slate-500">
                          {ordItems.map((i) => `${i.quantity}× ${i.dish_name}`).join(", ")}
                        </div>
                      </div>
                      <span
                        className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold shrink-0 ${badgeClass}`}
                      >
                        {ord.status.replace(/_/g, " ")}
                      </span>
                    </div>

                    <div className="flex items-center justify-between text-xs pt-1 border-t border-slate-100">
                      <span className="font-semibold text-slate-900">
                        ₹{ord.total_amount.toFixed(2)}
                      </span>
                      <button
                        type="button"
                        onClick={() => setTrackedOrderId(oid)}
                        className="text-xs font-semibold text-twiggy-600 hover:text-twiggy-700"
                      >
                        {isTerminal ? "View Details" : "Track Live"}
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}
    </div>
  );

  return (
    <>
      {/* Desktop Sticky Sidebar */}
      <aside className="hidden lg:block w-80 xl:w-96 shrink-0 h-full">{content}</aside>

      {/* Mobile Slide-Over Drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 lg:hidden bg-slate-900/40 backdrop-blur-xs flex justify-end">
          <div className="w-full max-w-sm h-full p-2 bg-[#FAFAFA]">{content}</div>
        </div>
      )}
    </>
  );
}
