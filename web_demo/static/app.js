const state = {
    users: [],
    history: [],
};

const $ = (id) => document.getElementById(id);

function escapeHtml(value) {
    return String(value ?? "")
        .replaceAll("&", "&amp;")
        .replaceAll("<", "&lt;")
        .replaceAll(">", "&gt;")
        .replaceAll('"', "&quot;")
        .replaceAll("'", "&#039;");
}

function showToast(message) {
    const toast = $("toast");
    toast.textContent = message;
    toast.classList.remove("hidden");
    clearTimeout(showToast._timer);
    showToast._timer = setTimeout(() => toast.classList.add("hidden"), 3200);
}

async function api(url, options = {}) {
    const response = await fetch(url, {
        headers: { "Content-Type": "application/json", ...(options.headers || {}) },
        ...options,
    });

    let data = {};
    try { data = await response.json(); } catch (_) {}

    if (!response.ok) {
        throw new Error(data.detail || data.error || `HTTP ${response.status}`);
    }
    return data;
}

function switchView(viewId) {
    document.querySelectorAll(".view").forEach(el => el.classList.remove("active"));
    document.querySelectorAll(".nav-btn").forEach(el => el.classList.remove("active"));
    $(viewId).classList.add("active");
    document.querySelector(`.nav-btn[data-view="${viewId}"]`)?.classList.add("active");

    if (viewId === "users-view") loadUsers();
    if (viewId === "history-view") loadHistory();
}

function renderUserSelects() {
    const chatSelect = $("chat-user-select");
    const historySelect = $("history-user-select");

    const userOptions = state.users.map(u =>
        `<option value="${u.id}">${escapeHtml(u.name)}${u.device_id ? ` — ${escapeHtml(u.device_id)}` : ""}</option>`
    ).join("");

    chatSelect.innerHTML = state.users.length
        ? userOptions
        : `<option value="">Chưa có user</option>`;

    historySelect.innerHTML = `<option value="">Tất cả user</option>${userOptions}`;
}

async function loadUsers() {
    try {
        const data = await api("/api/users");
        state.users = data.users || [];
        renderUserSelects();
        renderUsersTable();
    } catch (err) {
        showToast(err.message);
    }
}

function renderUsersTable() {
    const body = $("users-body");
    if (!state.users.length) {
        body.innerHTML = `<tr><td colspan="5" class="empty">Chưa có người dùng. Hãy thêm user demo đầu tiên.</td></tr>`;
        return;
    }

    body.innerHTML = state.users.map(u => `
        <tr>
            <td><strong>${escapeHtml(u.name)}</strong></td>
            <td class="mono">${escapeHtml(u.user_id)}</td>
            <td class="mono">${escapeHtml(u.device_id || "—")}</td>
            <td>${escapeHtml(u.last_active || "Chưa hoạt động")}</td>
            <td><button class="small-btn danger" onclick="removeUser(${u.id})">Xóa</button></td>
        </tr>
    `).join("");
}

async function removeUser(id) {
    if (!confirm("Xóa user này? Lịch sử của user cũng sẽ bị xóa.")) return;
    try {
        await api(`/api/users/${id}`, { method: "DELETE" });
        await loadUsers();
        showToast("Đã xóa user.");
    } catch (err) {
        showToast(err.message);
    }
}
window.removeUser = removeUser;

function addMessage(role, text, sources = []) {
    const wrap = document.createElement("div");
    wrap.className = `message ${role === "user" ? "user-message" : "bot-message"}`;

    const sourceHtml = sources?.length
        ? `<div class="sources"><strong>Nguồn:</strong>${sources.slice(0, 5).map(s => `
            <div class="source-item">• ${escapeHtml(s.file || "")}${s.dieu ? ` — ${escapeHtml(s.dieu)}` : ""}${s.khoan ? ` — ${escapeHtml(s.khoan)}` : ""}</div>
        `).join("")}</div>`
        : "";

    wrap.innerHTML = `
        <div class="avatar ${role === "user" ? "user-avatar" : "bot-avatar"}">${role === "user" ? "U" : "A"}</div>
        <div class="bubble">${escapeHtml(text)}${sourceHtml}</div>
    `;

    $("chat-messages").appendChild(wrap);
    $("chat-messages").scrollTop = $("chat-messages").scrollHeight;
    return wrap;
}

