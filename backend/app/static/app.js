(() => {
  'use strict';

  const POLICY_TITLES = {
    'leave_policy.md': 'Leave & Time-Off Policy',
    'wfh_hybrid_policy.md': 'WFH & Hybrid Work Policy',
    'it_security_password_policy.md': 'IT Security & Password Policy',
    'hardware_laptop_policy.md': 'Hardware & Laptop Policy',
    'expense_reimbursement_policy.md': 'Expense Reimbursement Policy',
  };

  const state = {
    history: [],
    sending: false,
    chatEpoch: 0,
    mediaRecorder: null,
    audioChunks: [],
    recStream: null,
    recTimerInterval: null,
    recSeconds: 0,
    recCancelled: false,
    activeAudio: null,
    activeAudioBtn: null,
  };

  const els = {
    appShell: document.getElementById('appShell'),
    sidebarBackdrop: document.getElementById('sidebarBackdrop'),
    collapseSidebarBtn: document.getElementById('collapseSidebarBtn'),
    expandSidebarBtn: document.getElementById('expandSidebarBtn'),
    ragStatusDot: document.getElementById('ragStatusDot'),
    ragStatusValue: document.getElementById('ragStatusValue'),
    mcpStatusDot: document.getElementById('mcpStatusDot'),
    mcpStatusValue: document.getElementById('mcpStatusValue'),
    systemPill: document.getElementById('systemPill'),
    systemPillDot: document.getElementById('systemPillDot'),
    systemPillText: document.getElementById('systemPillText'),
    setupBanner: document.getElementById('setupBanner'),
    setupBannerText: document.getElementById('setupBannerText'),
    ticketList: document.getElementById('ticketList'),
    refreshTicketsBtn: document.getElementById('refreshTicketsBtn'),
    newChatBtn: document.getElementById('newChatBtn'),
    chatScroll: document.getElementById('chatScroll'),
    emptyState: document.getElementById('emptyState'),
    messagesContainer: document.getElementById('messagesContainer'),
    composerForm: document.getElementById('composerForm'),
    messageInput: document.getElementById('messageInput'),
    micBtn: document.getElementById('micBtn'),
    sendBtn: document.getElementById('sendBtn'),
    recordingBar: document.getElementById('recordingBar'),
    recTimer: document.getElementById('recTimer'),
    cancelRecBtn: document.getElementById('cancelRecBtn'),
    stopRecBtn: document.getElementById('stopRecBtn'),
  };

  /* ------------------------------------------------------------------------ */
  /* Safe escaping, formatting, and Markdown rendering                        */
  /* ------------------------------------------------------------------------ */
  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function friendlyPolicyTitle(filename) {
    if (!filename) return 'Company Policy';
    return (
      POLICY_TITLES[filename] ||
      filename.replace(/\.md$/i, '').replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase())
    );
  }

  function formatShortDate(iso) {
    if (!iso) return '';
    try {
      const d = new Date(iso);
      if (Number.isNaN(d.getTime())) return '';
      return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
    } catch {
      return '';
    }
  }

  function formatInline(raw) {
    let s = escapeHtml(raw);
    const saved = [];
    const stash = (html) => {
      const idx = saved.push(html) - 1;
      return `\u0000P${idx}\u0000`;
    };

    // Protect inline code spans first so *, [, and IDs inside code aren't altered
    s = s.replace(/`([^`]+)`/g, (_, code) => stash(`<code>${code}</code>`));

    // Protect inline source citations [Source: ...]
    s = s.replace(/\[Source:\s*([^\]]+)\]/gi, (_, body) => {
      const cleaned = body.trim().replace(/\s*—\s*Section:\s*/i, ' · ');
      return stash(`<span class="inline-citation">${cleaned}</span>`);
    });

    // Bold & italic
    s = s.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
    s = s.replace(/(^|\s)\*([^*\n]+)\*(?=\s|[.,!?;:]|$)/g, '$1<em>$2</em>');

    // Subtle mono IDs (E102, HD-1005)
    s = s.replace(
      /(^|[\s(])((?:HD-\d{3,6}|E\d{3,6}))(?=$|[\s.,;:)!?])/g,
      '$1<span class="id-tag">$2</span>'
    );

    // Restore protected spans
    s = s.replace(/\u0000P(\d+)\u0000/g, (_, idx) => saved[Number(idx)] || '');
    return s;
  }

  const BRAND_MONOGRAM_SVG = `
    <svg width="22" height="22" viewBox="0 0 32 32" fill="none" aria-hidden="true">
      <rect width="32" height="32" rx="8" fill="#0F172A" />
      <path d="M10.5 8.5H16.2C20.2 8.5 23 11.4 23 16C23 20.6 20.2 23.5 16.2 23.5H10.5V8.5Z" stroke="#FFFFFF" stroke-width="2.6" stroke-linejoin="round" />
      <path d="M10.5 16H17.2" stroke="#14B8A6" stroke-width="2.6" stroke-linecap="round" />
      <circle cx="18.6" cy="16" r="1.7" fill="#14B8A6" />
    </svg>
  `;

  function isNumericCell(raw) {
    const clean = String(raw || '').replace(/\*\*/g, '').replace(/`/g, '').trim();
    if (!clean) return false;
    return /^(?:[—\-]|(?:\$|INR\s*|USD\s*)?\d+(?:[.,]\d+)?(?:\s*(?:%|days?|hrs?|hours?|mins?|months?|years?))?)$/i.test(clean);
  }

  function renderMarkdown(text) {
    if (!text) return '';
    const lines = String(text).replace(/\r\n/g, '\n').split('\n');
    const out = [];
    let i = 0;

    while (i < lines.length) {
      const line = lines[i];

      // Fenced code block
      if (line.trim().startsWith('```')) {
        const codeLines = [];
        i += 1;
        while (i < lines.length && !lines[i].trim().startsWith('```')) {
          codeLines.push(escapeHtml(lines[i]));
          i += 1;
        }
        i += 1;
        out.push(`<pre><code>${codeLines.join('\n')}</code></pre>`);
        continue;
      }

      // Markdown table (wrapped in horizontally scrollable card with numeric alignment)
      if (
        line.trim().startsWith('|') &&
        i + 1 < lines.length &&
        /^\|[\s:\-|]+\|$/.test(lines[i + 1].trim())
      ) {
        const rawHeaders = line
          .trim()
          .slice(1, -1)
          .split('|')
          .map((c) => c.trim());
        const alignRow = lines[i + 1]
          .trim()
          .slice(1, -1)
          .split('|')
          .map((c) => c.trim());
        i += 2;
        const rawBodyRows = [];
        while (i < lines.length && lines[i].trim().startsWith('|')) {
          rawBodyRows.push(
            lines[i]
              .trim()
              .slice(1, -1)
              .split('|')
              .map((c) => c.trim())
          );
          i += 1;
        }
        const numericCols = rawHeaders.map((_, colIdx) => {
          if (alignRow[colIdx] && alignRow[colIdx].endsWith(':') && !alignRow[colIdx].startsWith(':')) {
            return true;
          }
          const colVals = rawBodyRows.map((r) => r[colIdx] || '').filter(Boolean);
          return colVals.length > 0 && colVals.every(isNumericCell);
        });
        const headerCells = rawHeaders
          .map((c, idx) => `<th${numericCols[idx] ? ' class="num"' : ''}>${formatInline(c)}</th>`)
          .join('');
        const bodyRows = rawBodyRows
          .map(
            (r) =>
              `<tr>${r
                .map((c, idx) => `<td${numericCols[idx] ? ' class="num"' : ''}>${formatInline(c)}</td>`)
                .join('')}</tr>`
          )
          .join('');
        out.push(
          `<div class="table-wrap"><table><thead><tr>${headerCells}</tr></thead><tbody>${bodyRows}</tbody></table></div>`
        );
        continue;
      }

      // Blockquote
      if (/^\s*>\s?/.test(line)) {
        const quoteLines = [];
        while (i < lines.length && /^\s*>\s?/.test(lines[i])) {
          quoteLines.push(formatInline(lines[i].replace(/^\s*>\s?/, '')));
          i += 1;
        }
        out.push(`<blockquote>${quoteLines.join('<br />')}</blockquote>`);
        continue;
      }

      // Unordered list
      if (/^\s*[-*•]\s+/.test(line)) {
        const items = [];
        while (i < lines.length && /^\s*[-*•]\s+/.test(lines[i])) {
          items.push(`<li>${formatInline(lines[i].replace(/^\s*[-*•]\s+/, ''))}</li>`);
          i += 1;
        }
        out.push(`<ul>${items.join('')}</ul>`);
        continue;
      }

      // Ordered list
      if (/^\s*\d+\.\s+/.test(line)) {
        const items = [];
        while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
          items.push(`<li>${formatInline(lines[i].replace(/^\s*\d+\.\s+/, ''))}</li>`);
          i += 1;
        }
        out.push(`<ol>${items.join('')}</ol>`);
        continue;
      }

      // Heading
      const heading = line.match(/^(#{1,4})\s+(.+)$/);
      if (heading) {
        out.push(`<p><strong>${formatInline(heading[2])}</strong></p>`);
        i += 1;
        continue;
      }

      // Blank line
      if (!line.trim()) {
        i += 1;
        continue;
      }

      // Paragraph (stops cleanly before blocks/tables)
      const paraLines = [];
      while (
        i < lines.length &&
        lines[i].trim() &&
        !lines[i].trim().startsWith('```') &&
        !lines[i].trim().startsWith('|') &&
        !/^\s*>\s?/.test(lines[i]) &&
        !/^\s*[-*•]\s+/.test(lines[i]) &&
        !/^\s*\d+\.\s+/.test(lines[i]) &&
        !/^#{1,4}\s+/.test(lines[i])
      ) {
        paraLines.push(formatInline(lines[i]));
        i += 1;
      }
      out.push(`<p>${paraLines.join('<br />')}</p>`);
    }

    return out.join('');
  }

  function scrollToBottom() {
    els.chatScroll.scrollTop = els.chatScroll.scrollHeight;
  }

  function autoResizeTextarea() {
    const el = els.messageInput;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
  }

  /* ------------------------------------------------------------------------ */
  /* System status & Recent Tickets                                           */
  /* ------------------------------------------------------------------------ */
  async function loadStatus() {
    try {
      const res = await fetch('/api/status');
      if (!res.ok) throw new Error('status error');
      const data = await res.json();

      const hasDocs = data.rag_chunks_count > 0;
      els.ragStatusValue.textContent = `${data.rag_docs_count} Policies · ${data.rag_chunks_count}`;
      els.ragStatusDot.className = `status-dot ${hasDocs ? 'ok' : 'warn'}`;

      els.mcpStatusValue.textContent = data.mcp_connected ? 'Connected' : 'Offline';
      els.mcpStatusValue.className = `status-value ${data.mcp_connected ? 'ok-text' : 'err-text'}`;
      els.mcpStatusDot.className = `status-dot ${data.mcp_connected ? 'ok' : 'err'}`;

      const hasMissing = Array.isArray(data.missing_keys) && data.missing_keys.length > 0;
      const allHealthy = hasDocs && data.mcp_connected && !hasMissing;

      els.systemPill.title = allHealthy
        ? 'All Service Desk systems are operational'
        : 'Some Service Desk components require attention';
      if (hasMissing) {
        els.systemPillDot.className = 'status-dot warn';
        els.systemPillText.textContent = 'Configuration Needed';
        const keyList = data.missing_keys.map((k) => `<code>${escapeHtml(k)}</code>`).join(', ');
        els.setupBannerText.innerHTML =
          `Configuration required: add ${keyList} to <code>.env</code> and restart the service to enable full AI and voice capabilities.`;
        els.setupBanner.classList.remove('hidden');
      } else if (allHealthy) {
        els.systemPillDot.className = 'status-dot ok';
        els.systemPillText.textContent = 'All Systems Operational';
        els.setupBanner.classList.add('hidden');
      } else {
        els.systemPillDot.className = 'status-dot warn';
        els.systemPillText.textContent = 'Partial Service';
        els.setupBanner.classList.add('hidden');
      }
    } catch {
      els.mcpStatusValue.textContent = 'Unavailable';
      els.mcpStatusValue.className = 'status-value err-text';
      els.mcpStatusDot.className = 'status-dot err';
      els.systemPillDot.className = 'status-dot err';
      els.systemPillText.textContent = 'Service Unreachable';
    }
  }

  async function loadTickets() {
    try {
      const res = await fetch('/api/tickets?limit=12');
      if (!res.ok) throw new Error('tickets error');
      const tickets = await res.json();
      if (!Array.isArray(tickets) || tickets.length === 0) {
        els.ticketList.innerHTML = '<div class="empty-tickets">No active tickets in the queue.</div>';
        return;
      }

      els.ticketList.innerHTML = tickets
        .map((t) => {
          const rawPrio = String(t.priority || 'low').toLowerCase();
          const prioClass = ['high', 'medium', 'low'].includes(rawPrio) ? rawPrio : 'low';
          const statusSlug = String(t.status || 'open').toLowerCase().replace(/\s+/g, '-');
          const statusClass = ['open', 'in-progress', 'resolved', 'closed'].includes(statusSlug)
            ? `status-${statusSlug}`
            : '';
          const shortDate = formatShortDate(t.created_at);
          return `
            <div class="ticket-item" data-ticket-id="${escapeHtml(t.ticket_id)}" data-emp="${escapeHtml(t.employee_id)}" role="button" tabindex="0">
              <div class="ticket-top">
                <span class="ticket-id">
                  <span class="priority-dot ${prioClass}" title="${escapeHtml(t.priority)} priority"></span>
                  ${escapeHtml(t.ticket_id)}
                </span>
                <span class="ticket-status ${statusClass}">${escapeHtml(t.status)}</span>
              </div>
              <div class="ticket-subject" title="${escapeHtml(t.subject)}">${escapeHtml(t.subject)}</div>
              <div class="ticket-meta">
                <span class="ticket-meta-left">${escapeHtml(t.category)} · ${escapeHtml(t.employee_id)} · ${escapeHtml(t.priority)}</span>
                <span>${escapeHtml(shortDate)}</span>
              </div>
            </div>
          `;
        })
        .join('');

      els.ticketList.querySelectorAll('.ticket-item').forEach((item) => {
        const selectTicket = () => {
          const id = item.getAttribute('data-ticket-id');
          const emp = item.getAttribute('data-emp');
          els.messageInput.value = `Show the current status of ticket ${id} for ${emp}.`;
          autoResizeTextarea();
          closeMobileSidebar();
          els.messageInput.focus();
        };
        item.addEventListener('click', selectTicket);
        item.addEventListener('keydown', (e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            selectTicket();
          }
        });
      });
    } catch {
      els.ticketList.innerHTML = '<div class="empty-tickets">Unable to load tickets.</div>';
    }
  }

  /* ------------------------------------------------------------------------ */
  /* Audio playback                                                           */
  /* ------------------------------------------------------------------------ */
  function stopActiveAudio() {
    if (state.activeAudio) {
      state.activeAudio.pause();
      state.activeAudio.currentTime = 0;
      state.activeAudio = null;
    }
    if (state.activeAudioBtn) {
      state.activeAudioBtn.classList.remove('playing');
      state.activeAudioBtn.innerHTML = audioBtnHtml('Replay Audio');
      state.activeAudioBtn = null;
    }
  }

  function audioBtnHtml(label, playing = false) {
    const icon = playing
      ? `<svg width="11" height="11" viewBox="0 0 12 12" fill="none" aria-hidden="true"><rect x="2.5" y="2.5" width="7" height="7" rx="1" fill="currentColor" /></svg>`
      : `<svg width="11" height="11" viewBox="0 0 12 12" fill="none" aria-hidden="true"><path d="M2.5 2L9.5 6L2.5 10V2Z" fill="currentColor" /></svg>`;
    return `${icon}<span>${escapeHtml(label)}</span>`;
  }

  function playBase64Audio(base64, mimeType, buttonEl) {
    if (!base64) return;
    if (state.activeAudioBtn === buttonEl && state.activeAudio) {
      stopActiveAudio();
      return;
    }
    stopActiveAudio();

    const safeMime = /^audio\/[a-z0-9.+-]+$/i.test(mimeType || '') ? mimeType : 'audio/mpeg';
    const audio = new Audio(`data:${safeMime};base64,${base64}`);
    state.activeAudio = audio;
    state.activeAudioBtn = buttonEl || null;

    if (buttonEl) {
      buttonEl.classList.add('playing');
      buttonEl.innerHTML = audioBtnHtml('Stop Audio', true);
    }

    audio.addEventListener('ended', () => {
      if (state.activeAudio === audio) stopActiveAudio();
    });
    audio.addEventListener('error', () => {
      if (state.activeAudio === audio) stopActiveAudio();
    });
    audio.play().catch(() => {
      if (state.activeAudio === audio) stopActiveAudio();
    });
  }

  /* ------------------------------------------------------------------------ */
  /* Message rendering                                                        */
  /* ------------------------------------------------------------------------ */
  function hideEmptyState() {
    els.emptyState.classList.add('hidden');
  }

  function appendUserMessage(text, { isVoice = false } = {}) {
    hideEmptyState();
    const wrapper = document.createElement('div');
    wrapper.className = 'msg msg-user';
    const voiceLabel = isVoice
      ? `<div class="voice-tag">
           <svg width="11" height="11" viewBox="0 0 18 18" fill="none" aria-hidden="true">
             <rect x="6.5" y="2.25" width="5" height="8.5" rx="2.5" stroke="currentColor" stroke-width="1.6"/>
             <path d="M4 8.75C4 11.5 6.2 13.75 9 13.75C11.8 13.75 14 11.5 14 8.75" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/>
           </svg>
           <span>Voice Message</span>
         </div>`
      : '';
    wrapper.innerHTML = `<div class="msg-user-bubble">${voiceLabel}<div class="msg-user-text">${escapeHtml(text)}</div></div>`;
    els.messagesContainer.appendChild(wrapper);
    scrollToBottom();
  }

  function appendThinking(label = 'Reviewing policies & directory') {
    hideEmptyState();
    const el = document.createElement('div');
    el.className = 'msg msg-assistant';
    el.innerHTML = `
      <div class="msg-assistant-header">
        <div class="assistant-identity">
          <span class="assistant-monogram" aria-hidden="true">${BRAND_MONOGRAM_SVG}</span>
          <span>Deskline Service Desk</span>
        </div>
      </div>
      <div class="thinking-row">
        <span class="thinking-dots"><span></span><span></span><span></span></span>
        <span>${escapeHtml(label)}…</span>
      </div>
    `;
    els.messagesContainer.appendChild(el);
    scrollToBottom();
    return el;
  }

  function appendAssistantMessage(data, { autoPlay = false } = {}) {
    hideEmptyState();
    const gStatus = data.guardrail_status || 'passed';
    const isBlocked = gStatus === 'blocked_injection';
    const wrapper = document.createElement('div');
    wrapper.className = `msg msg-assistant${data.isSystemError ? ' msg-error' : ''}${isBlocked ? ' msg-blocked' : ''}`;

    const header = document.createElement('div');
    header.className = 'msg-assistant-header';
    header.innerHTML = `
      <div class="assistant-identity">
        <span class="assistant-monogram" aria-hidden="true">${BRAND_MONOGRAM_SVG}</span>
        <span>Deskline Service Desk</span>
      </div>
    `;
    wrapper.appendChild(header);

    const body = document.createElement('div');
    body.className = 'msg-assistant-body';
    body.innerHTML = renderMarkdown(data.answer || '');
    wrapper.appendChild(body);

    // Ultra-clean enterprise metadata strip
    const tools = Array.isArray(data.tools_used) ? data.tools_used : [];
    const usedRag = tools.some((t) => String(t).startsWith('RAG:'));
    const usedMcp = tools.some((t) => String(t).startsWith('MCP:'));
    const pills = [];

    if (!data.isSystemError) {
      if (gStatus === 'blocked_injection') {
        pills.push(`<span class="meta-pill blocked" title="${escapeHtml(data.guardrail_reason || 'Security guardrail triggered')}">Request Blocked</span>`);
      } else if (gStatus === 'blocked_off_topic') {
        pills.push(`<span class="meta-pill offtopic" title="${escapeHtml(data.guardrail_reason || 'Outside HR/IT scope')}">Out of Scope</span>`);
      } else if (usedRag && Array.isArray(data.sources) && data.sources.length > 0) {
        pills.push(`<span class="meta-pill ok">Verified Policy</span>`);
      } else {
        pills.push(`<span class="meta-pill ok">Guardrails Passed</span>`);
      }

      if (usedMcp) {
        pills.push(`<span class="meta-pill directory">HR/IT Directory (MCP)</span>`);
      }

      if (data.ticket_created && data.ticket_created.ticket_id) {
        pills.push(`<span class="meta-pill ticket">Ticket ${escapeHtml(data.ticket_created.ticket_id)}</span>`);
      }

      if (data.pii_redacted) {
        const types = (data.pii_types_detected || []).join(', ');
        pills.push(`<span class="meta-pill pii" title="${escapeHtml(types ? `Masked: ${types}` : 'Sensitive personal data redacted')}">PII Protected</span>`);
      }
    }

    const metaStrip = document.createElement('div');
    metaStrip.className = 'meta-strip';
    metaStrip.innerHTML = pills.join('');

    let replayBtn = null;
    if (data.audio_base64) {
      replayBtn = document.createElement('button');
      replayBtn.type = 'button';
      replayBtn.className = 'audio-replay-btn';
      replayBtn.innerHTML = audioBtnHtml('Replay Audio');
      replayBtn.addEventListener('click', () => {
        playBase64Audio(data.audio_base64, data.audio_mime_type, replayBtn);
      });
      metaStrip.appendChild(replayBtn);
    }

    if (metaStrip.children.length > 0) {
      wrapper.appendChild(metaStrip);
    }

    // Referenced Policies Accordion
    if (Array.isArray(data.sources) && data.sources.length > 0) {
      const box = document.createElement('div');
      box.className = 'sources-box';
      const count = data.sources.length;
      const listId = `src-${Date.now()}-${Math.floor(Math.random() * 1000)}`;
      box.innerHTML = `
        <button type="button" class="sources-toggle" aria-expanded="false" aria-controls="${listId}">
          <span class="sources-toggle-left">
            <svg width="13" height="13" viewBox="0 0 16 16" fill="none" aria-hidden="true">
              <path d="M4 2.5H9.5L12.5 5.5V13.5H4V2.5Z" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round" />
              <path d="M9.5 2.5V5.5H12.5" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" />
            </svg>
            <span>Referenced Policies (${count})</span>
          </span>
          <svg class="sources-chevron" width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
            <path d="M4 6L8 10L12 6" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" />
          </svg>
        </button>
        <div class="sources-list hidden" id="${listId}">
          ${data.sources
            .map(
              (s) => `
                <div class="source-item">
                  <div class="source-head">
                    <div>
                      <span class="source-title">${escapeHtml(friendlyPolicyTitle(s.source_file))} — ${escapeHtml(s.section_title)}</span>
                      <span class="source-file">${escapeHtml(s.source_file)}</span>
                    </div>
                    <span class="source-score">${Math.round(Number(s.score || 0) * 100)}% match</span>
                  </div>
                  ${s.excerpt ? `<div class="source-excerpt">${escapeHtml(s.excerpt)}</div>` : ''}
                </div>
              `
            )
            .join('')}
        </div>
      `;
      const toggle = box.querySelector('.sources-toggle');
      const list = box.querySelector('.sources-list');
      toggle.addEventListener('click', () => {
        const isHidden = list.classList.toggle('hidden');
        toggle.setAttribute('aria-expanded', String(!isHidden));
      });
      wrapper.appendChild(box);
    }

    els.messagesContainer.appendChild(wrapper);
    scrollToBottom();

    if (autoPlay && replayBtn && data.audio_base64) {
      playBase64Audio(data.audio_base64, data.audio_mime_type, replayBtn);
    }
  }

  /* ------------------------------------------------------------------------ */
  /* Request helpers                                                          */
  /* ------------------------------------------------------------------------ */
  function setBusy(busy) {
    state.sending = busy;
    els.sendBtn.disabled = busy;
    els.micBtn.disabled = busy;
    document.querySelectorAll('.prompt-chip, .action-card').forEach((btn) => {
      btn.disabled = busy;
    });
  }

  async function fetchWithTimeout(url, options, timeoutMs = 90000) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    try {
      return await fetch(url, { ...options, signal: controller.signal });
    } catch (err) {
      if (err && err.name === 'AbortError') {
        throw new Error('Request timed out. Please try again.');
      }
      throw err;
    } finally {
      clearTimeout(timer);
    }
  }

  async function sendTextMessage(text) {
    const clean = (text || '').trim();
    if (!clean || state.sending) return;

    const myEpoch = state.chatEpoch;
    setBusy(true);
    closeMobileSidebar();
    els.messageInput.value = '';
    autoResizeTextarea();
    appendUserMessage(clean);
    const thinking = appendThinking('Reviewing policies & directory');

    try {
      const res = await fetchWithTimeout('/api/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          message: clean,
          history: state.history.slice(-8),
        }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || `Request failed (${res.status})`);
      }
      const data = await res.json();
      if (myEpoch !== state.chatEpoch) return;
      thinking.remove();
      appendAssistantMessage(data);

      state.history.push({ role: 'user', content: clean });
      state.history.push({ role: 'assistant', content: data.answer });

      if (data.ticket_created) {
        loadTickets();
      }
      if (data.missing_key) {
        loadStatus();
      }
    } catch (err) {
      if (myEpoch !== state.chatEpoch) return;
      thinking.remove();
      appendAssistantMessage({
        answer: `Unable to reach the Service Desk backend: ${err.message}`,
        isSystemError: true,
      });
    } finally {
      setBusy(false);
      els.messageInput.focus();
    }
  }

  /* ------------------------------------------------------------------------ */
  /* Voice Recording (MediaRecorder API)                                      */
  /* ------------------------------------------------------------------------ */
  function formatSeconds(sec) {
    const m = Math.floor(sec / 60);
    const s = sec % 60;
    return `${m}:${String(s).padStart(2, '0')}`;
  }

  function resetRecordingUi() {
    clearInterval(state.recTimerInterval);
    state.recTimerInterval = null;
    state.recSeconds = 0;
    els.recTimer.textContent = '0:00';
    els.recordingBar.classList.add('hidden');
    els.composerForm.classList.remove('hidden');
    if (state.recStream) {
      state.recStream.getTracks().forEach((t) => t.stop());
      state.recStream = null;
    }
  }

  async function startRecording() {
    if (state.sending || state.mediaRecorder) return;
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      appendAssistantMessage({
        answer: 'Voice recording is unavailable in this browser context. Please use localhost/HTTPS or submit your request via text.',
        isSystemError: true,
      });
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      state.recStream = stream;
      state.audioChunks = [];
      state.recCancelled = false;

      const mimeType = MediaRecorder.isTypeSupported('audio/webm;codecs=opus')
        ? 'audio/webm;codecs=opus'
        : MediaRecorder.isTypeSupported('audio/webm')
          ? 'audio/webm'
          : '';
      const recorder = mimeType
        ? new MediaRecorder(stream, { mimeType })
        : new MediaRecorder(stream);

      state.mediaRecorder = recorder;
      recorder.addEventListener('dataavailable', (e) => {
        if (e.data && e.data.size > 0) state.audioChunks.push(e.data);
      });
      recorder.addEventListener('stop', async () => {
        const wasCancelled = state.recCancelled;
        const chunks = state.audioChunks.slice();
        const type = recorder.mimeType || 'audio/webm';
        state.mediaRecorder = null;
        resetRecordingUi();
        if (!wasCancelled && chunks.length > 0) {
          const blob = new Blob(chunks, { type });
          await sendVoiceBlob(blob);
        }
      });

      recorder.start();
      els.composerForm.classList.add('hidden');
      els.recordingBar.classList.remove('hidden');
      state.recSeconds = 0;
      els.recTimer.textContent = '0:00';
      state.recTimerInterval = setInterval(() => {
        state.recSeconds += 1;
        els.recTimer.textContent = formatSeconds(state.recSeconds);
      }, 1000);
    } catch (err) {
      resetRecordingUi();
      appendAssistantMessage({
        answer: `Microphone access was denied or is unavailable: ${err.message}`,
        isSystemError: true,
      });
    }
  }

  async function sendVoiceBlob(blob) {
    const myEpoch = state.chatEpoch;
    setBusy(true);
    const thinking = appendThinking('Transcribing & reviewing request');
    try {
      const form = new FormData();
      const ext = blob.type.includes('mp4') ? 'm4a' : blob.type.includes('ogg') ? 'ogg' : 'webm';
      form.append('audio', blob, `voice-request.${ext}`);
      form.append('history_json', JSON.stringify(state.history.slice(-8)));

      const res = await fetchWithTimeout('/api/voice', { method: 'POST', body: form });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || `Voice request failed (${res.status})`);
      }
      const data = await res.json();
      if (myEpoch !== state.chatEpoch) return;
      thinking.remove();

      if (data.transcript) {
        appendUserMessage(data.transcript, { isVoice: true });
      }
      appendAssistantMessage(data, { autoPlay: true });

      if (data.transcript) {
        state.history.push({ role: 'user', content: data.transcript });
        state.history.push({ role: 'assistant', content: data.answer });
      }
      if (data.ticket_created) {
        loadTickets();
      }
      if (data.missing_key) {
        loadStatus();
      }
    } catch (err) {
      if (myEpoch !== state.chatEpoch) return;
      thinking.remove();
      appendAssistantMessage({
        answer: `Voice processing failed: ${err.message}`,
        isSystemError: true,
      });
    } finally {
      setBusy(false);
    }
  }

  /* ------------------------------------------------------------------------ */
  /* Sidebar & Event listeners                                                */
  /* ------------------------------------------------------------------------ */
  function isMobileViewport() {
    return window.matchMedia('(max-width: 900px)').matches;
  }

  function closeMobileSidebar() {
    els.appShell.classList.remove('mobile-sidebar-open');
  }

  els.collapseSidebarBtn.addEventListener('click', () => {
    if (isMobileViewport()) {
      closeMobileSidebar();
    } else {
      els.appShell.classList.add('sidebar-collapsed');
    }
  });

  els.expandSidebarBtn.addEventListener('click', () => {
    if (isMobileViewport()) {
      els.appShell.classList.add('mobile-sidebar-open');
    } else {
      els.appShell.classList.remove('sidebar-collapsed');
    }
  });

  els.sidebarBackdrop.addEventListener('click', closeMobileSidebar);
  els.refreshTicketsBtn.addEventListener('click', loadTickets);

  els.newChatBtn.addEventListener('click', () => {
    state.chatEpoch += 1;
    stopActiveAudio();
    state.history = [];
    els.messagesContainer.innerHTML = '';
    els.emptyState.classList.remove('hidden');
    closeMobileSidebar();
    els.messageInput.focus();
  });

  document.querySelectorAll('[data-prompt]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const prompt = btn.getAttribute('data-prompt');
      if (prompt) sendTextMessage(prompt);
    });
  });

  els.messageInput.addEventListener('input', autoResizeTextarea);
  els.messageInput.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      sendTextMessage(els.messageInput.value);
    }
  });

  els.composerForm.addEventListener('submit', (e) => {
    e.preventDefault();
    sendTextMessage(els.messageInput.value);
  });

  els.micBtn.addEventListener('click', startRecording);
  els.cancelRecBtn.addEventListener('click', () => {
    if (state.mediaRecorder) {
      state.recCancelled = true;
      state.mediaRecorder.stop();
    }
  });
  els.stopRecBtn.addEventListener('click', () => {
    if (state.mediaRecorder) {
      state.recCancelled = false;
      state.mediaRecorder.stop();
    }
  });

  // Boot
  loadStatus();
  loadTickets();
})();
