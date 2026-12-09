let token = localStorage.getItem("tradops_token") || "";
let pollHandle = null;

const loginCard = document.getElementById("loginCard");
const dashboard = document.getElementById("dashboard");
const userLabel = document.getElementById("userLabel");
const logoutBtn = document.getElementById("logoutBtn");

function authHeaders() {
  return {
    "Content-Type": "application/json",
    "Authorization": `Bearer ${token}`,
  };
}

async function initSession() {
  if (!token) {
    showLogin();
    return;
  }
  try {
    const res = await fetch("/api/auth/me", { headers: authHeaders() });
    if (!res.ok) throw new Error("Session expired");
    const user = await res.json();
    userLabel.textContent = `${user.name} (${user.user_id})`;
    logoutBtn.classList.remove("hidden");
    loginCard.classList.add("hidden");
    dashboard.classList.remove("hidden");
    await refreshAll();
    if (!pollHandle) pollHandle = setInterval(refreshMarketAndPortfolio, 3000);
  } catch {
    localStorage.removeItem("tradops_token");
    token = "";
    showLogin();
  }
}

function showLogin() {
  if (pollHandle) {
    clearInterval(pollHandle);
    pollHandle = null;
  }
  userLabel.textContent = "Not signed in";
  logoutBtn.classList.add("hidden");
  loginCard.classList.remove("hidden");
  dashboard.classList.add("hidden");
}

document.getElementById("loginForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const errEl = document.getElementById("loginError");
  errEl.textContent = "";
  const email = document.getElementById("email").value;
  const password = document.getElementById("password").value;

  const res = await fetch("/api/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
  const data = await res.json();
  if (!res.ok) {
    errEl.textContent = data.detail || "Login failed";
    return;
  }
  token = data.access_token;
  localStorage.setItem("tradops_token", token);
  await initSession();
});

logoutBtn.addEventListener("click", () => {
  localStorage.removeItem("tradops_token");
  token = "";
  showLogin();
});

document.getElementById("orderType").addEventListener("change", (e) => {
  document.getElementById("limitPriceWrap").classList.toggle("hidden", e.target.value !== "LIMIT");
});

document.getElementById("orderForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const statusEl = document.getElementById("orderStatus");
  statusEl.textContent = "Submitting order...";
  const payload = {
    symbol: document.getElementById("orderSymbol").value,
    side: document.getElementById("orderSide").value,
    quantity: Number(document.getElementById("orderQty").value),
    order_type: document.getElementById("orderType").value,
  };
  if (payload.order_type === "LIMIT") {
    payload.limit_price = Number(document.getElementById("limitPrice").value);
  }

  const res = await fetch("/api/orders", {
    method: "POST",
    headers: authHeaders(),
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!res.ok) {
    statusEl.className = "status-msg neg";
    statusEl.textContent = data.detail || "Order failed";
    return;
  }
  statusEl.className = data.status === "FILLED" ? "status-msg pos" : "status-msg neg";
  statusEl.textContent = `${data.order_id}: ${data.status}${data.reason ? ` (${data.reason})` : ` @ ₹${data.executed_price}`}`;
  await refreshAll();
});

document.getElementById("watchlistForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const symbol = document.getElementById("wlSymbol").value;
  const alertRaw = document.getElementById("wlAlert").value;
  const payload = {
    symbol,
    target_alert_price: alertRaw ? Number(alertRaw) : null,
  };
  await fetch("/api/watchlist", {
    method: "POST",
    headers: authHeaders(),
    body: JSON.stringify(payload),
  });
  document.getElementById("wlAlert").value = "";
  await fetchWatchlist();
});

document.getElementById("refreshOrdersBtn").addEventListener("click", refreshAll);

async function fetchQuotes() {
  const res = await fetch("/api/market/quotes");
  if (!res.ok) return;
  const data = await res.json();
  const tbody = document.getElementById("quotesBody");
  tbody.innerHTML = data.quotes.map((q) => {
    const cls = q.change >= 0 ? "pos" : "neg";
    const sign = q.change >= 0 ? "+" : "";
    return `
      <tr>
        <td><strong>${q.symbol}</strong></td>
        <td>${q.ltp.toFixed(2)}</td>
        <td class="${cls}">${sign}${q.change.toFixed(2)} (${sign}${q.change_pct}%)</td>
        <td><button class="btn-mini" onclick="selectSymbol('${q.symbol}')">Trade</button></td>
      </tr>
    `;
  }).join("");
}

