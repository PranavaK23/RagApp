const API_BASE = "";
const sessionId = "session-" + Math.random().toString(36).slice(2, 10);

const els = {
  fileInput: document.getElementById("fileInput"),
  uploadZone: document.getElementById("uploadZone"),
  uploadStatus: document.getElementById("uploadStatus"),
  docList: document.getElementById("docList"),
  clearAllBtn: document.getElementById("clearAllBtn"),
  newSessionBtn: document.getElementById("newSessionBtn"),
  statusDot: document.getElementById("statusDot"),
  statusText: document.getElementById("statusText"),
  chatScroll: document.getElementById("chatScroll"),
  welcome: document.getElementById("welcome"),
  composerForm: document.getElementById("composerForm"),
  queryInput: document.getElementById("queryInput"),
  sendBtn: document.getElementById("sendBtn"),
  sourceCardTemplate: document.getElementById("sourceCardTemplate"),
};

// ---------------------------------------------------------------- //
// Health check
// ---------------------------------------------------------------- //
async function checkHealth() {
  try {
    const res = await fetch(`${API_BASE}/api/health`);
    const data = await res.json();
    if (data.groq_configured) {
      els.statusDot.className = "dot ok";
      els.statusText.textContent = `${data.documents_indexed} chunks indexed`;
    } else {
      els.statusDot.className = "dot error";
      els.statusText.textContent = "GROQ_API_KEY missing";
    }
  } catch (e) {
    els.statusDot.className = "dot error";
    els.statusText.textContent = "backend unreachable";
  }
}

// ---------------------------------------------------------------- //
// Document list
// ---------------------------------------------------------------- //
async function refreshDocuments() {
  try {
    const res = await fetch(`${API_BASE}/api/documents`);
    const data = await res.json();
    renderDocList(data.documents);
    checkHealth();
  } catch (e) {
    console.error("Failed to load documents", e);
  }
}

function renderDocList(docs) {
  els.docList.innerHTML = "";
  if (!docs.length) {
    els.docList.innerHTML = `<li class="doc-empty">No holdings yet. Add a document to begin.</li>`;
    return;
  }
  docs.forEach((doc) => {
    const li = document.createElement("li");
    li.className = "doc-item";
    const ext = (doc.filename.split(".").pop() || "doc").toUpperCase();
    li.innerHTML = `
      <span class="doc-icon">${ext}</span>
      <div class="doc-meta">
        <div class="doc-name" title="${escapeHtml(doc.filename)}">${escapeHtml(doc.filename)}</div>
        <div class="doc-chunks">${doc.chunk_count} chunks</div>
      </div>
      <button class="doc-remove" data-doc-id="${doc.doc_id}" title="Remove">×</button>
    `;
    els.docList.appendChild(li);
  });

  els.docList.querySelectorAll(".doc-remove").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const docId = btn.getAttribute("data-doc-id");
      await fetch(`${API_BASE}/api/documents/${docId}`, { method: "DELETE" });
      refreshDocuments();
    });
  });
}

els.clearAllBtn.addEventListener("click", async () => {
  if (!confirm("Remove all documents from the knowledge base?")) return;
  await fetch(`${API_BASE}/api/documents`, { method: "DELETE" });
  refreshDocuments();
});

els.newSessionBtn.addEventListener("click", async () => {
  await fetch(`${API_BASE}/api/session/clear`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: sessionId }),
  });
  els.chatScroll.innerHTML = "";
  els.chatScroll.appendChild(els.welcome);
  els.welcome.style.display = "block";
});

// ---------------------------------------------------------------- //
// Upload
// ---------------------------------------------------------------- //
els.uploadZone.addEventListener("click", () => els.fileInput.click());

["dragover", "dragenter"].forEach((evt) =>
  els.uploadZone.addEventListener(evt, (e) => {
    e.preventDefault();
    els.uploadZone.classList.add("dragover");
  })
);
["dragleave", "drop"].forEach((evt) =>
  els.uploadZone.addEventListener(evt, (e) => {
    e.preventDefault();
    els.uploadZone.classList.remove("dragover");
  })
);
els.uploadZone.addEventListener("drop", (e) => {
  const files = e.dataTransfer.files;
  if (files.length) uploadFiles(files);
});

els.fileInput.addEventListener("change", () => {
  if (els.fileInput.files.length) uploadFiles(els.fileInput.files);
  els.fileInput.value = "";
});

