"use strict";

(() => {
    const panel = document.getElementById("chat-panel");
    if (!panel) return;

    const form = document.getElementById("chat-form");
    const input = document.getElementById("question");
    const send = document.getElementById("send-question");
    const messages = document.getElementById("chat-messages");
    const error = document.getElementById("chat-error");
    const heading = document.getElementById("chat-heading");
    const list = document.getElementById("conversation-list");
    const token = document.querySelector('meta[name="csrf-token"]').content;
    let conversationId = panel.dataset.conversationId ? Number(panel.dataset.conversationId) : null;
    let busy = false;

    const drawer = document.getElementById("conversation-drawer");
    const toggle = document.getElementById("conversation-toggle");
    const close = document.getElementById("drawer-close");
    const backdrop = document.getElementById("drawer-backdrop");
    const mobile = window.matchMedia("(max-width: 760px)");

    function setDrawer(open, restoreFocus = false) {
        drawer.hidden = mobile.matches && !open;
        backdrop.hidden = !mobile.matches || !open;
        toggle.setAttribute("aria-expanded", String(open));
        if (mobile.matches && open) close.focus();
        if (restoreFocus) toggle.focus();
    }

    toggle.addEventListener("click", () => setDrawer(toggle.getAttribute("aria-expanded") !== "true"));
    close.addEventListener("click", () => setDrawer(false, true));
    backdrop.addEventListener("click", () => setDrawer(false, true));
    document.addEventListener("keydown", (event) => {
        if (event.key === "Escape" && mobile.matches && !drawer.hidden) setDrawer(false, true);
    });
    mobile.addEventListener("change", () => setDrawer(false));
    setDrawer(false);

    function element(tag, className, text) {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
    }

    function scrollToLatest() {
        messages.scrollTop = messages.scrollHeight;
    }

    function bubble(kind, text) {
        const label = kind === "question" ? "Bạn" : "Emily";
        const article = element("article", `message message-${kind}`);
        article.setAttribute("aria-label", label);
        article.append(element("p", "message-label", label), element("p", "message-text", text));
        return article;
    }

    function addSources(article, sources) {
        if (!Array.isArray(sources) || sources.length === 0) return;
        const section = element("div", "message-sources");
        const items = element("ul");
        sources.forEach((source) => {
            items.append(element("li", "", typeof source === "string" ? source : JSON.stringify(source)));
        });
        section.append(element("p", "", "Căn cứ"), items);
        article.append(section);
    }

    function vietnamTime() {
        const parts = new Intl.DateTimeFormat("en-GB", {
            timeZone: "Asia/Ho_Chi_Minh", day: "2-digit", month: "2-digit", year: "numeric",
            hour: "2-digit", minute: "2-digit", hourCycle: "h23",
        }).formatToParts(new Date());
        const value = Object.fromEntries(parts.map((part) => [part.type, part.value]));
        return `${value.day}/${value.month}/${value.year} ${value.hour}:${value.minute}`;
    }

    function updateConversationList(question) {
        document.getElementById("conversation-list-empty")?.remove();
        list.querySelectorAll('[aria-current="page"]').forEach((link) => link.removeAttribute("aria-current"));
        let item = list.querySelector(`[data-conversation-id="${conversationId}"]`);
        if (!item) {
            item = element("li");
            item.dataset.conversationId = String(conversationId);
            const link = element("a");
            link.setAttribute("href", `/chat/${conversationId}`);
            const meta = element("span", "conversation-meta");
            meta.append(element("span", "source-badge", "Web"), element("time"));
            link.append(element("span", "conversation-title", Array.from(question).slice(0, 80).join("")), meta);
            item.append(link);
        }
        item.querySelector("a").setAttribute("aria-current", "page");
        item.querySelector("time").textContent = vietnamTime();
        list.prepend(item);
    }

    input.addEventListener("keydown", (event) => {
        if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
            event.preventDefault();
            if (!busy) form.requestSubmit();
        }
    });

    form.addEventListener("submit", async (event) => {
        event.preventDefault();
        if (busy) return;
        const original = input.value;
        const question = original.trim();
        error.hidden = true;
        if (!question || Array.from(question).length > 1000) {
            error.textContent = "Câu hỏi phải có từ 1 đến 1000 ký tự.";
            error.hidden = false;
            input.focus();
            return;
        }
        busy = true;
        send.disabled = true;
        input.readOnly = true;
        input.value = "";
        const empty = document.getElementById("chat-empty");
        if (empty) empty.hidden = true;
        const questionBubble = bubble("question", question);
        const answerBubble = bubble("answer", "Đang trả lời…");
        answerBubble.classList.add("message-pending");
        messages.append(questionBubble, answerBubble);
        messages.setAttribute("aria-busy", "true");
        scrollToLatest();

        try {
            const response = await fetch("/api/hoi", {
                method: "POST",
                headers: {"Content-Type": "application/json", "X-CSRF-Token": token},
                body: JSON.stringify({conversation_id: conversationId, question}),
            });
            const data = await response.json();
            if (!response.ok) {
                throw new Error(typeof data.error === "string" ? data.error : "Emily chưa trả lời được lúc này. Bạn thử lại sau nhé.");
            }
            const isNew = conversationId !== data.conversation_id;
            if (isNew) {
                // Khi rời cuộc robot, chỉ giữ lượt hỏi mới trong cuộc web.
                messages.replaceChildren(questionBubble, answerBubble);
                heading.textContent = Array.from(question).slice(0, 80).join("");
                document.getElementById("robot-notice").hidden = true;
            }
            conversationId = data.conversation_id;
            panel.dataset.conversationId = String(conversationId);
            panel.dataset.source = "web";
            answerBubble.classList.remove("message-pending");
            answerBubble.querySelector(".message-text").textContent = data.answer;
            addSources(answerBubble, data.sources);
            document.getElementById("remaining").textContent = `Còn ${data.remaining}/50 câu hôm nay`;
            updateConversationList(question);
            if (isNew) window.history.replaceState(null, "", `/chat/${conversationId}`);
        } catch (failure) {
            questionBubble.remove();
            answerBubble.remove();
            if (empty) empty.hidden = false;
            input.value = original;
            error.textContent = failure instanceof TypeError || failure instanceof SyntaxError
                ? "Không kết nối được với Emily. Bạn thử lại sau nhé."
                : failure.message;
            error.hidden = false;
        } finally {
            busy = false;
            send.disabled = false;
            input.readOnly = false;
            messages.setAttribute("aria-busy", "false");
            input.focus({preventScroll: true});
            scrollToLatest();
        }
    });

    scrollToLatest();
})();
