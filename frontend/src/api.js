function normalizeApiBase(rawValue) {
  const cleaned = (rawValue || "/api").trim().replace(/\/+$/, "");
  if (!cleaned || cleaned === "/api") return "/api";
  if (/^https?:\/\//i.test(cleaned) && !cleaned.endsWith("/api")) {
    return `${cleaned}/api`;
  }
  return cleaned;
}

export const API_BASE_URL = normalizeApiBase(import.meta.env.VITE_API_BASE_URL);

let onUnauthorizedHandler = null;
let onSlowRequestHandler = null;

export function registerApiHandlers(handlers) {
  onUnauthorizedHandler = handlers.onUnauthorized;
  onSlowRequestHandler = handlers.onSlowRequest;
}

export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

export function getOrderId(order) {
  return order.id || order.order_id || "";
}

export function getOrderItems(order) {
  return order.items_snapshot && order.items_snapshot.length > 0
    ? order.items_snapshot
    : order.items || [];
}

export function aggregateOrderItems(items) {
  const grouped = new Map();
  for (const item of items || []) {
    const key = item.dish_id || item.dish_name;
    const prev = grouped.get(key);
    if (prev) {
      prev.quantity += Number(item.quantity || 0);
      prev.line_total += Number(item.line_total || 0);
    } else {
      grouped.set(key, {
        ...item,
        quantity: Number(item.quantity || 0),
        line_total: Number(item.line_total || 0),
      });
    }
  }
  return Array.from(grouped.values());
}

async function apiFetch(path, options = {}) {
  const { token, skipAuthClear, headers, ...rest } = options;
  const reqHeaders = new Headers(headers);
  if (!reqHeaders.has("Content-Type") && rest.body) {
    reqHeaders.set("Content-Type", "application/json");
  }
  if (token) {
    reqHeaders.set("Authorization", `Bearer ${token}`);
  }

  let slowTimer;
  let triggeredSlow = false;
  if (onSlowRequestHandler) {
    slowTimer = window.setTimeout(() => {
      triggeredSlow = true;
      onSlowRequestHandler?.(true);
    }, 4000);
  }

  try {
    const res = await fetch(`${API_BASE_URL}${path}`, {
      ...rest,
      headers: reqHeaders,
    });

    if (res.status === 401 && !skipAuthClear) {
      onUnauthorizedHandler?.();
      throw new ApiError(401, "Session expired. Please sign in again.");
    }

    if (!res.ok) {
      let detail = `Request failed (${res.status})`;
      try {
        const errBody = await res.json();
        if (typeof errBody?.detail === "string") {
          detail = errBody.detail;
        } else if (Array.isArray(errBody?.detail)) {
          detail = errBody.detail.map((e) => e.msg || "").join(", ") || detail;
        }
      } catch {
        // ignore JSON parse failure on error body
      }
      throw new ApiError(res.status, detail);
    }

    return await res.json();
  } finally {
    if (slowTimer !== undefined) {
      window.clearTimeout(slowTimer);
    }
    if (triggeredSlow) {
      onSlowRequestHandler?.(false);
    }
  }
}

export const api = {
  login(email, password) {
    return apiFetch("/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
      skipAuthClear: true,
    });
  },

  signup(payload) {
    return apiFetch("/auth/signup", {
      method: "POST",
      body: JSON.stringify(payload),
      skipAuthClear: true,
    });
  },

  getMe(token) {
    return apiFetch("/auth/me", { token });
  },

  updateMe(token, payload) {
    return apiFetch("/auth/me", {
      method: "PUT",
      token,
      body: JSON.stringify(payload),
    });
  },

  getSuggestions(token) {
    return apiFetch("/suggestions", { token });
  },

  getChatHistory(token, sessionId) {
    return apiFetch(`/chat/history?session_id=${encodeURIComponent(sessionId)}`, { token });
  },

  deleteChatHistory(token, sessionId) {
    return apiFetch(`/chat/history?session_id=${encodeURIComponent(sessionId)}`, {
      method: "DELETE",
      token,
    });
  },

  getRestaurants(params) {
    const qs = new URLSearchParams();
    if (params.city) qs.set("city", params.city);
    if (params.cuisine) qs.set("cuisine", params.cuisine);
    if (params.diet) qs.set("diet", params.diet);
    if (params.open_only !== undefined) qs.set("open_only", String(params.open_only));
    if (params.q) qs.set("q", params.q);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return apiFetch(`/restaurants${suffix}`);
  },

  getRestaurantMenu(restaurantId) {
    return apiFetch(`/restaurants/${encodeURIComponent(restaurantId)}/menu`);
  },

  getCart(token) {
    return apiFetch("/cart", { token });
  },

  updateCartItem(token, itemId, quantity) {
    return apiFetch(`/cart/items/${encodeURIComponent(itemId)}`, {
      method: "PATCH",
      token,
      body: JSON.stringify({ quantity }),
    });
  },

  removeCartItem(token, itemId) {
    return apiFetch(`/cart/items/${encodeURIComponent(itemId)}`, {
      method: "DELETE",
      token,
    });
  },

  clearCart(token) {
    return apiFetch("/cart", {
      method: "DELETE",
      token,
    });
  },

  getOrders(token) {
    return apiFetch("/orders", { token });
  },

  cancelOrder(token, orderId) {
    return apiFetch(`/orders/${encodeURIComponent(orderId)}/cancel`, {
      method: "POST",
      token,
    });
  },
};

