import React, { useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, Clock, Receipt, ShieldAlert } from "lucide-react";

export function OrderPreviewCard({ preview, disabled, superseded = false, onConfirm }) {
  const [secondsLeft, setSecondsLeft] = useState(() => {
    const diff = Math.floor((new Date(preview.expires_at).getTime() - Date.now()) / 1000);
    return Math.max(0, diff);
  });

  useEffect(() => {
    const timer = window.setInterval(() => {
      const diff = Math.floor((new Date(preview.expires_at).getTime() - Date.now()) / 1000);
      setSecondsLeft(Math.max(0, diff));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [preview.expires_at]);

  const mins = Math.floor(secondsLeft / 60);
  const secs = secondsLeft % 60;
  const expired = secondsLeft <= 0;
  const inactive = expired || superseded;

  const confirmText = preview.requires_high_value_confirmation
    ? `Yes, I explicitly confirm this high-value order of ₹${preview.total_amount.toFixed(
        2
      )} (confirmation ${preview.confirmation_id}). Place the order now.`
    : `Yes, please confirm and place this order (confirmation ${preview.confirmation_id}).`;

  return (
    <div className="mt-3 rounded-2xl border border-orange-200 bg-white shadow-sm overflow-hidden">
      <div className="px-4 py-3 bg-gradient-to-r from-orange-50 to-amber-50/70 border-b border-orange-100 flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Receipt className="w-4 h-4 text-twiggy-600" />
          <div>
            <div className="text-xs font-bold text-slate-900">
              Order Preview · {preview.restaurant_name}
            </div>
            <div className="text-[11px] text-slate-500">
              Delivering to {preview.delivery_address}
            </div>
          </div>
        </div>
        <span
          className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
            superseded
              ? "bg-slate-100 text-slate-500"
              : expired
              ? "bg-red-100 text-red-700"
              : "bg-white border border-orange-200 text-twiggy-700"
          }`}
        >
          <Clock className="w-3 h-3" />
          {superseded ? "Superseded" : expired ? "Expired" : `${mins}:${secs.toString().padStart(2, "0")}`}
        </span>
      </div>

      <div className="p-4 space-y-3">
        <div className="divide-y divide-slate-100 text-xs">
          {preview.items.map((item) => (
            <div key={item.id || item.dish_id} className="py-1.5 flex items-center justify-between">
              <span className="text-slate-700">
                <span className="font-semibold">{item.quantity}×</span> {item.dish_name}
              </span>
              <span className="font-medium text-slate-900">₹{item.line_total.toFixed(2)}</span>
            </div>
          ))}
        </div>

        <div className="border-t border-slate-100 pt-2.5 space-y-1 text-xs text-slate-600">
          <div className="flex justify-between">
            <span>Subtotal</span>
            <span>₹{preview.subtotal.toFixed(2)}</span>
          </div>
          <div className="flex justify-between">
            <span>Delivery Fee</span>
            <span>₹{preview.delivery_fee.toFixed(2)}</span>
          </div>
          <div className="flex justify-between">
            <span>Taxes (5% GST)</span>
            <span>₹{preview.tax.toFixed(2)}</span>
          </div>
          <div className="flex justify-between font-bold text-sm text-slate-900 pt-1">
            <span>Total ({preview.eta_minutes ?? 30} min ETA)</span>
            <span>₹{preview.total_amount.toFixed(2)}</span>
          </div>
        </div>

        {preview.exceeds_user_budget && (
          <div className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
            <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5 text-amber-600" />
            <span>
              Exceeds your configured budget. Review total (₹{preview.total_amount.toFixed(2)})
              before confirming.
            </span>
          </div>
        )}

        {preview.requires_high_value_confirmation && (
          <div className="flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800">
            <ShieldAlert className="w-4 h-4 shrink-0 mt-0.5 text-red-600" />
            <span>
              <strong>High-Value Gate (&gt; ₹2,000):</strong> Explicit confirmation for ₹
              {preview.total_amount.toFixed(2)} is required by server guardrails.
            </span>
          </div>
        )}

        <button
          type="button"
          disabled={disabled || inactive}
          onClick={() => onConfirm(confirmText)}
          className={`w-full inline-flex items-center justify-center gap-1.5 rounded-xl py-2.5 text-xs font-semibold text-white transition disabled:opacity-50 ${
            preview.requires_high_value_confirmation
              ? "bg-rose-600 hover:bg-rose-700"
              : "bg-twiggy-500 hover:bg-twiggy-600"
          }`}
        >
          <CheckCircle2 className="w-4 h-4" />
          {superseded
            ? "Preview Superseded — Cart Updated"
            : expired
            ? "Preview Expired — Ask Genie Again"
            : preview.requires_high_value_confirmation
            ? `Confirm High-Value Order (₹${preview.total_amount.toFixed(2)})`
            : "Yes, Place Order"}
        </button>
      </div>
    </div>
  );
}