async function uploadFiles(fileList) {
  for (const file of fileList) {
    setUploadStatus(`Accessioning “${file.name}”…`, "");
    const formData = new FormData();
    formData.append("file", file);
    try {
      const res = await fetch(`${API_BASE}/api/upload`, { method: "POST", body: formData });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Upload failed");
      setUploadStatus(`✓ ${file.name} — ${data.chunks_added} chunks added`, "success");
    } catch (e) {
      setUploadStatus(`✗ ${file.name}: ${e.message}`, "error");
    }
  }
  refreshDocuments();
}

function setUploadStatus(text, cls) {
  els.uploadStatus.textContent = text;
  els.uploadStatus.className = "upload-status " + cls;
}

// ---------------------------------------------------------------- //
// Chat
// ---------------------------------------------------------------- //
els.queryInput.addEventListener("input", () => {
  els.queryInput.style.height = "auto";
  els.queryInput.style.height = Math.min(els.queryInput.scrollHeight, 160) + "px";
});

els.queryInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    els.composerForm.requestSubmit();
  }
});

els.composerForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const query = els.queryInput.value.trim();
  if (!query) return;

  els.welcome.style.display = "none";
  els.queryInput.value = "";
  els.queryInput.style.height = "auto";
  els.sendBtn.disabled = true;

  appendUserTurn(query);
  const answerEl = appendLoadingTurn();

  try {
    await streamAnswer(query, answerEl);
  } catch (err) {
    answerEl.innerHTML = `<p class="turn-answer">⚠ ${escapeHtml(err.message)}</p>`;
  } finally {
    els.sendBtn.disabled = false;
    els.chatScroll.scrollTop = els.chatScroll.scrollHeight;
  }
});

function appendUserTurn(query) {
  const div = document.createElement("div");
  div.className = "turn";
  div.innerHTML = `<div class="turn-user">${escapeHtml(query)}</div>`;
  els.chatScroll.appendChild(div);
  els.chatScroll.scrollTop = els.chatScroll.scrollHeight;
}

function appendLoadingTurn() {
  const div = document.createElement("div");
  div.className = "turn";
  div.innerHTML = `
    <div class="loading-turn">
      <span>Searching the stacks</span>
      <span class="loading-dots"><span>.</span><span>.</span><span>.</span></span>
    </div>`;
  els.chatScroll.appendChild(div);
  els.chatScroll.scrollTop = els.chatScroll.scrollHeight;
  return div;
}

async function streamAnswer(query, container) {
  const res = await fetch(`${API_BASE}/api/query/stream`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ query, session_id: sessionId, top_k: 4 }),
  });

  if (!res.ok || !res.body) {
    const data = await res.json().catch(() => ({}));
    throw new Error(data.detail || "Request failed");
  }

  container.innerHTML = `<p class="turn-answer"></p><div class="sources-panel"></div>`;
  const answerP = container.querySelector(".turn-answer");
  const sourcesPanel = container.querySelector(".sources-panel");

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let fullText = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    const lines = buffer.split("\n\n");
    buffer = lines.pop(); // keep incomplete chunk

    for (const line of lines) {
      if (!line.startsWith("data: ")) continue;
      const payload = JSON.parse(line.slice(6));

      if (payload.type === "sources") {
        renderSources(sourcesPanel, payload.data);
      } else if (payload.type === "token") {
        fullText += payload.data;
        answerP.textContent = fullText;
      } else if (payload.type === "error") {
        throw new Error(payload.data);
      }
      els.chatScroll.scrollTop = els.chatScroll.scrollHeight;
    }
  }
}

function renderSources(panelEl, sources) {
  if (!sources || !sources.length) {
    panelEl.innerHTML = `<p class="no-sources-note">No matching passages were found in the knowledge base — answered from general knowledge.</p>`;
    return;
  }

  panelEl.innerHTML = `<div class="sources-label">Cited from the stacks</div><div class="index-cards"></div>`;
  const grid = panelEl.querySelector(".index-cards");

  sources.forEach((src, i) => {
    const card = els.sourceCardTemplate.content.cloneNode(true);
    card.querySelector(".call-number").textContent = `SRC ${i + 1} · ¶${src.chunk_index}`;
    card.querySelector(".similarity").textContent = `${Math.round(src.similarity * 100)}% match`;
    card.querySelector(".card-source-name").textContent = src.source;
    card.querySelector(".card-snippet").textContent = src.text.slice(0, 220).replace(/\s+/g, " ");
    grid.appendChild(card);
  });
}

function escapeHtml(str) {
  const div = document.createElement("div");
  div.textContent = str;
  return div.innerHTML;
}

// ---------------------------------------------------------------- //
// Init
// ---------------------------------------------------------------- //
checkHealth();
refreshDocuments();