async function submitChat(event) {
    event.preventDefault();

    const select = $("chat-user-select");
    const input = $("chat-input");
    const sendBtn = $("send-btn");
    const question = input.value.trim();
    const userPk = select.value;

    if (!userPk) {
        showToast("Hãy tạo/chọn user trước.");
        return;
    }
    if (!question) return;

    addMessage("user", question);
    input.value = "";
    sendBtn.disabled = true;
    sendBtn.textContent = "Đang xử lý...";

    const loading = addMessage("bot", "Astrobot đang tìm tài liệu và tạo câu trả lời...");
    loading.querySelector(".bubble").classList.add("loading-dots");

    try {
        const data = await api("/api/chat", {
            method: "POST",
            body: JSON.stringify({ user_pk: userPk, question }),
        });
        loading.remove();
        addMessage("bot", data.answer, data.sources || []);
        await loadUsers();
    } catch (err) {
        loading.remove();
        addMessage("bot", `Có lỗi: ${err.message}`);
    } finally {
        sendBtn.disabled = false;
        sendBtn.textContent = "Gửi";
        input.focus();
    }
}

async function loadHistory() {
    try {
        const userPk = $("history-user-select").value;
        const query = userPk ? `?user_pk=${encodeURIComponent(userPk)}` : "";
        const data = await api(`/api/history${query}`);
        state.history = data.history || [];
        renderHistory();
    } catch (err) {
        showToast(err.message);
    }
}

function renderHistory() {
    const box = $("history-list");
    if (!state.history.length) {
        box.innerHTML = `<div class="card empty">Chưa có lịch sử hỏi đáp.</div>`;
        return;
    }

    box.innerHTML = state.history.map(item => `
        <article class="history-card">
            <div class="history-meta">
                <span><strong>${escapeHtml(item.user_name)}</strong>${item.device_id ? ` · ${escapeHtml(item.device_id)}` : ""}</span>
                <span>${escapeHtml(item.created_at)}</span>
            </div>
            <div class="history-q">Q: ${escapeHtml(item.question)}</div>
            <div class="history-a">A: ${escapeHtml(item.answer)}</div>
        </article>
    `).join("");
}

async function clearHistory() {
    const userPk = $("history-user-select").value;
    const label = userPk ? "user đang chọn" : "tất cả user";
    if (!confirm(`Xóa lịch sử của ${label}?`)) return;

    try {
        const query = userPk ? `?user_pk=${encodeURIComponent(userPk)}` : "";
        await api(`/api/history${query}`, { method: "DELETE" });
        await loadHistory();
        showToast("Đã xóa lịch sử.");
    } catch (err) {
        showToast(err.message);
    }
}

function openModal() {
    $("user-modal").classList.remove("hidden");
    $("user-name").focus();
}
function closeModal() {
    $("user-modal").classList.add("hidden");
    $("user-form").reset();
}

async function submitUser(event) {
    event.preventDefault();
    const name = $("user-name").value.trim();
    const deviceId = $("device-id").value.trim();

    try {
        await api("/api/users", {
            method: "POST",
            body: JSON.stringify({ name, device_id: deviceId }),
        });
        closeModal();
        await loadUsers();
        showToast("Đã thêm user.");
    } catch (err) {
        showToast(err.message);
    }
}

function wireEvents() {
    document.querySelectorAll(".nav-btn").forEach(btn => {
        btn.addEventListener("click", () => switchView(btn.dataset.view));
    });

    $("chat-form").addEventListener("submit", submitChat);
    $("chat-input").addEventListener("keydown", (event) => {
        if (event.key === "Enter" && !event.shiftKey) {
            event.preventDefault();
            $("chat-form").requestSubmit();
        }
    });

    $("open-user-modal").addEventListener("click", openModal);
    $("close-user-modal").addEventListener("click", closeModal);
    $("user-modal").addEventListener("click", (event) => {
        if (event.target === $("user-modal")) closeModal();
    });
    $("user-form").addEventListener("submit", submitUser);

    $("history-user-select").addEventListener("change", loadHistory);
    $("clear-history-btn").addEventListener("click", clearHistory);
}

async function boot() {
    wireEvents();
    await loadUsers();
}

boot();