export async function streamChatMessage(token, payload, callbacks, signal) {
  let slowTimer;
  let triggeredSlow = false;
  if (onSlowRequestHandler) {
    slowTimer = window.setTimeout(() => {
      triggeredSlow = true;
      onSlowRequestHandler?.(true);
    }, 4000);
  }

  try {
    const response = await fetch(`${API_BASE_URL}/chat`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify(payload),
      signal,
    });

    if (slowTimer !== undefined) {
      window.clearTimeout(slowTimer);
      slowTimer = undefined;
    }
    if (triggeredSlow) {
      onSlowRequestHandler?.(false);
      triggeredSlow = false;
    }

    if (response.status === 401) {
      onUnauthorizedHandler?.();
      throw new ApiError(401, "Session expired. Please sign in again.");
    }

    if (!response.ok || !response.body) {
      throw new ApiError(response.status, `Chat stream failed (${response.status})`);
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buffer = "";

    const dispatchBlock = (block) => {
      const normalized = block.replace(/\r\n/g, "\n").trim();
      if (!normalized) return;

      let eventType = "message";
      const dataLines = [];
      for (const line of normalized.split("\n")) {
        if (line.startsWith("event:")) {
          eventType = line.slice(6).trim();
        } else if (line.startsWith("data:")) {
          dataLines.push(line.slice(5).trim());
        }
      }
      if (dataLines.length === 0) return;

      const parsed = JSON.parse(dataLines.join("\n"));
      switch (eventType) {
        case "session":
          callbacks.onSession?.(parsed.session_id);
          break;
        case "tool_call":
          callbacks.onToolCall?.(parsed);
          break;
        case "tool_result":
          callbacks.onToolResult?.(parsed);
          break;
        case "cart_update":
          callbacks.onCartUpdate?.(parsed.cart);
          break;
        case "preview":
          callbacks.onPreview?.(parsed.preview_data);
          break;
        case "order_update":
          callbacks.onOrderUpdate?.(parsed.order);
          break;
        case "token":
          callbacks.onToken?.(parsed.text || "");
          break;
        case "done":
          callbacks.onDone?.(parsed);
          break;
        case "error":
          callbacks.onError?.(parsed.message || "Agent encountered an error.");
          break;
      }
    };

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");

      let sepIndex = buffer.indexOf("\n\n");
      while (sepIndex !== -1) {
        const block = buffer.slice(0, sepIndex);
        buffer = buffer.slice(sepIndex + 2);
        dispatchBlock(block);
        sepIndex = buffer.indexOf("\n\n");
      }
    }

    if (buffer.trim()) {
      dispatchBlock(buffer);
    }
  } finally {
    if (slowTimer !== undefined) {
      window.clearTimeout(slowTimer);
    }
    if (triggeredSlow) {
      onSlowRequestHandler?.(false);
    }
  }
}

export function subscribeOrderEvents(orderId, token, onStatus, onError) {
  const url = `${API_BASE_URL}/orders/${encodeURIComponent(orderId)}/events?token=${encodeURIComponent(token)}`;
  const es = new EventSource(url);

  const handleStatus = (ev) => {
    try {
      const order = JSON.parse(ev.data);
      onStatus(order);
      if (order.status === "DELIVERED" || order.status === "CANCELLED") {
        es.close();
      }
    } catch {
      // ignore malformed event
    }
  };

  es.addEventListener("status", handleStatus);
  es.onerror = () => {
    onError?.();
    if (es.readyState === EventSource.CLOSED) {
      es.close();
    }
  };

  return () => {
    es.removeEventListener("status", handleStatus);
    es.close();
  };
}
