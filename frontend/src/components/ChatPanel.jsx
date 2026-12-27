import React, { useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import {
  Bot,
  Clock,
  Loader2,
  Mic,
  MicOff,
  RotateCcw,
  Send,
  User as UserIcon,
  Volume2,
  VolumeX,
} from "lucide-react";
import { aggregateOrderItems } from "../api";
import { ToolTracePanel } from "./ToolTracePanel";
import { OrderPreviewCard } from "./OrderPreviewCard";
import { LiveOrderCard } from "./LiveOrderCard";

function previewMatchesCart(preview, cart) {
  if (!preview || !cart || !Array.isArray(cart.items) || cart.items.length === 0) {
    return false;
  }
  if (cart.restaurant_id && preview.restaurant_id && cart.restaurant_id !== preview.restaurant_id) {
    return false;
  }
  if (Math.abs(Number(cart.total_amount || 0) - Number(preview.total_amount || 0)) > 0.05) {
    return false;
  }
  const cartItems = cart.items || [];
  const prevItems = preview.items || [];
  if (cartItems.length !== prevItems.length) {
    return false;
  }
  const prevMap = new Map(prevItems.map((i) => [i.dish_id, Number(i.quantity || 0)]));
  return cartItems.every((i) => prevMap.get(i.dish_id) === Number(i.quantity || 0));
}

export function ChatPanel({
  user,
  token,
  cart,
  messages,
  suggestions,
  streaming,
  composerText,
  onComposerChange,
  onSendMessage,
  onOrderUpdated,
}) {
  const bottomRef = useRef(null);
  const recognitionRef = useRef(null);
  const [listening, setListening] = useState(false);
  const [speakingId, setSpeakingId] = useState(null);

  const hasSpeechInput = Boolean(
    typeof window !== "undefined" &&
      (window.SpeechRecognition || window.webkitSpeechRecognition)
  );
  const hasSpeechOutput = typeof window !== "undefined" && "speechSynthesis" in window;

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, streaming]);

  useEffect(() => {
    return () => {
      recognitionRef.current?.stop();
      if (hasSpeechOutput) {
        window.speechSynthesis.cancel();
      }
    };
  }, [hasSpeechOutput]);

  const toggleVoiceInput = () => {
    if (!hasSpeechInput) return;
    if (listening) {
      recognitionRef.current?.stop();
      setListening(false);
      return;
    }
    const Ctor = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!Ctor) return;
    const rec = new Ctor();
    rec.lang = "en-IN";
    rec.interimResults = false;
    rec.maxAlternatives = 1;
    rec.onresult = (ev) => {
      const transcript = ev.results?.[0]?.[0]?.transcript || "";
      if (transcript.trim()) {
        onComposerChange(
          composerText ? `${composerText.trim()} ${transcript.trim()}` : transcript.trim()
        );
      }
    };
    rec.onerror = () => setListening(false);
    rec.onend = () => setListening(false);
    recognitionRef.current = rec;
    setListening(true);
    rec.start();
  };

  const toggleSpeak = (msgId, text) => {
    if (!hasSpeechOutput) return;
    if (speakingId === msgId) {
      window.speechSynthesis.cancel();
      setSpeakingId(null);
      return;
    }
    window.speechSynthesis.cancel();
    const clean = text.replace(/[#*`]/g, "");
    const utterance = new SpeechSynthesisUtterance(clean);
    utterance.lang = "en-IN";
    utterance.onend = () => setSpeakingId(null);
    utterance.onerror = () => setSpeakingId(null);
    setSpeakingId(msgId);
    window.speechSynthesis.speak(utterance);
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    if (!composerText.trim() || streaming) return;
    onSendMessage(composerText.trim());
  };

  return (
    <div className="flex flex-col h-full bg-white rounded-2xl border border-slate-200/80 shadow-sm overflow-hidden">
      {/* Scrollable Message Area */}
      <div className="flex-1 overflow-y-auto px-4 sm:px-6 py-5 space-y-5">
        {messages.length === 0 ? (
          <div className="max-w-xl mx-auto py-6 sm:py-10 space-y-5">
            <div className="text-center space-y-2">
              <div className="inline-flex items-center gap-1.5 rounded-full bg-orange-50 border border-orange-200 px-3 py-1 text-xs font-semibold text-twiggy-700">
                <Clock className="w-3.5 h-3.5" />
                {suggestions?.meal_slot || "Mealtime"} in {user.city}
              </div>
              <h2 className="text-xl sm:text-2xl font-bold text-slate-900">
                {suggestions?.greeting || `Hi ${user.name.split(" ")[0]}, what are you craving?`}
              </h2>
              <p className="text-xs sm:text-sm text-slate-500">
                Powered by remote MCP guardrails · Strict {user.diet.toUpperCase()}
                {user.allergens.length > 0 ? ` · No ${user.allergens.join(", ")}` : ""} · Budget ₹
                {Math.round(user.budget)}
              </p>
            </div>

            {/* Order Your Usual card when history exists */}
            {suggestions?.usual_order && (
              <div className="rounded-2xl border border-orange-200 bg-gradient-to-br from-orange-50/80 to-white p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div className="space-y-1">
                  <div className="inline-flex items-center gap-1 text-[11px] font-bold uppercase tracking-wider text-twiggy-700">
                    <RotateCcw className="w-3.5 h-3.5" />
                    Order Your Usual
                  </div>
                  <div className="text-sm font-bold text-slate-900">
                    {suggestions.usual_order.restaurant_name}
                  </div>
                  <div className="text-xs text-slate-600">
                    {aggregateOrderItems(suggestions.usual_order.items)
                      .map((i) => `${i.quantity}× ${i.dish_name}`)
                      .join(", ")}{" "}
                    · ₹{suggestions.usual_order.total_amount.toFixed(0)}
                  </div>
                </div>
                <button
                  type="button"
                  disabled={streaming}
                  onClick={() =>
                    onSendMessage(
                      `Order my usual from ${suggestions.usual_order?.restaurant_name}`
                    )
                  }
                  className="shrink-0 rounded-xl bg-twiggy-500 hover:bg-twiggy-600 text-white px-4 py-2 text-xs font-semibold transition shadow-sm"
                >
                  Order Usual
                </button>
              </div>
            )}

            {/* 4 Quick Starter Chips */}
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              {(suggestions?.chips || []).map((chip) => (
                <button
                  key={chip.label}
                  type="button"
                  disabled={streaming}
                  onClick={() => onSendMessage(chip.prompt)}
                  className="text-left rounded-2xl border border-slate-200 hover:border-twiggy-300 hover:bg-orange-50/40 p-3.5 transition group"
                >
                  <div className="text-[11px] font-bold uppercase tracking-wider text-twiggy-600 mb-1">
                    {chip.label}
                  </div>
                  <div className="text-xs text-slate-700 group-hover:text-slate-900 leading-snug">
                    {chip.prompt}
                  </div>
                </button>
              ))}
            </div>
          </div>
        ) : (
          messages.map((msg, msgIdx) => {
            const isUser = msg.role === "user";
            const hasNewerPreviewOrOrder = messages
              .slice(msgIdx + 1)
              .some((later) => Boolean(later.preview || later.order));
            const previewSuperseded =
              Boolean(msg.preview) &&
              (hasNewerPreviewOrOrder || !previewMatchesCart(msg.preview, cart));
            return (
              <div
                key={msg.id}
                className={`flex gap-3 ${isUser ? "justify-end" : "justify-start"}`}
              >
                {!isUser && (
                  <div className="w-8 h-8 rounded-xl bg-orange-100 text-twiggy-600 flex items-center justify-center shrink-0 mt-0.5">
                    <Bot className="w-4 h-4" />
                  </div>
                )}

                <div
                  className={`max-w-[85%] sm:max-w-[78%] ${
                    isUser
                      ? "rounded-2xl rounded-tr-sm bg-twiggy-500 text-white px-4 py-2.5 text-sm shadow-sm"
                      : "flex-1 min-w-0"
                  }`}
                >
                  {isUser ? (
                    <p className="whitespace-pre-wrap leading-relaxed">{msg.content}</p>
                  ) : (
                    <div className="rounded-2xl rounded-tl-sm border border-slate-200/80 bg-slate-50/60 px-4 py-3 text-sm text-slate-800">
                      {msg.content ? (
                        <div className="prose-chat">
                          <ReactMarkdown>{msg.content}</ReactMarkdown>
                        </div>
                      ) : msg.streaming ? (
                        <div className="flex items-center gap-2 text-xs text-slate-500 py-1">
                          <Loader2 className="w-3.5 h-3.5 animate-spin text-twiggy-500" />
                          Genie is checking menus &amp; safety rules via MCP...
                        </div>
                      ) : null}

                      <ToolTracePanel toolCalls={msg.toolCalls} />

                      {msg.preview && (
                        <OrderPreviewCard
                          preview={msg.preview}
                          disabled={streaming}
                          superseded={previewSuperseded}
                          onConfirm={onSendMessage}
                        />
                      )}

                      {msg.order && (
                        <LiveOrderCard
                          initialOrder={msg.order}
                          token={token}
                          onOrderUpdated={onOrderUpdated}
                        />
                      )}

                      {!msg.streaming && msg.content && (
                        <div className="mt-2 pt-2 border-t border-slate-200/60 flex items-center justify-between gap-2 text-[11px] text-slate-400">
                          <div className="flex items-center gap-2">
                            {msg.metrics && (
                              <span>
                                {msg.metrics.tool_calls_count} tools ·{" "}
                                {Math.round(msg.metrics.latency_ms)} ms
                              </span>
                            )}
                          </div>
                          {hasSpeechOutput && (
                            <button
                              type="button"
                              onClick={() => toggleSpeak(msg.id, msg.content)}
                              className="inline-flex items-center gap-1 hover:text-slate-600 transition"
                              title="Read aloud"
                            >
                              {speakingId === msg.id ? (
                                <>
                                  <VolumeX className="w-3.5 h-3.5 text-twiggy-500" />
                                  Stop
                                </>
                              ) : (
                                <>
                                  <Volume2 className="w-3.5 h-3.5" />
                                  Listen
                                </>
                              )}
                            </button>
                          )}
                        </div>
                      )}
                    </div>
                  )}
                </div>

                {isUser && (
                  <div className="w-8 h-8 rounded-xl bg-slate-200 text-slate-700 flex items-center justify-center shrink-0 mt-0.5">
                    <UserIcon className="w-4 h-4" />
                  </div>
                )}
              </div>
            );
          })
        )}
        <div ref={bottomRef} />
      </div>

      {/* Composer */}
      <form
        onSubmit={handleSubmit}
        className="border-t border-slate-200/80 bg-white px-3 sm:px-4 py-3 flex items-center gap-2"
      >
        {hasSpeechInput && (
          <button
            type="button"
            onClick={toggleVoiceInput}
            title={listening ? "Stop voice input" : "Voice order (Speech-to-Text)"}
            className={`rounded-xl p-2.5 border transition shrink-0 ${
              listening
                ? "border-red-300 bg-red-50 text-red-600 animate-pulse"
                : "border-slate-200 bg-slate-50 text-slate-600 hover:bg-slate-100"
            }`}
          >
            {listening ? <MicOff className="w-4 h-4" /> : <Mic className="w-4 h-4" />}
          </button>
        )}

        <input
          type="text"
          value={composerText}
          onChange={(e) => onComposerChange(e.target.value)}
          disabled={streaming}
          placeholder={
            listening
              ? "Listening..."
              : `Ask Genie in English or Hinglish (e.g. spicy ${user.diet} under ₹${Math.round(
                  user.budget
                )})...`
          }
          className="flex-1 rounded-xl border border-slate-200 bg-slate-50/70 focus:bg-white px-3.5 py-2.5 text-sm focus:border-twiggy-500 focus:outline-none focus:ring-2 focus:ring-twiggy-500/15 disabled:opacity-60"
        />

        <button
          type="submit"
          disabled={streaming || !composerText.trim()}
          className="inline-flex items-center gap-1.5 rounded-xl bg-twiggy-500 hover:bg-twiggy-600 text-white px-4 py-2.5 text-sm font-semibold transition disabled:opacity-50 shrink-0 shadow-sm"
        >
          {streaming ? <Loader2 className="w-4 h-4 animate-spin" /> : <Send className="w-4 h-4" />}
          <span className="hidden sm:inline">Send</span>
        </button>
      </form>
    </div>
  );
}
