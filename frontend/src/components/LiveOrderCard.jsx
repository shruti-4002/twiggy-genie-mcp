import React, { useEffect, useState } from "react";
import { Ban, CheckCircle2, Clock, Loader2, PackageCheck, Truck } from "lucide-react";
import {
  aggregateOrderItems,
  api,
  ApiError,
  getOrderId,
  getOrderItems,
  subscribeOrderEvents,
} from "../api";
import { ORDER_STEPS } from "../constants";

export function LiveOrderCard({ initialOrder, token, onOrderUpdated }) {
  const [order, setOrder] = useState(initialOrder);
  const [cancelling, setCancelling] = useState(false);
  const [error, setError] = useState(null);

  const orderId = getOrderId(order);

  useEffect(() => {
    setOrder(initialOrder);
  }, [initialOrder]);

  useEffect(() => {
    if (!orderId || order.status === "DELIVERED" || order.status === "CANCELLED") {
      return;
    }
    const unsubscribe = subscribeOrderEvents(
      orderId,
      token,
      (updated) => {
        setOrder(updated);
        onOrderUpdated?.(updated);
      },
      () => {
        // EventSource automatically retries on transient drops
      }
    );
    return unsubscribe;
  }, [orderId, order.status, token, onOrderUpdated]);

  const canCancel = order.status === "PLACED" || order.status === "ACCEPTED";
  const isCancelled = order.status === "CANCELLED";
  const currentIdx = ORDER_STEPS.findIndex((s) => s.key === order.status);
  const items = aggregateOrderItems(getOrderItems(order));

  const handleCancel = async () => {
    if (!orderId) return;
    setCancelling(true);
    setError(null);
    try {
      const updated = await api.cancelOrder(token, orderId);
      setOrder(updated);
      onOrderUpdated?.(updated);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not cancel order.");
    } finally {
      setCancelling(false);
    }
  };

  return (
    <div className="mt-3 rounded-2xl border border-slate-200 bg-white shadow-sm overflow-hidden">
      <div className="px-4 py-3 bg-slate-50 border-b border-slate-100 flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          {isCancelled ? (
            <Ban className="w-4 h-4 text-red-500 shrink-0" />
          ) : order.status === "DELIVERED" ? (
            <PackageCheck className="w-4 h-4 text-emerald-600 shrink-0" />
          ) : (
            <Truck className="w-4 h-4 text-twiggy-500 shrink-0" />
          )}
          <div className="min-w-0">
            <div className="text-xs font-bold text-slate-900 truncate">
              {order.restaurant_name}
            </div>
            <div className="text-[11px] text-slate-500 truncate">
              Order #{orderId.slice(0, 8)} · ₹{order.total_amount.toFixed(2)}
            </div>
          </div>
        </div>
        <span
          className={`rounded-full px-2.5 py-0.5 text-[10px] font-bold uppercase ${
            isCancelled
              ? "bg-red-100 text-red-700"
              : order.status === "DELIVERED"
              ? "bg-emerald-100 text-emerald-700"
              : "bg-orange-100 text-twiggy-700"
          }`}
        >
          {order.status.replace(/_/g, " ")}
        </span>
      </div>

      <div className="p-4 space-y-3">
        {!isCancelled && (
          <div className="grid grid-cols-5 gap-1">
            {ORDER_STEPS.map((step, idx) => {
              const done = idx <= currentIdx;
              const isCurrent = idx === currentIdx && order.status !== "DELIVERED";
              return (
                <div key={step.key} className="flex flex-col items-center text-center">
                  <div
                    className={`w-full h-1.5 rounded-full mb-1.5 transition-all ${
                      done ? "bg-twiggy-500" : "bg-slate-200"
                    } ${isCurrent ? "animate-pulse" : ""}`}
                  />
                  <span
                    className={`text-[10px] leading-tight ${
                      done ? "font-semibold text-slate-800" : "text-slate-400"
                    }`}
                  >
                    {step.label}
                  </span>
                </div>
              );
            })}
          </div>
        )}

        <div className="text-xs text-slate-600 space-y-1 bg-slate-50/70 rounded-xl p-2.5">
          {items.map((item, i) => (
            <div key={`${item.dish_id}-${i}`} className="flex justify-between">
              <span>
                {item.quantity}× {item.dish_name}
              </span>
              <span className="font-medium text-slate-800">₹{item.line_total.toFixed(2)}</span>
            </div>
          ))}
        </div>

        <div className="flex items-center justify-between gap-2 text-xs">
          <span className="inline-flex items-center gap-1 text-slate-500">
            {order.status === "DELIVERED" ? (
              <>
                <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" />
                Delivered to {order.delivery_address}
              </>
            ) : isCancelled ? (
              "Order cancelled"
            ) : (
              <>
                <Clock className="w-3.5 h-3.5 text-twiggy-500" />
                Est. delivery in {order.eta_minutes} mins
              </>
            )}
          </span>

          {canCancel && (
            <button
              type="button"
              disabled={cancelling}
              onClick={handleCancel}
              className="inline-flex items-center gap-1 rounded-lg border border-red-200 bg-red-50 hover:bg-red-100 text-red-700 px-2.5 py-1 text-[11px] font-semibold disabled:opacity-50"
            >
              {cancelling && <Loader2 className="w-3 h-3 animate-spin" />}
              Cancel Order
            </button>
          )}
        </div>

        {error && <div className="text-xs text-red-600">{error}</div>}
      </div>
    </div>
  );
}
