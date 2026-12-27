/**
 * DocVault AI client-side runtime:
 * - POST /chat/stream/ SSE parser
 * - Safe DOM-based markdown + clickable citation pill renderer (no raw innerHTML)
 * - Accessible slide-out citation <dialog> drawer with top-layer exit fallback
 * - HTMX feedback & interactive prompt selection
 */

(function () {
  'use strict';

  let supportsDisplayTransition;
  function canTransitionDisplay() {
    if (supportsDisplayTransition !== undefined) return supportsDisplayTransition;
    if (!window.CSS || !window.CSS.supports || !window.CSS.supports('transition-behavior', 'allow-discrete') || !document.body) {
      supportsDisplayTransition = false;
      return false;
    }
    const probe = document.createElement('div');
    probe.style.cssText = 'transition: display 1s allow-discrete !important; display: block;';
    document.body.appendChild(probe);
    getComputedStyle(probe).display;
    probe.style.display = 'none';
    supportsDisplayTransition = getComputedStyle(probe).display === 'block';
    probe.remove();
    return supportsDisplayTransition;
  }

  function supportsTopLayerExit() {
    return Boolean(window.CSS && window.CSS.supports && window.CSS.supports('overlay', 'auto') && canTransitionDisplay());
  }

  async function closeDrawerSafely(dialog) {
    if (!dialog || !dialog.open) return;
    if (!supportsTopLayerExit()) {
      dialog.setAttribute('data-closing', '');
      const animations = dialog.getAnimations ? dialog.getAnimations({ subtree: true }) : [];
      if (animations.length > 0) {
        await Promise.race([
          Promise.allSettled(animations.map((a) => a.finished)),
          new Promise((resolve) => setTimeout(resolve, 600)),
        ]);
      }
      if (!dialog.hasAttribute('data-closing')) return;
      dialog.removeAttribute('data-closing');
    }
    dialog.close();
  }

  function getCsrfToken() {
    const input = document.querySelector('input[name="csrfmiddlewaretoken"]');
    if (input && input.value) return input.value;
    const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return match ? decodeURIComponent(match[1]) : '';
  }

  function initCitationDrawer() {
    const drawer = document.getElementById('citation-drawer');
    if (!drawer) return null;

    const closeBtn = document.getElementById('drawer-close-btn');
    const titleEl = document.getElementById('drawer-doc-title');
    const metaEl = document.getElementById('drawer-meta');
    const deptsEl = document.getElementById('drawer-depts');
    const contentEl = document.getElementById('drawer-chunk-content');

    if (closeBtn) {
      closeBtn.addEventListener('click', () => closeDrawerSafely(drawer));
    }

    drawer.addEventListener('cancel', (event) => {
      if (event.cancelable) {
        event.preventDefault();
        closeDrawerSafely(drawer);
      }
    });

    // Fallback light-dismiss when closedby="any" is unsupported
    if (!('closedBy' in HTMLDialogElement.prototype)) {
      let pressedOutside = false;
      const isOutside = (e) => {
        const rect = drawer.getBoundingClientRect();
        return e.clientX < rect.left || e.clientX > rect.right || e.clientY < rect.top || e.clientY > rect.bottom;
      };
      drawer.addEventListener('pointerdown', (e) => { pressedOutside = isOutside(e); });
      drawer.addEventListener('pointerup', (e) => {
        if (pressedOutside && isOutside(e)) closeDrawerSafely(drawer);
      });
    }

    async function openWithCitation(citation) {
      if (!citation) return;
      titleEl.textContent = citation.document_title || 'Document Source';
      contentEl.textContent = citation.content || 'Loading chunk...';

      deptsEl.replaceChildren();
      (citation.departments || []).forEach((dept) => {
        const badge = document.createElement('span');
        badge.className = 'badge badge-dept';
        badge.textContent = dept;
        deptsEl.appendChild(badge);
      });

      metaEl.replaceChildren();
      const rows = [
        ['Page Reference', `Page ${citation.page_number} (Chunk #${citation.chunk_index})`],
        ['RRF Fusion Score', citation.rrf_score !== undefined ? String(citation.rrf_score) : 'N/A'],
        ['Dense Vector Rank', citation.dense_rank ? `#${citation.dense_rank} (sim ${citation.dense_score ?? '—'})` : 'Not in top-20'],
        ['Sparse FTS Rank', citation.sparse_rank ? `#${citation.sparse_rank} (rank ${citation.sparse_score ?? '—'})` : 'Not in top-20'],
      ];
      rows.forEach(([label, val]) => {
        const dt = document.createElement('dt');
        dt.textContent = label;
        const dd = document.createElement('dd');
        dd.textContent = val;
        metaEl.append(dt, dd);
      });

      drawer.showModal();

      // Always verify authoritative RBAC chunk endpoint when chunk_id is present
      if (citation.chunk_id) {
        try {
          const resp = await fetch(`/chat/chunks/${encodeURIComponent(citation.chunk_id)}/`, {
            headers: { Accept: 'application/json' },
          });
          if (resp.ok) {
            const fresh = await resp.json();
            contentEl.textContent = fresh.content;
            titleEl.textContent = fresh.document_title;
          }
        } catch (_) {
          // Keep streamed citation payload already shown
        }
      }
    }

    return { openWithCitation };
  }

  /**
   * Build safe DOM elements for text containing inline citations like [Doc Title, p. 2]
   * and **bold** spans without ever passing untrusted strings to innerHTML.
   */
  function appendFormattedLine(parent, lineText, citationsByKey, onCitationClick) {
    const citationRegex = /\[([^\]\n]+?),\s*p\.\s*(\d+)\]/g;
    let lastIdx = 0;
    let match;

    while ((match = citationRegex.exec(lineText)) !== null) {
      if (match.index > lastIdx) {
        appendInlineText(parent, lineText.slice(lastIdx, match.index));
      }
      const docTitle = match[1].trim();
      const pageNum = parseInt(match[2], 10);
      const exactKey = `${docTitle.toLowerCase()}::${pageNum}`;
      const citation = citationsByKey.get(exactKey) || findClosestCitation(citationsByKey, docTitle, pageNum);

      if (citation) {
        const pill = document.createElement('button');
        pill.type = 'button';
        pill.className = 'citation-pill';
        pill.textContent = `${docTitle}, p. ${pageNum}`;
        pill.addEventListener('click', () => onCitationClick(citation));
        parent.appendChild(pill);
      } else {
        parent.appendChild(document.createTextNode(match[0]));
      }
      lastIdx = citationRegex.lastIndex;
    }

    if (lastIdx < lineText.length) {
      appendInlineText(parent, lineText.slice(lastIdx));
    }
  }

  function appendInlineText(parent, text) {
    const boldRegex = /\*\*([^*\n]+)\*\*/g;
    let lastIdx = 0;
    let match;
    while ((match = boldRegex.exec(text)) !== null) {
      if (match.index > lastIdx) {
        parent.appendChild(document.createTextNode(text.slice(lastIdx, match.index)));
      }
      const strong = document.createElement('strong');
      strong.textContent = match[1];
      parent.appendChild(strong);
      lastIdx = boldRegex.lastIndex;
    }
    if (lastIdx < text.length) {
      parent.appendChild(document.createTextNode(text.slice(lastIdx)));
    }
  }

  function findClosestCitation(citationsByKey, docTitle, pageNum) {
    const lowerTitle = docTitle.toLowerCase();
    for (const [key, item] of citationsByKey.entries()) {
      const [itemTitle, itemPage] = key.split('::');
      if (Number(itemPage) === pageNum && (itemTitle.includes(lowerTitle) || lowerTitle.includes(itemTitle))) {
        return item;
      }
    }
    return null;
  }

  function renderAnswerDOM(container, text, citations, onCitationClick) {
    const citationsByKey = new Map();
    (citations || []).forEach((c) => {
      const key = `${(c.document_title || '').toLowerCase()}::${c.page_number}`;
      if (!citationsByKey.has(key)) citationsByKey.set(key, c);
    });

    const frag = document.createDocumentFragment();
    const lines = text.split('\n');
    let activeList = null;

    lines.forEach((rawLine) => {
      const trimmed = rawLine.trim();
      if (!trimmed) {
        activeList = null;
        return;
      }
      if (trimmed.startsWith('- ') || trimmed.startsWith('* ')) {
        if (!activeList) {
          activeList = document.createElement('ul');
          frag.appendChild(activeList);
        }
        const li = document.createElement('li');
        appendFormattedLine(li, trimmed.slice(2), citationsByKey, onCitationClick);
        activeList.appendChild(li);
      } else {
        activeList = null;
        const p = document.createElement('p');
        appendFormattedLine(p, trimmed, citationsByKey, onCitationClick);
        frag.appendChild(p);
      }
    });

    container.replaceChildren(frag);
  }

  function initChatWorkspace() {
    const form = document.getElementById('rag-chat-form');
    if (!form) return;

    const drawerCtrl = initCitationDrawer();
    const input = document.getElementById('rag-query-input');
    const submitBtn = document.getElementById('rag-submit-btn');
    const statusLive = document.getElementById('chat-status-live');
    const answerCard = document.getElementById('answer-card');
    const answerBody = document.getElementById('answer-body');
    const metaBar = document.getElementById('stream-meta-bar');
    const metricsText = document.getElementById('stream-metrics-text');
    const feedbackSlot = document.getElementById('feedback-slot');
    const sourcesSection = document.getElementById('retrieved-sources-section');
    const sourcesList = document.getElementById('retrieved-sources-list');
    const errorBox = document.getElementById('chat-error-box');

    document.querySelectorAll('.prompt-chip').forEach((btn) => {
      btn.addEventListener('click', () => {
        input.value = btn.dataset.prompt || btn.textContent.trim();
        form.requestSubmit();
      });
    });

    function renderSources(citations) {
      sourcesList.replaceChildren();
      if (!citations || citations.length === 0) {
        const empty = document.createElement('p');
        empty.className = 'muted';
        empty.textContent = 'No authorized document chunks matched this query.';
        sourcesList.appendChild(empty);
        sourcesSection.hidden = false;
        return;
      }

      citations.forEach((cit, idx) => {
        const card = document.createElement('article');
        card.className = 'source-item';

        const top = document.createElement('div');
        top.style.cssText = 'display:flex;justify-content:space-between;align-items:center;gap:0.5rem;flex-wrap:wrap;';

        const titleBtn = document.createElement('button');
        titleBtn.type = 'button';
        titleBtn.className = 'citation-pill';
        titleBtn.textContent = `#${idx + 1} ${cit.document_title}, p. ${cit.page_number}`;
        titleBtn.addEventListener('click', () => drawerCtrl && drawerCtrl.openWithCitation(cit));

        const scoreSpan = document.createElement('span');
        scoreSpan.className = 'badge badge-pending mono';
        scoreSpan.textContent = `RRF ${Number(cit.rrf_score).toFixed(4)}`;

        top.append(titleBtn, scoreSpan);

        const snippet = document.createElement('p');
        snippet.className = 'muted mt-sm';
        snippet.style.marginBottom = '0';
        snippet.textContent = cit.content.length > 220 ? `${cit.content.slice(0, 220)}…` : cit.content;

        card.append(top, snippet);
        sourcesList.appendChild(card);
      });
      sourcesSection.hidden = false;
    }

    function renderFeedbackControls(logId) {
      feedbackSlot.replaceChildren();
      if (!logId) return;

      const label = document.createElement('span');
      label.textContent = 'Helpful?';
      feedbackSlot.appendChild(label);

      [
        { val: '1', text: '+1 Helpful', cls: 'feedback-up' },
        { val: '-1', text: '-1 Issue', cls: 'feedback-down' },
      ].forEach((opt) => {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = `feedback-btn ${opt.cls}`;
        btn.textContent = opt.text;
        btn.setAttribute('aria-pressed', 'false');
        btn.addEventListener('click', async () => {
          const resp = await fetch(`/evals/feedback/${encodeURIComponent(logId)}/`, {
            method: 'POST',
            headers: {
              'Content-Type': 'application/json',
              'X-CSRFToken': getCsrfToken(),
              Accept: 'application/json',
            },
            body: JSON.stringify({ feedback: Number(opt.val) }),
          });
          if (resp.ok) {
            feedbackSlot.querySelectorAll('.feedback-btn').forEach((b) => b.setAttribute('aria-pressed', 'false'));
            btn.setAttribute('aria-pressed', 'true');
          }
        });
        feedbackSlot.appendChild(btn);
      });
    }

    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      const question = input.value.trim();
      if (!question) return;

      errorBox.hidden = true;
      errorBox.textContent = '';
      answerCard.hidden = false;
      metaBar.hidden = true;
      answerBody.textContent = 'Retrieving authorized chunks…';
      submitBtn.disabled = true;
      statusLive.textContent = 'Querying authorized knowledge base';

      let citations = [];
      let rawAnswer = '';

      try {
        const resp = await fetch('/chat/stream/', {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': getCsrfToken(),
          },
          body: JSON.stringify({ question }),
        });

        if (!resp.ok) {
          const errPayload = await resp.json().catch(() => ({}));
          throw new Error(errPayload.error || `Request failed (${resp.status})`);
        }

        const reader = resp.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';
        let currentEvent = 'message';

        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });

          const lines = buffer.split(/\r?\n/);
          buffer = lines.pop() || '';

          for (const line of lines) {
            if (line.startsWith('event:')) {
              currentEvent = line.slice(6).trim();
            } else if (line.startsWith('data:')) {
              const rawJson = line.slice(5).trim();
              if (!rawJson) continue;
              const payload = JSON.parse(rawJson);

              if (currentEvent === 'citations') {
                citations = payload.citations || [];
                renderSources(citations);
                if (!rawAnswer) answerBody.textContent = 'Generating grounded answer…';
              } else if (currentEvent === 'token') {
                rawAnswer += payload.delta || '';
                renderAnswerDOM(answerBody, rawAnswer, citations, (cit) => {
                  drawerCtrl && drawerCtrl.openWithCitation(cit);
                });
              } else if (currentEvent === 'done') {
                metaBar.hidden = false;
                metricsText.textContent =
                  `TTFT: ${payload.ttft_ms} ms | Total: ${payload.latency_ms} ms | Tokens: ${payload.tokens_used}`;
                renderFeedbackControls(payload.query_log_id);
                statusLive.textContent = 'Answer complete';
              }
            }
          }
        }
      } catch (err) {
        errorBox.textContent = err.message || 'Unable to stream response.';
        errorBox.hidden = false;
        if (!rawAnswer) answerCard.hidden = true;
      } finally {
        submitBtn.disabled = false;
      }
    });
  }

  document.addEventListener('DOMContentLoaded', () => {
    initChatWorkspace();
  });
})();
