(() => {
    const page = document.body;
    const form = document.getElementById("chat-form");
    const messageInput = document.getElementById("message-input");
    const messages = document.getElementById("messages");
    const historyList = document.getElementById("history");
    const newChatButton = document.getElementById("new-chat");
    const welcome = document.getElementById("welcome");
    const topbarTitle = document.getElementById("topbar-title");
    const sidebar = document.getElementById("sidebar");
    const sidebarToggle = document.getElementById("sidebar-toggle");
    const mobileMenu = document.getElementById("mobile-menu");

    const fileInput = document.getElementById("file-input");
    const attachButton = document.getElementById("attach-btn");
    const chips = document.getElementById("chips");
    const searchBox = document.getElementById("search-checkbox");
    const maxFiles = 5;

    const deleteDialog = document.getElementById("delete-dialog");
    const deleteForm = document.getElementById("delete-form");
    const deleteTitle = document.getElementById("delete-title");
    const deleteCancel = document.getElementById("delete-cancel");
    const editDialog = document.getElementById("edit-dialog");
    const editForm = document.getElementById("edit-form");
    const editText = document.getElementById("edit-text");
    const editError = document.getElementById("edit-error");
    const editCancel = document.getElementById("edit-cancel");
    const editSave = document.getElementById("edit-save");

    const messagesUrl = (id) => page.dataset.messagesUrlTemplate.replace("/0/", `/${id}/`);
    const deleteUrl = (id) => page.dataset.deleteUrlTemplate.replace("/0/", `/${id}/`);
    const regenerateUrl = (id) => page.dataset.regenerateUrlTemplate.replace("/0/", `/${id}/`);
    const editUrl = (id) => page.dataset.editUrlTemplate.replace("/0/", `/${id}/`);
    const csrfToken = () => form.querySelector("[name=csrfmiddlewaretoken]").value;

    let pendingFiles = [];
    let chatId = null;
    let editingId = null;
    let busy = false;

    if (window.matchMedia("(min-width: 761px)").matches && localStorage.getItem("lumen-sidebar-collapsed") === "true") {
        sidebar.classList.add("is-collapsed");
        sidebarToggle.setAttribute("aria-expanded", "false");
        sidebarToggle.setAttribute("aria-label", "Expand sidebar");
    }

    async function apiFetch(url, options = {}) {
        const response = await fetch(url, options);
        if (response.status === 401) {
            window.location.href = page.dataset.loginUrl;
            return new Promise(() => {});
        }
        return response;
    }

    function withSearch(data) {
        if (searchBox.checked) data.append("search", "on");
        return data;
    }

    function setWelcomeVisible(visible) {
        welcome.classList.toggle("is-hidden", !visible);
        topbarTitle.textContent = chatId ? getActiveTitle() : "New conversation";
    }

    function getActiveTitle() {
        const active = historyList.querySelector(`.history-row[data-chat-id="${chatId}"] .history-title`);
        return active ? active.textContent : "Conversation";
    }

    function addMessage(text, role, id, attachments = [], pendingNames = []) {
        const message = document.createElement("article");
        message.className = `message ${role}`;
        if (id) message.dataset.messageId = id;

        const content = document.createElement("div");
        content.className = "message-content";
        if (role === "ai") {
            content.appendChild(renderMarkdown(text));
        } else {
            content.textContent = text;
        }
        message.appendChild(content);

        if (attachments.length) {
            const attachmentList = document.createElement("div");
            attachmentList.className = "attachments";
            attachments.forEach((attachment) => {
                if (attachment.mime_type.startsWith("image/")) {
                    const image = document.createElement("img");
                    image.src = attachment.url;
                    image.alt = attachment.name;
                    attachmentList.appendChild(image);
                } else {
                    const link = document.createElement("a");
                    link.href = attachment.url;
                    link.target = "_blank";
                    link.rel = "noopener noreferrer";
                    link.textContent = `↗ ${attachment.name}`;
                    attachmentList.appendChild(link);
                }
            });
            message.appendChild(attachmentList);
        }

        if (pendingNames.length) {
            const attachmentList = document.createElement("div");
            attachmentList.className = "attachments pending-attachments";
            pendingNames.forEach((name) => {
                const item = document.createElement("span");
                item.className = "pending-attachment";
                item.textContent = `▤ ${name}`;
                attachmentList.appendChild(item);
            });
            message.appendChild(attachmentList);
        }

        if (id && role !== "error") {
            const actions = document.createElement("div");
            actions.className = "message-actions";
            if (role === "ai") {
                actions.appendChild(makeActionButton("↻ Regenerate", "regenerate-message"));
            } else if (role === "user") {
                actions.appendChild(makeActionButton("✎ Edit", "edit-message"));
            }
            message.appendChild(actions);
        }

        messages.appendChild(message);
        message.scrollIntoView({ behavior: "smooth", block: "nearest" });
        return message;
    }

    function makeActionButton(label, action) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "message-action";
        button.dataset.action = action;
        button.textContent = label;
        return button;
    }

    function renderMarkdown(markdown) {
        const root = document.createElement("div");
        root.className = "markdown-body";
        const lines = String(markdown || "").replace(/\r\n?/g, "\n").split("\n");
        renderBlocks(lines, root);
        return root;
    }

    function renderBlocks(lines, parent) {
        let index = 0;

        while (index < lines.length) {
            const line = lines[index];
            if (!line.trim()) {
                index += 1;
                continue;
            }

            const fence = line.match(/^\s*```\s*([\w+-]*)\s*$/);
            if (fence) {
                const codeLines = [];
                index += 1;
                while (index < lines.length && !/^\s*```\s*$/.test(lines[index])) {
                    codeLines.push(lines[index]);
                    index += 1;
                }
                if (index < lines.length) index += 1;
                const pre = document.createElement("pre");
                const code = document.createElement("code");
                if (fence[1]) code.className = `language-${fence[1]}`;
                code.textContent = codeLines.join("\n");
                pre.appendChild(code);
                parent.appendChild(pre);
                continue;
            }

            const heading = line.match(/^\s*(#{1,6})\s+(.+?)\s*#*\s*$/);
            if (heading) {
                const element = document.createElement(`h${heading[1].length}`);
                appendInlineMarkdown(element, heading[2]);
                parent.appendChild(element);
                index += 1;
                continue;
            }

            if (/^\s*(---+|___+|\*\*\*+)\s*$/.test(line)) {
                parent.appendChild(document.createElement("hr"));
                index += 1;
                continue;
            }

            if (/^\s*>/.test(line)) {
                const quoteLines = [];
                while (index < lines.length && /^\s*>/.test(lines[index])) {
                    quoteLines.push(lines[index].replace(/^\s*>\s?/, ""));
                    index += 1;
                }
                const quote = document.createElement("blockquote");
                renderBlocks(quoteLines, quote);
                parent.appendChild(quote);
                continue;
            }

            if (index + 1 < lines.length && line.includes("|") && /^\s*\|?\s*:?-{3,}/.test(lines[index + 1])) {
                const tableLines = [line, lines[index + 1]];
                index += 2;
                while (index < lines.length && lines[index].includes("|") && lines[index].trim()) {
                    tableLines.push(lines[index]);
                    index += 1;
                }
                parent.appendChild(renderTable(tableLines));
                continue;
            }

            const itemStart = line.match(/^\s{0,3}([-+*]|\d+[.)])\s+(.+)$/);
            if (itemStart) {
                const ordered = /^\d/.test(itemStart[1]);
                const list = document.createElement(ordered ? "ol" : "ul");
                while (index < lines.length) {
                    const itemMatch = lines[index].match(/^\s{0,3}([-+*]|\d+[.)])\s+(.+)$/);
                    if (!itemMatch || /^\d/.test(itemMatch[1]) !== ordered) break;
                    const item = document.createElement("li");
                    const task = itemMatch[2].match(/^\[([ xX])\]\s+(.*)$/);
                    if (task) {
                        const checkbox = document.createElement("input");
                        checkbox.type = "checkbox";
                        checkbox.checked = task[1].toLowerCase() === "x";
                        checkbox.disabled = true;
                        item.appendChild(checkbox);
                        appendInlineMarkdown(item, task[2]);
                    } else {
                        appendInlineMarkdown(item, itemMatch[2]);
                    }
                    list.appendChild(item);
                    index += 1;
                }
                parent.appendChild(list);
                continue;
            }

            const paragraphLines = [line];
            index += 1;
            while (index < lines.length && lines[index].trim() && !startsBlock(lines, index)) {
                paragraphLines.push(lines[index]);
                index += 1;
            }
            const paragraph = document.createElement("p");
            paragraphLines.forEach((paragraphLine, lineIndex) => {
                if (lineIndex) paragraph.appendChild(document.createElement("br"));
                appendInlineMarkdown(paragraph, paragraphLine);
            });
            parent.appendChild(paragraph);
        }
    }

    function startsBlock(lines, index) {
        const startsTable = index + 1 < lines.length
            && lines[index].includes("|")
            && /^\s*\|?\s*:?-{3,}/.test(lines[index + 1]);
        return startsTable
            || /^\s*```/.test(lines[index])
            || /^\s*(#{1,6})\s+/.test(lines[index])
            || /^\s*>/.test(lines[index])
            || /^\s{0,3}([-+*]|\d+[.)])\s+/.test(lines[index])
            || /^\s*(---+|___+|\*\*\*+)\s*$/.test(lines[index]);
    }

    function renderTable(lines) {
        const table = document.createElement("table");
        const rows = lines.map(splitTableRow);
        const head = document.createElement("thead");
        const headRow = document.createElement("tr");
        rows[0].forEach((cell) => {
            const th = document.createElement("th");
            appendInlineMarkdown(th, cell);
            headRow.appendChild(th);
        });
        head.appendChild(headRow);
        table.appendChild(head);

        const body = document.createElement("tbody");
        rows.slice(2).forEach((row) => {
            const tr = document.createElement("tr");
            rows[0].forEach((_, cellIndex) => {
                const td = document.createElement("td");
                appendInlineMarkdown(td, row[cellIndex] || "");
                tr.appendChild(td);
            });
            body.appendChild(tr);
        });
        table.appendChild(body);
        return table;
    }

    function splitTableRow(line) {
        return line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((cell) => cell.trim());
    }

    function appendInlineMarkdown(parent, source) {
        const pattern = /(`[^`]+`|\*\*[^*]+\*\*|__[^_]+__|~~[^~]+~~|\*[^*\n]+\*|_[^_\n]+_|\[[^\]]+\]\([^\s)]+(?:\s+"[^"]*")?\))/g;
        let cursor = 0;
        let match;

        while ((match = pattern.exec(source)) !== null) {
            if (match.index > cursor) parent.appendChild(document.createTextNode(source.slice(cursor, match.index)));
            const token = match[0];
            let element;

            if (token.startsWith("`")) {
                element = document.createElement("code");
                element.textContent = token.slice(1, -1);
            } else if (token.startsWith("**") || token.startsWith("__")) {
                element = document.createElement("strong");
                appendInlineMarkdown(element, token.slice(2, -2));
            } else if (token.startsWith("~~")) {
                element = document.createElement("del");
                appendInlineMarkdown(element, token.slice(2, -2));
            } else if (token.startsWith("*") || token.startsWith("_")) {
                element = document.createElement("em");
                appendInlineMarkdown(element, token.slice(1, -1));
            } else {
                const link = token.match(/^\[([^\]]+)\]\(([^\s)]+)(?:\s+"[^"]*")?\)$/);
                const safeUrl = link && /^(https?:|mailto:)/i.test(link[2]);
                if (!safeUrl) {
                    parent.appendChild(document.createTextNode(token));
                    cursor = pattern.lastIndex;
                    continue;
                }
                element = document.createElement("a");
                element.href = link[2];
                element.target = "_blank";
                element.rel = "noopener noreferrer";
                appendInlineMarkdown(element, link[1]);
            }

            parent.appendChild(element);
            cursor = pattern.lastIndex;
        }

        if (cursor < source.length) parent.appendChild(document.createTextNode(source.slice(cursor)));
    }

    function setActive(id) {
        historyList.querySelectorAll(".history-row").forEach((row) => {
            row.classList.toggle("active", id !== null && Number(row.dataset.chatId) === Number(id));
        });
        topbarTitle.textContent = id ? getActiveTitle() : "New conversation";
    }

    function addHistoryItem(id, title) {
        document.getElementById("empty-history")?.remove();
        const row = document.createElement("div");
        row.className = "history-row active";
        row.dataset.chatId = id;

        const titleButton = document.createElement("button");
        titleButton.type = "button";
        titleButton.className = "history-item";
        titleButton.dataset.chatId = id;
        titleButton.title = title;

        const icon = document.createElement("span");
        icon.className = "history-icon";
        icon.setAttribute("aria-hidden", "true");
        icon.textContent = "◌";

        const titleText = document.createElement("span");
        titleText.className = "history-title";
        titleText.textContent = title;
        titleButton.append(icon, titleText);

        const deleteButton = document.createElement("button");
        deleteButton.type = "button";
        deleteButton.className = "delete-btn";
        deleteButton.title = "Delete chat";
        deleteButton.setAttribute("aria-label", `Delete ${title}`);
        deleteButton.textContent = "•••";

        row.append(titleButton, deleteButton);
        historyList.prepend(row);
    }

    async function loadChat(id) {
        try {
            const response = await apiFetch(messagesUrl(id));
            if (!response.ok) {
                addMessage(`Could not load this chat (${response.status}).`, "error");
                return;
            }

            const data = await response.json();
            chatId = id;
            messages.replaceChildren();
            data.messages.forEach((message) => {
                addMessage(message.content, message.role === "user" ? "user" : "ai", message.id, message.attachments);
            });
            setActive(id);
            setWelcomeVisible(data.messages.length === 0);
        } catch (error) {
            console.error(error);
            addMessage("Could not reach the server.", "error");
        }
    }

    function openDeleteDialog(id, title) {
        deleteForm.action = deleteUrl(id);
        deleteTitle.textContent = title;
        deleteDialog.showModal();
    }

    async function handleRegenerate(button) {
        const messageId = button.closest(".message").dataset.messageId;
        busy = true;
        button.disabled = true;
        button.textContent = "Regenerating…";

        try {
            const data = withSearch(new FormData());
            const response = await apiFetch(regenerateUrl(messageId), {
                method: "POST",
                headers: { "X-CSRFToken": csrfToken() },
                body: data,
            });
            if (!response.ok) {
                const error = await response.json().catch(() => ({}));
                addMessage(error.error || `Regenerate failed (${response.status}).`, "error");
                return;
            }
            await loadChat(chatId);
        } catch (error) {
            console.error(error);
            addMessage("Could not reach the server.", "error");
        } finally {
            busy = false;
        }
    }

    function renderChips() {
        chips.replaceChildren();
        pendingFiles.forEach((file, index) => {
            const chip = document.createElement("span");
            chip.className = "file-chip";

            const name = document.createElement("span");
            name.className = "file-chip-name";
            name.textContent = file.name;

            const remove = document.createElement("button");
            remove.type = "button";
            remove.dataset.index = index;
            remove.setAttribute("aria-label", `Remove ${file.name}`);
            remove.textContent = "×";
            chip.append(name, remove);
            chips.appendChild(chip);
        });
    }

    historyList.addEventListener("click", (event) => {
        if (busy) return;
        const deleteButton = event.target.closest(".delete-btn");
        if (deleteButton) {
            const row = deleteButton.closest(".history-row");
            openDeleteDialog(row.dataset.chatId, row.querySelector(".history-title").textContent);
            return;
        }
        const titleButton = event.target.closest(".history-item");
        if (titleButton) {
            loadChat(Number(titleButton.dataset.chatId));
            sidebar.classList.remove("is-open");
            mobileMenu.setAttribute("aria-expanded", "false");
        }
    });

    deleteCancel.addEventListener("click", () => deleteDialog.close());
    deleteDialog.addEventListener("click", (event) => {
        if (event.target === deleteDialog) deleteDialog.close();
    });

    newChatButton.addEventListener("click", () => {
        if (busy) return;
        chatId = null;
        messages.replaceChildren();
        setActive(null);
        setWelcomeVisible(true);
        messageInput.focus();
        sidebar.classList.remove("is-open");
        mobileMenu.setAttribute("aria-expanded", "false");
    });

    sidebarToggle.addEventListener("click", () => {
        if (window.matchMedia("(max-width: 760px)").matches) {
            sidebar.classList.remove("is-open");
            mobileMenu.setAttribute("aria-expanded", "false");
            return;
        }

        const isCollapsed = sidebar.classList.toggle("is-collapsed");
        localStorage.setItem("lumen-sidebar-collapsed", String(isCollapsed));
        sidebarToggle.setAttribute("aria-expanded", String(!isCollapsed));
        sidebarToggle.setAttribute("aria-label", isCollapsed ? "Expand sidebar" : "Collapse sidebar");
    });

    mobileMenu.addEventListener("click", () => {
        const isOpen = sidebar.classList.toggle("is-open");
        mobileMenu.setAttribute("aria-expanded", String(isOpen));
        mobileMenu.setAttribute("aria-label", isOpen ? "Close chat navigation" : "Open chat navigation");
    });

    messages.addEventListener("click", (event) => {
        const button = event.target.closest("[data-action]");
        if (!button || busy || !chatId) return;
        if (button.dataset.action === "regenerate-message") handleRegenerate(button);
        if (button.dataset.action === "edit-message") {
            const message = button.closest(".message");
            editingId = message.dataset.messageId;
            editText.value = message.querySelector(".message-content").textContent;
            editError.hidden = true;
            editDialog.showModal();
            editText.focus();
        }
    });

    editCancel.addEventListener("click", () => editDialog.close());
    editDialog.addEventListener("click", (event) => {
        if (event.target === editDialog) editDialog.close();
    });

    editForm.addEventListener("submit", async (event) => {
        event.preventDefault();
        if (busy) return;
        const newText = editText.value.trim();
        if (!newText) {
            editError.textContent = "Message cannot be empty.";
            editError.hidden = false;
            editText.focus();
            return;
        }

        busy = true;
        editSave.disabled = true;
        editSave.textContent = "Saving…";
        editError.hidden = true;
        const data = withSearch(new FormData());
        data.append("message", newText);

        try {
            const response = await apiFetch(editUrl(editingId), {
                method: "POST",
                headers: { "X-CSRFToken": csrfToken() },
                body: data,
            });
            if (!response.ok) {
                const error = await response.json().catch(() => ({}));
                editError.textContent = error.error || `Edit failed (${response.status}).`;
                editError.hidden = false;
                return;
            }
            editDialog.close();
            await loadChat(chatId);
        } catch (error) {
            console.error(error);
            editError.textContent = "Could not reach the server.";
            editError.hidden = false;
        } finally {
            busy = false;
            editSave.disabled = false;
            editSave.textContent = "Save and resend";
        }
    });

    form.addEventListener("submit", async (event) => {
        event.preventDefault();
        if (busy) return;

        const userText = messageInput.value.trim();
        if (!userText && pendingFiles.length === 0) return;

        const sentFiles = [...pendingFiles];
        const data = withSearch(new FormData(form));
        if (chatId) data.append("chat_id", chatId);
        sentFiles.forEach((file) => data.append("files", file));

        const optimisticText = userText || "";
        const optimisticMessage = addMessage(optimisticText, "user", null, [], sentFiles.map((file) => file.name));
        pendingFiles = [];
        renderChips();
        setWelcomeVisible(false);
        messageInput.value = "";
        resizeMessageInput();
        busy = true;

        try {
            const response = await apiFetch(form.action, { method: "POST", body: data });
            if (!response.ok) {
                const error = await response.json().catch(() => ({}));
                optimisticMessage.remove();
                addMessage(error.error || `Server error (${response.status}).`, "error");
                pendingFiles = sentFiles;
                renderChips();
                messageInput.value = userText;
                resizeMessageInput();
                return;
            }

            const result = await response.json();
            pendingFiles = [];
            renderChips();
            if (!chatId) addHistoryItem(result.chat_id, result.title);
            chatId = result.chat_id;
            await loadChat(chatId);
        } catch (error) {
            console.error(error);
            optimisticMessage.remove();
            addMessage("Could not reach the server.", "error");
            pendingFiles = sentFiles;
            renderChips();
            messageInput.value = userText;
            resizeMessageInput();
        } finally {
            busy = false;
            messageInput.focus();
        }
    });

    function resizeMessageInput() {
        messageInput.style.height = "auto";
        messageInput.style.height = `${Math.min(messageInput.scrollHeight, 180)}px`;
    }

    messageInput.addEventListener("input", resizeMessageInput);
    messageInput.addEventListener("keydown", (event) => {
        if (event.key === "Enter" && !event.shiftKey) {
            event.preventDefault();
            form.requestSubmit();
        }
    });

    attachButton.addEventListener("click", () => fileInput.click());
    fileInput.addEventListener("change", () => {
        pendingFiles = pendingFiles.concat(Array.from(fileInput.files)).slice(0, maxFiles);
        fileInput.value = "";
        renderChips();
    });

    chips.addEventListener("click", (event) => {
        const removeButton = event.target.closest("button[data-index]");
        if (!removeButton) return;
        pendingFiles.splice(Number(removeButton.dataset.index), 1);
        renderChips();
    });

    searchBox.addEventListener("change", () => {
        searchBox.closest(".search-option").classList.toggle("is-active", searchBox.checked);
    });

    document.addEventListener("keydown", (event) => {
        if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
            event.preventDefault();
            newChatButton.click();
        }
        if (event.key === "Escape") {
            sidebar.classList.remove("is-open");
            mobileMenu.setAttribute("aria-expanded", "false");
        }
    });

    searchBox.closest(".search-option").classList.toggle("is-active", searchBox.checked);
    setWelcomeVisible(true);
})();
