import React, { useState } from "react";
import { CheckCircle2, ChevronDown, ChevronRight, ShieldAlert, Wrench } from "lucide-react";

export function ToolTracePanel({ toolCalls }) {
  const [expanded, setExpanded] = useState(false);
  const [openStepIdx, setOpenStepIdx] = useState(null);

  if (!toolCalls || toolCalls.length === 0) return null;

  const blockedCount = toolCalls.filter((t) => t.blocked || t.ok === false).length;

  return (
    <div className="mt-2.5 rounded-xl border border-slate-200/80 bg-slate-50/70 overflow-hidden">
      <button
        type="button"
        onClick={() => setExpanded((prev) => !prev)}
        className="w-full px-3 py-2 flex items-center justify-between text-xs text-slate-600 hover:bg-slate-100/70 transition"
      >
        <div className="flex items-center gap-2 font-medium">
          <Wrench className="w-3.5 h-3.5 text-slate-400" />
          <span>
            MCP Tool Trace ({toolCalls.length} step{toolCalls.length === 1 ? "" : "s"})
          </span>
          {blockedCount > 0 && (
            <span className="inline-flex items-center gap-1 rounded-full bg-red-100 text-red-700 px-2 py-0.5 text-[10px] font-semibold">
              <ShieldAlert className="w-3 h-3" />
              {blockedCount} blocked
            </span>
          )}
        </div>
        {expanded ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
      </button>

      {expanded && (
        <div className="border-t border-slate-200/80 divide-y divide-slate-200/60 bg-white">
          {toolCalls.map((step, idx) => {
            const isBlocked = step.blocked || step.ok === false;
            const isPending = step.ok === undefined && step.blocked === undefined;
            const isStepOpen = openStepIdx === idx;
            return (
              <div key={`${step.name}-${idx}`} className="px-3 py-2 text-xs">
                <button
                  type="button"
                  onClick={() => setOpenStepIdx(isStepOpen ? null : idx)}
                  className="w-full flex items-center justify-between gap-2 text-left"
                >
                  <div className="flex items-center gap-2 min-w-0">
                    {isPending ? (
                      <span className="rounded-full bg-slate-100 text-slate-600 px-2 py-0.5 text-[10px] font-semibold">
                        RUNNING
                      </span>
                    ) : isBlocked ? (
                      <span className="inline-flex items-center gap-1 rounded-full bg-red-100 text-red-700 px-2 py-0.5 text-[10px] font-semibold shrink-0">
                        <ShieldAlert className="w-3 h-3" />
                        BLOCKED{step.error_code ? ` · ${step.error_code}` : ""}
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 text-emerald-700 px-2 py-0.5 text-[10px] font-semibold shrink-0">
                        <CheckCircle2 className="w-3 h-3" />
                        OK
                      </span>
                    )}
                    <code className="font-mono font-semibold text-slate-800 truncate">
                      {step.name}
                    </code>
                  </div>
                  <div className="flex items-center gap-2 shrink-0 text-[11px] text-slate-400">
                    {step.latency_ms != null && <span>{Math.round(step.latency_ms)} ms</span>}
                    {isStepOpen ? (
                      <ChevronDown className="w-3.5 h-3.5" />
                    ) : (
                      <ChevronRight className="w-3.5 h-3.5" />
                    )}
                  </div>
                </button>

                {step.summary && (
                  <p className="mt-1 text-[11px] text-slate-600 leading-snug">{step.summary}</p>
                )}

                {isStepOpen && step.args && (
                  <pre className="mt-1.5 rounded-lg bg-slate-900 text-slate-100 p-2 text-[11px] overflow-x-auto">
                    {JSON.stringify(step.args, null, 2)}
                  </pre>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
