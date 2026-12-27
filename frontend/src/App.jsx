import { useCallback, useEffect, useRef, useState } from "react";
import { AlertCircle, Loader2, X } from "lucide-react";
import {
  api,
  ApiError,
  getOrderId,
  registerApiHandlers,
  streamChatMessage,
} from "./api";
import { AuthScreen } from "./components/AuthScreen";
import { BrowseRestaurantsModal } from "./components/BrowseRestaurantsModal";
import { CartOrdersSidebar } from "./components/CartOrdersSidebar";
import { ChatPanel } from "./components/ChatPanel";
import { Navbar } from "./components/Navbar";
import { ProfileModal } from "./components/ProfileModal";

const TOKEN_KEY = "twiggy_jwt_token";
const SESSION_KEY = "twiggy_chat_session_id";

function newSessionId() {
  return typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `sess-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

export function App() {
  const [token, setToken] = useState(() => localStorage.getItem(TOKEN_KEY));
  const [sessionId, setSessionId] = useState(
    () => localStorage.getItem(SESSION_KEY) || newSessionId()
  );
  const [user, setUser] = useState(null);
  const [bootstrapping, setBootstrapping] = useState(Boolean(token));
  const [authNotice, setAuthNotice] = useState(null);

  const [messages, setMessages] = useState([]);
  const [suggestions, setSuggestions] = useState(null);
  const [cart, setCart] = useState(null);
  const [orders, setOrders] = useState([]);
  const [composerText, setComposerText] = useState("");
  const [streaming, setStreaming] = useState(false);

  const [showProfile, setShowProfile] = useState(false);
  const [showRestaurants, setShowRestaurants] = useState(false);
  const [mobileCartOpen, setMobileCartOpen] = useState(false);
  const [slowNotice, setSlowNotice] = useState(false);
  const [bannerError, setBannerError] = useState(null);

  const abortRef = useRef(null);

  const clearAuth = useCallback((notice) => {
    abortRef.current?.abort();
    abortRef.current = null;
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(SESSION_KEY);
    setToken(null);
    setUser(null);
    setCart(null);
    setOrders([]);
    setMessages([]);
    setSuggestions(null);
    setStreaming(false);
    if (notice) setAuthNotice(notice);
  }, []);

  useEffect(() => {
    registerApiHandlers({
      onUnauthorized: () => clearAuth("Your session expired. Please sign in again."),
      onSlowRequest: (isSlow) => setSlowNotice(isSlow),
    });
  }, [clearAuth]);

  const loadWorkspaceData = useCallback(async (activeToken, activeSessionId) => {
    const [me, sugg, cartData, ordersData, history] = await Promise.all([
      api.getMe(activeToken),
      api.getSuggestions(activeToken),
      api.getCart(activeToken),
      api.getOrders(activeToken),
      api.getChatHistory(activeToken, activeSessionId),
    ]);
    setUser(me);
    setSuggestions(sugg);
    setCart(cartData);
    setOrders(ordersData);
    setMessages(
      history.map((h) => ({
        id: h.id,
        role: h.role,
        content: h.content,
        created_at: h.created_at,
        toolCalls: Array.isArray(h.tool_trace) ? h.tool_trace : [],
      }))
    );
  }, []);

  useEffect(() => {
    if (!token) {
      setBootstrapping(false);
      return;
    }
    localStorage.setItem(SESSION_KEY, sessionId);
    setBootstrapping(true);
    loadWorkspaceData(token, sessionId)
      .catch((err) => {
        if (!(err instanceof ApiError && err.status === 401)) {
          setBannerError(err instanceof Error ? err.message : "Failed to load workspace.");
        }
      })
      .finally(() => setBootstrapping(false));
  }, [token, sessionId, loadWorkspaceData]);

  const handleAuthenticated = (auth) => {
    const freshSession = newSessionId();
    localStorage.setItem(TOKEN_KEY, auth.token);
    localStorage.setItem(SESSION_KEY, freshSession);
    setAuthNotice(null);
    setBannerError(null);
    setSessionId(freshSession);
    setUser(auth.user);
    setToken(auth.token);
  };

  const handleNewChat = async () => {
    abortRef.current?.abort();
    setStreaming(false);
    const oldSession = sessionId;
    const fresh = newSessionId();
    localStorage.setItem(SESSION_KEY, fresh);
    setSessionId(fresh);
    setMessages([]);
    setBannerError(null);
    if (token) {
      api.deleteChatHistory(token, oldSession).catch(() => {});
    }
  };

  const handleOrderUpdated = useCallback((updated) => {
    const targetId = getOrderId(updated);
    setOrders((prev) => {
      const exists = prev.some((o) => getOrderId(o) === targetId);
      if (!exists) return [updated, ...prev];
      return prev.map((o) => (getOrderId(o) === targetId ? { ...o, ...updated } : o));
    });
  }, []);

  const refreshOrders = useCallback(() => {
    if (!token) return;
    api
      .getOrders(token)
      .then(setOrders)
      .catch(() => {});
  }, [token]);

  const handleSendMessage = async (text) => {
    if (!token || streaming) return;
    const trimmed = text.trim();
    if (!trimmed) return;

    setBannerError(null);
    setComposerText("");
    setStreaming(true);

    const userMsgId = `u-${Date.now()}`;
    const assistantMsgId = `a-${Date.now()}`;
    const nowIso = new Date().toISOString();

    setMessages((prev) => [
      ...prev,
      { id: userMsgId, role: "user", content: trimmed, created_at: nowIso, toolCalls: [] },
      {
        id: assistantMsgId,
        role: "assistant",
        content: "",
        created_at: nowIso,
        streaming: true,
        toolCalls: [],
      },
    ]);

    const controller = new AbortController();
    abortRef.current = controller;

    try {
      await streamChatMessage(
        token,
        { message: trimmed, session_id: sessionId },
        {
          onSession: (sid) => {
            if (sid && sid !== sessionId) {
              localStorage.setItem(SESSION_KEY, sid);
              setSessionId(sid);
            }
          },
          onToolCall: (tc) => {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantMsgId
                  ? {
                      ...m,
                      toolCalls: [
                        ...m.toolCalls,
                        { step: tc.step, name: tc.name, args: tc.args },
                      ],
                    }
                  : m
              )
            );
          },
          onToolResult: (tr) => {
            setMessages((prev) =>
              prev.map((m) => {
                if (m.id !== assistantMsgId) return m;
                const updated = [...m.toolCalls];
                const idx = [...updated]
                  .reverse()
                  .findIndex((t) => t.name === tr.name && t.ok === undefined);
                const realIdx = idx === -1 ? -1 : updated.length - 1 - idx;
                if (realIdx >= 0) {
                  updated[realIdx] = {
                    ...updated[realIdx],
                    ok: tr.ok,
                    summary: tr.summary,
                    blocked: tr.blocked,
                    error_code: tr.error_code,
                    latency_ms: tr.latency_ms,
                  };
                } else {
                  updated.push(tr);
                }
                return { ...m, toolCalls: updated };
              })
            );
          },
          onCartUpdate: (nextCart) => {
            setCart(nextCart);
          },
          onPreview: (preview) => {
            setMessages((prev) =>
              prev.map((m) => (m.id === assistantMsgId ? { ...m, preview: preview || null } : m))
            );
          },
          onOrderUpdate: (order) => {
            handleOrderUpdated(order);
            setMessages((prev) =>
              prev.map((m) => (m.id === assistantMsgId ? { ...m, order } : m))
            );
            refreshOrders();
          },
          onToken: (chunk) => {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantMsgId ? { ...m, content: m.content + chunk } : m
              )
            );
          },
          onDone: (done) => {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantMsgId
                  ? {
                      ...m,
                      streaming: false,
                      content: m.content || done.reply,
                      metrics: {
                        tool_calls_count: done.tool_calls_count,
                        latency_ms: done.latency_ms,
                        input_tokens: done.input_tokens,
                        output_tokens: done.output_tokens,
                        cost_usd: done.cost_usd,
                      },
                    }
                  : m
              )
            );
          },
          onError: (message) => {
            setBannerError(message);
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantMsgId
                  ? {
                      ...m,
                      streaming: false,
                      content: m.content || `⚠️ ${message}`,
                    }
                  : m
              )
            );
          },
        },
        controller.signal
      );
    } catch (err) {
      if (err?.name !== "AbortError") {
        const msg = err instanceof Error ? err.message : "Failed to reach Genie.";
        setBannerError(msg);
        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantMsgId
              ? { ...m, streaming: false, content: m.content || `⚠️ ${msg}` }
              : m
          )
        );
      }
    } finally {
      setStreaming(false);
      abortRef.current = null;
    }
  };

  if (!token) {
    return (
      <>
        {slowNotice && (
          <div className="fixed top-3 left-1/2 -translate-x-1/2 z-50 rounded-full bg-slate-900 text-white px-4 py-2 text-xs shadow-lg flex items-center gap-2">
            <Loader2 className="w-3.5 h-3.5 animate-spin text-twiggy-500" />
            Waking up Twiggy server, please wait a moment...
          </div>
        )}
        <AuthScreen onAuthenticated={handleAuthenticated} initialNotice={authNotice} />
      </>
    );
  }

  if (bootstrapping || !user) {
    return (
      <div className="min-h-screen flex flex-col items-center justify-center gap-3 text-slate-600 bg-[#FAFAFA]">
        <Loader2 className="w-7 h-7 animate-spin text-twiggy-500" />
        <p className="text-sm font-medium">
          {slowNotice
            ? "Waking up Twiggy server, please wait a moment..."
            : "Loading your Twiggy Genie workspace..."}
        </p>
      </div>
    );
  }

  const cartCount = (cart?.items || []).reduce((acc, i) => acc + i.quantity, 0);

  return (
    <div className="h-screen flex flex-col bg-[#FAFAFA]">
      <Navbar
        user={user}
        cartCount={cartCount}
        onOpenProfile={() => setShowProfile(true)}
        onOpenRestaurants={() => setShowRestaurants(true)}
        onNewChat={handleNewChat}
        onLogout={() => clearAuth()}
        onOpenMobileCart={() => setMobileCartOpen(true)}
      />

      {slowNotice && (
        <div className="bg-amber-50 border-b border-amber-200 px-4 py-2 text-xs text-amber-800 flex items-center justify-center gap-2">
          <Loader2 className="w-3.5 h-3.5 animate-spin" />
          Waking up Twiggy server, please wait a moment...
        </div>
      )}

      {bannerError && (
        <div className="bg-red-50 border-b border-red-200 px-4 py-2 text-xs text-red-700 flex items-center justify-between max-w-7xl mx-auto w-full">
          <span className="flex items-center gap-1.5">
            <AlertCircle className="w-4 h-4 shrink-0" />
            {bannerError}
          </span>
          <button type="button" onClick={() => setBannerError(null)}>
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      <main className="flex-1 min-h-0 max-w-7xl w-full mx-auto px-3 sm:px-6 py-4 flex gap-4">
        <div className="flex-1 min-w-0 h-full">
          <ChatPanel
            user={user}
            token={token}
            cart={cart}
            messages={messages}
            suggestions={suggestions}
            streaming={streaming}
            composerText={composerText}
            onComposerChange={setComposerText}
            onSendMessage={handleSendMessage}
            onOrderUpdated={handleOrderUpdated}
          />
        </div>

        <CartOrdersSidebar
          token={token}
          userBudget={user.budget}
          cart={cart}
          orders={orders}
          usualOrder={suggestions?.usual_order || null}
          streaming={streaming}
          onCartChanged={setCart}
          onOrderUpdated={handleOrderUpdated}
          onRefreshOrders={refreshOrders}
          onSendChatPrompt={handleSendMessage}
          mobileOpen={mobileCartOpen}
          onCloseMobile={() => setMobileCartOpen(false)}
        />
      </main>

      {showProfile && (
        <ProfileModal
          token={token}
          user={user}
          onClose={() => setShowProfile(false)}
          onUpdated={(updated) => {
            setUser(updated);
            api.getSuggestions(token).then(setSuggestions).catch(() => {});
          }}
        />
      )}

      {showRestaurants && (
        <BrowseRestaurantsModal
          defaultCity={user.city}
          onClose={() => setShowRestaurants(false)}
          onAskGenie={(prompt) => setComposerText(prompt)}
        />
      )}
    </div>
  );
}

export default App;