window.selectSymbol = (sym) => {
  document.getElementById("orderSymbol").value = sym;
};

window.deleteWatchlist = async (sym) => {
  await fetch(`/api/watchlist/${sym}`, {
    method: "DELETE",
    headers: authHeaders(),
  });
  await fetchWatchlist();
};

async function fetchPortfolio() {
  const res = await fetch("/api/portfolio", { headers: authHeaders() });
  if (!res.ok) return;
  const data = await res.json();
  document.getElementById("marginVal").textContent = `₹${data.available_margin.toLocaleString("en-IN")}`;
  const pnlEl = document.getElementById("pnlVal");
  pnlEl.textContent = `₹${data.total_pnl.toLocaleString("en-IN")}`;
  pnlEl.className = data.total_pnl >= 0 ? "pos" : "neg";

  const tbody = document.getElementById("holdingsBody");
  if (!data.holdings.length) {
    tbody.innerHTML = `<tr><td colspan="5" class="muted">No open holdings yet.</td></tr>`;
    return;
  }
  tbody.innerHTML = data.holdings.map((h) => {
    const cls = h.pnl >= 0 ? "pos" : "neg";
    return `
      <tr>
        <td><strong>${h.symbol}</strong></td>
        <td>${h.quantity}</td>
        <td>${h.avg_price.toFixed(2)}</td>
        <td>${h.ltp.toFixed(2)}</td>
        <td class="${cls}">${h.pnl.toFixed(2)}</td>
      </tr>
    `;
  }).join("");
}

async function fetchOrders() {
  const res = await fetch("/api/orders", { headers: authHeaders() });
  if (!res.ok) return;
  const data = await res.json();
  const tbody = document.getElementById("ordersBody");
  if (!data.orders.length) {
    tbody.innerHTML = `<tr><td colspan="6" class="muted">No orders placed yet.</td></tr>`;
    return;
  }
  tbody.innerHTML = data.orders.map((o) => `
    <tr>
      <td>${o.order_id}</td>
      <td>${o.symbol}</td>
      <td class="${o.side === "BUY" ? "pos" : "neg"}">${o.side}</td>
      <td>${o.quantity}</td>
      <td>${o.executed_price.toFixed(2)}</td>
      <td class="${o.status === "FILLED" ? "pos" : "neg"}">${o.status}</td>
    </tr>
  `).join("");
}

async function fetchWatchlist() {
  const res = await fetch("/api/watchlist", { headers: authHeaders() });
  if (!res.ok) return;
  const data = await res.json();
  const tbody = document.getElementById("watchlistBody");
  if (!data.items.length) {
    tbody.innerHTML = `<tr><td colspan="3" class="muted">No watchlist symbols.</td></tr>`;
    return;
  }
  tbody.innerHTML = data.items.map((item) => `
    <tr>
      <td><strong>${item.symbol}</strong></td>
      <td>${item.target_alert_price ? `₹${Number(item.target_alert_price).toFixed(2)}` : "-"}</td>
      <td><button class="btn-mini" onclick="deleteWatchlist('${item.symbol}')">Remove</button></td>
    </tr>
  `).join("");
}

async function fetchAuditLogs() {
  const res = await fetch("/api/audit/logs", { headers: authHeaders() });
  if (!res.ok) return;
  const data = await res.json();
  const tbody = document.getElementById("auditBody");
  if (!data.logs.length) {
    tbody.innerHTML = `<tr><td colspan="4" class="muted">Place an order to see RMS audit entries.</td></tr>`;
    return;
  }
  tbody.innerHTML = data.logs.map((l) => `
    <tr>
      <td>${l.event_id}</td>
      <td>${l.symbol || "-"}</td>
      <td class="${l.outcome === "APPROVED" ? "pos" : "neg"}">${l.outcome}</td>
      <td class="muted">${l.details}</td>
    </tr>
  `).join("");
}

async function refreshMarketAndPortfolio() {
  await Promise.all([fetchQuotes(), fetchPortfolio()]);
}

async function refreshAll() {
  await Promise.all([fetchQuotes(), fetchPortfolio(), fetchOrders(), fetchWatchlist(), fetchAuditLogs()]);
}

initSession();
