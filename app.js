console.log('app.js loaded (v2)');

// Load response UI enhancer
(function loadResponseEnhancer() {
  const script = document.createElement('script');
  script.src = 'response_ui_enhancer.js';
  script.async = true;
  document.head.appendChild(script);
})();

document.addEventListener('DOMContentLoaded', () => {
  const userInput = document.getElementById('user-input');
  const sendBtn = document.getElementById('send-btn');
  const messagesList = document.getElementById('messages-list');
  const chatContainer = document.getElementById('chat-messages');

  const mainTitle = document.getElementById('main-title');
  const mainSubtitle = document.getElementById('main-subtitle');

  const languageButtons = document.querySelectorAll('button[data-lang]');
  let currentLanguage = 'en';

  // Use the page origin so requests remain same-origin (avoids localhost vs 127.0.0.1 CORS issues)
  const API_BASE = (typeof window !== 'undefined' && window.location && window.location.origin) ? window.location.origin : 'http://127.0.0.1:5510';

  const aboutContent = document.getElementById('about-content');
  const helpContent = document.getElementById('help-content');
  const guideContent = document.getElementById('guide-content');
  const rightsContent = document.getElementById('rights-content');
  const savedContent = document.getElementById('saved-content');
  const casesContent = document.getElementById('cases-content');
  const casesEmpty = document.getElementById('cases-empty');
  const casesList = document.getElementById('cases-list');
  const savedEmpty = document.getElementById('saved-empty');
  const savedList = document.getElementById('saved-list');
  const newChatBtn = document.getElementById('new-chat-btn');
  const savedNewChatBtn = document.getElementById('saved-new-chat-btn');
  const inlineCreateAccountBtn = document.getElementById('inline-create-account-btn');

  if (!userInput || !sendBtn || !messagesList || !chatContainer) {
    // Page markup mismatch; fail silently.
    return;
  }

  /**
   * History we send to the backend.
   * server.py expects: [{role:'user'|'assistant', content:'...'}]
   */
  const history = [];

  // Saved chats (localStorage)
  const STORAGE_KEY = 'ai_legal_companion_saved_chats_v1';
  const STORAGE_CURRENT_ID_KEY = 'ai_legal_companion_current_chat_id_v1';
  const MAX_CHATS = 30;
  const MAX_MESSAGES_PER_CHAT = 80;
  const MAX_HISTORY_MESSAGES = 24;

  /**
   * Message schema stored:
   * { role:'user'|'assistant', content:string, urdu?:string, citations?:string[], ts:number }
   */
  const chatState = {
    currentId: null,
    // in-memory current messages
    messages: [],
  };

  function setLanguage(lang) {
    const next = lang === 'ur' || lang === 'roman_ur' ? lang : 'en';
    currentLanguage = next;

    // Match existing design: active is green pill, inactive is gray
    languageButtons.forEach((btn) => {
      if (!(btn instanceof HTMLButtonElement)) return;
      const isActive = btn.getAttribute('data-lang') === currentLanguage;
      btn.classList.toggle('bg-[#1E5D3F]', isActive);
      btn.classList.toggle('text-white', isActive);
      btn.classList.toggle('shadow-md', isActive);
      btn.classList.toggle('shadow-emerald-900/10', isActive);

      btn.classList.toggle('text-slate-400', !isActive);
      btn.classList.toggle('hover:bg-white', !isActive);
      btn.classList.toggle('hover:text-slate-900', !isActive);
    });
  }

  function localizedUploadPolicyMessage(kind) {
    if (currentLanguage === 'ur') {
      if (kind === 'processed_error') {
        return 'دستاویز درست طریقے سے پراسیس نہیں ہو سکی۔ براہ کرم دوبارہ اپ لوڈ کریں یا فائل فارمیٹ چیک کریں۔';
      }
      if (kind === 'unsupported_type') {
        return 'صرف PDF، DOCX، اور TXT فارمیٹس سپورٹ ہوتے ہیں۔';
      }
      return 'دستاویز اپ لوڈ نہیں ہو سکی۔ براہ کرم دوبارہ کوشش کریں۔';
    }
    if (currentLanguage === 'roman_ur') {
      if (kind === 'processed_error') {
        return 'Dastavez durust tareeqay se process nahi ho saki. Barah-e-karam dobara upload karein ya file format check karein.';
      }
      if (kind === 'unsupported_type') {
        return 'Sirf PDF, DOCX, aur TXT formats support hotay hain.';
      }
      return 'Dastavez upload nahi ho saki. Barah-e-karam dobara koshish karein.';
    }
    if (kind === 'processed_error') {
      return 'The document could not be processed properly. Please re-upload or check the file format.';
    }
    if (kind === 'unsupported_type') {
      return 'Supported formats are PDF, DOCX, and TXT only.';
    }
    return 'The document could not be uploaded. Please try again.';
  }

  function friendlyChatError(lang) {
    if (lang === 'ur') {
      return (
        'معذرت، جواب لاتے وقت مسئلہ پیش آیا۔ براہ کرم دوبارہ کوشش کریں۔ ' +
        'فائل بھیجتے وقت PDF یا Word استعمال کریں؛ اگر صرف فائل بھیج رہے ہیں تو یقینی بنائیں کہ اپ لوڈ کامیاب ہو۔'
      );
    }
    if (lang === 'roman_ur') {
      return (
        'Maazrat, jawab laate waqt masla aaya. Meherbani karke dobara koshish karein. ' +
        'File bhejte waqt PDF ya Word use karein; agar sirf file bhej rahe hain to yaqeeni banayein ke upload kamyab ho.'
      );
    }
    return (
      'Sorry, something went wrong while getting a reply. Please try again. ' +
      'Use PDF or Word for uploads. If you only attach a file, wait until upload succeeds before sending.'
    );
  }

  function describeUploadFailure(lang, uploadData) {
    const err = uploadData && uploadData.error ? String(uploadData.error) : '';
    const msg = uploadData && uploadData.message ? String(uploadData.message) : '';
    if (err === 'invalid_file_type' || /supported/i.test(msg)) {
      if (lang === 'ur') return 'صرف PDF، DOCX، DOC اور TXT فارمیٹس سپورٹ ہوتے ہیں۔';
      if (lang === 'roman_ur') return 'Sirf PDF, DOCX, DOC aur TXT formats support hotay hain.';
      return 'Only PDF, DOCX, DOC, and TXT files are supported.';
    }
    if (msg && msg.length < 320) return msg;
    if (lang === 'ur') {
      return 'فائل اپ لوڈ نہیں ہو سکی۔ براہ کرم دوبارہ کوشش کریں یا چھوٹی فائل (PDF/Word) استعمال کریں۔';
    }
    if (lang === 'roman_ur') {
      return 'File upload nahi ho saki. Barah-e-karam dobara koshish karein ya chhoti file (PDF/Word) use karein.';
    }
    return 'The file could not be uploaded. Please try again or use a smaller PDF or Word file.';
  }

  function messageWhenUploadFailedNoText(lang) {
    if (lang === 'ur') {
      return (
        'آپ کی فائل سرور تک نہیں پہنچ سکی، اس لیے ابھی سوال خالی ہے۔ ' +
        'براہ کرم دوبارہ PDF/Word فائل اپ لوڈ کریں یا بغیر فائل کے اپنا سوال لکھیں۔'
      );
    }
    if (lang === 'roman_ur') {
      return (
        'Aap ki file server tak nahi pohonchi, is liye abhi sawal khali hai. ' +
        'Barah-e-karam dobara PDF/Word upload karein ya bina file ke apna sawal likhein.'
      );
    }
    return (
      'The file did not upload successfully, so there is no question text yet. ' +
      'Please upload your PDF or Word file again, or type your question without a file.'
    );
  }

  const demoCases = [
    {
      id: 'PK-CASE-001',
      title: 'Bail application follow-up',
      type: 'Criminal',
      status: 'In Progress',
      lastUpdate: '2026-04-15',
      lastNote: 'Draft prepared; awaiting surety documents.',
      nextStep: 'Collect surety documents and confirm court date.',
    },
    {
      id: 'PK-CASE-002',
      title: 'FIR copy & verification',
      type: 'Police / FIR',
      status: 'Pending',
      lastUpdate: '2026-04-12',
      lastNote: 'Request submitted; not received yet.',
      nextStep: 'Follow up at police station and keep receipt/reference number.',
    },
    {
      id: 'PK-CASE-003',
      title: 'Salary dispute notice',
      type: 'Employment',
      status: 'Resolved',
      lastUpdate: '2026-04-05',
      lastNote: 'Payment received after notice.',
      nextStep: 'Archive documents and keep proof of payment.',
    },
  ];

  function safeJsonParse(raw, fallback) {
    try {
      return JSON.parse(raw);
    } catch {
      return fallback;
    }
  }

  function loadAllChats() {
    const raw = localStorage.getItem(STORAGE_KEY);
    const arr = safeJsonParse(raw || '[]', []);
    return Array.isArray(arr) ? arr : [];
  }

  function saveAllChats(chats) {
    const trimmed = Array.isArray(chats) ? chats.slice(0, MAX_CHATS) : [];
    localStorage.setItem(STORAGE_KEY, JSON.stringify(trimmed));
  }

  function newId() {
    return `chat_${Date.now()}_${Math.random().toString(16).slice(2)}`;
  }

  function titleFromMessages(msgs) {
    const firstUser = (msgs || []).find((m) => m && m.role === 'user' && String(m.content || '').trim());
    const t = firstUser ? String(firstUser.content).trim() : 'New Chat';
    return t.length > 44 ? `${t.slice(0, 44)}…` : t;
  }

  function persistCurrentChat() {
    if (!chatState.currentId) return;
    const chats = loadAllChats();

    const now = Date.now();
    const nextMessages = (chatState.messages || []).slice(-MAX_MESSAGES_PER_CHAT);
    const title = titleFromMessages(nextMessages);

    const existingIndex = chats.findIndex((c) => c && c.id === chatState.currentId);
    const record = {
      id: chatState.currentId,
      title,
      updatedAt: now,
      createdAt: existingIndex >= 0 ? chats[existingIndex].createdAt || now : now,
      messages: nextMessages,
    };

    if (existingIndex >= 0) {
      chats.splice(existingIndex, 1);
    }
    chats.unshift(record);

    saveAllChats(chats);
    localStorage.setItem(STORAGE_CURRENT_ID_KEY, chatState.currentId);
  }

  function ensureCurrentChat() {
    if (chatState.currentId) return;
    const savedId = localStorage.getItem(STORAGE_CURRENT_ID_KEY);
    const chats = loadAllChats();
    const found = savedId ? chats.find((c) => c && c.id === savedId) : null;

    if (found) {
      chatState.currentId = found.id;
      chatState.messages = Array.isArray(found.messages) ? found.messages : [];
      // Keep history minimal for backend
      history.length = 0;
      chatState.messages.forEach((m) => {
        if (m && (m.role === 'user' || m.role === 'assistant')) {
          history.push({ role: m.role, content: String(m.content || '') });
        }
      });
      return;
    }

    chatState.currentId = newId();
    chatState.messages = [];
    persistCurrentChat();
  }

  function clearChatUi() {
    messagesList.innerHTML = '';
  }

  function renderConversationToUi(msgs) {
    clearChatUi();
    (msgs || []).forEach((m) => {
      if (!m || (m.role !== 'user' && m.role !== 'assistant')) return;

      if (m.role === 'user') {
        const contentHtml = `<div class="text-slate-800 font-medium">${escapeHtml(String(m.content || ''))}</div>`;
        const el = createMessageEl({ role: 'user', contentHtml });
        messagesList.appendChild(el);
      } else {
        const msgLang = m.lang === 'ur' || m.lang === 'roman_ur' ? m.lang : 'en';
        const showUrduBubble = msgLang === 'ur';
        const contentHtml = showUrduBubble ? '' : formatAssistantText(String(m.content || ''));
        const urduHtml = showUrduBubble ? escapeHtml(String(m.content || '')) : '';
        const citations = Array.isArray(m.citations) ? m.citations : [];
        const el = createMessageEl({ role: 'assistant', contentHtml, urduHtml, citations });
        messagesList.appendChild(el);
        
        // Enhance the response display for assistant messages
        if (typeof enhanceResponseDisplay === 'function') {
          setTimeout(() => enhanceResponseDisplay(el, 'assistant'), 100);
        }
      }
    });
    scrollToBottom();
  }

  function nowTime() {
    return new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  }

  function scrollToBottom() {
    chatContainer.scrollTop = chatContainer.scrollHeight;
  }

  function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text ?? '';
    return div.innerHTML;
  }

  function speakText(text, lang) {
    if (!String(text || '').trim()) return;
    // Only support English for voice mode. Skip TTS for other languages.
    if ((lang || '').toLowerCase() !== 'en') {
      console.debug('TTS skipped: only English voice-mode is supported.');
      return;
    }

    // Prefer server-side ElevenLabs TTS when available; fall back to browser TTS.
    const tryServerTts = async () => {
      try {
        const resp = await fetch(`${API_BASE}/api/tts`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ text, model: 'eleven_multilingual_v2', lang }),
        });
        if (!resp.ok) throw new Error(`TTS server failed: ${resp.status}`);
        const blob = await resp.blob();
        const url = URL.createObjectURL(blob);
        const a = new Audio(url);
        a.addEventListener('ended', () => URL.revokeObjectURL(url));
        a.play().catch((e) => console.error('Audio play failed', e));
        return true;
      } catch (e) {
        // Server-side TTS not available; fall back to browser
        return false;
      }
    };

    (async () => {
      const usedServer = await tryServerTts();
      if (usedServer) return;

      if (!window.speechSynthesis) return;
      try {
        window.speechSynthesis.cancel();
        const utterance = new SpeechSynthesisUtterance(String(text));
        // Only English supported for voice mode.
        utterance.lang = 'en-US';
        utterance.rate = 0.95;
        utterance.pitch = 1;
        utterance.volume = 1;
        window.speechSynthesis.speak(utterance);
      } catch (err) {
        console.error('speechSynthesis failed', err);
      }
    })();
  }

  // Detect language from text (shared helper for recognition and media fallback)
  function detectLanguageFromText(t) {
    if (!t) return 'en';
    const s = String(t);
    if (/[\u0600-\u06FF]/.test(s)) return 'ur';

    const lower = s.toLowerCase();
    const numericRomanPattern = /\b\d+(?:[,\d]*)(?:\s*(?:lakh|lac|lacs|k|k\.|rs|rs\.|pkr|rupee|rupees|rupay))\b/;
    const attachedNumericPattern = /\d+(?:k|lac|lakh)\b/;
    if (numericRomanPattern.test(lower) || attachedNumericPattern.test(lower) || /\b(rs|pkr)\b/.test(lower)) {
      return 'roman_ur';
    }

    const tok = lower.split(/\s+/);
    const romanHints = [
      'hai','hain','ka','ke','ki','kya','nahin','nahi','kuch','kis','aap','mera','meri','mein','me',
      'ho','hoon','tha','thi','the','gaya','gayi','lakh','lac','rupee','rupees','rs','pkr','rupay'
    ];
    for (const h of romanHints) if (tok.includes(h)) return 'roman_ur';

    return 'en';
  }

  function formatAssistantText(text) {
    const raw = String(text ?? '');
    const lines = raw.split(/\r?\n/);
    const out = [];

    for (const line of lines) {
      const trimmed = line.trim();
      if (!trimmed) {
        out.push('<div class="h-2"></div>');
        continue;
      }

      const m = trimmed.match(/^([0-9]+)\.\s+(.*)$/);
      if (m) {
        const n = escapeHtml(m[1]);
        let rest = escapeHtml(m[2]);
        rest = rest.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
        out.push(
          `<div class="flex gap-3 mb-2"><span class="font-extrabold text-[#1E5D3F] shrink-0">${n}.</span><span class="text-slate-700 font-medium">${rest}</span></div>`,
        );
        continue;
      }

      let safe = escapeHtml(trimmed);
      safe = safe.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
      out.push(`<div class="text-slate-700 font-medium leading-relaxed">${safe}</div>`);
    }

    return out.join('');
  }

  function buildCitationLink(citation) {
    const label = typeof citation === 'string' ? citation : String(citation?.label || '');
    const path = typeof citation === 'object' && citation && citation.path ? String(citation.path) : '';
    const page = typeof citation === 'object' && citation && typeof citation.page === 'number' ? citation.page : null;

    if (!path) {
      return { label, href: '' };
    }

    const safePath = path.replace(/\\/g, '/');
    const href = page ? `/${encodeURI(safePath)}#page=${page}` : `/${encodeURI(safePath)}`;
    return { label, href };
  }

  function createMessageEl({ role, contentHtml, urduHtml, citations }) {
    const wrapper = document.createElement('div');
    wrapper.className = `flex ${role === 'user' ? 'justify-end' : 'justify-start'} animate-fade-in`;

    const citationsHtml =
      citations && citations.length
        ? `
          <div class="space-y-2">
            <p class="text-[10px] font-bold text-slate-400 uppercase tracking-wider">Law References:</p>
            <div class="flex flex-wrap gap-2">
              ${citations
                .map((c) => {
                  const { label, href } = buildCitationLink(c);
                  const safeLabel = escapeHtml(label || 'Reference');
                  if (!href) {
                    return `<span class="px-3 py-1.5 bg-[#E7F3ED] border border-emerald-100 text-[#1E5D3F] rounded-lg text-[10px] font-bold">${safeLabel}</span>`;
                  }
                  return `<a class="px-3 py-1.5 bg-[#E7F3ED] border border-emerald-100 text-[#1E5D3F] rounded-lg text-[10px] font-bold cursor-pointer hover:bg-[#1E5D3F] hover:text-white transition-colors" href="${href}" target="_blank" rel="noreferrer">${safeLabel}</a>`;
                })
                .join('')}
            </div>
          </div>
        `
        : '';

    const assistantBubbleHtml =
      role === 'assistant' && contentHtml
        ? `
          <div class="p-5 rounded-2xl bg-white border border-slate-100 shadow-sm">
            <p class="text-xs font-bold text-[#1E5D3F] mb-2 flex items-center gap-2">AI Legal Companion</p>
            <div class="text-sm leading-relaxed">${contentHtml}</div>
          </div>
        `
        : '';

    const userBubbleHtml =
      role === 'user'
        ? `
          <div class="p-5 rounded-2xl bg-[#E7F3ED] text-slate-800 border border-emerald-100 shadow-sm">
            <div class="text-sm leading-relaxed">${contentHtml}</div>
          </div>
        `
        : '';

    wrapper.innerHTML = `
      <div class="flex max-w-[85%] gap-4">
        ${
          role === 'assistant'
            ? `
          <div class="w-10 h-10 rounded-full bg-[#1E5D3F] flex items-center justify-center text-white shrink-0 mt-1 shadow-sm border-2 border-white">
            <i class="fa-solid fa-scale-balanced text-sm"></i>
          </div>
        `
            : ''
        }

        <div class="space-y-4">
          ${role === 'assistant' ? assistantBubbleHtml : userBubbleHtml}

          ${
            urduHtml
              ? `
            <div class="p-5 rounded-2xl bg-[#E7F3ED] border border-emerald-100/50 shadow-sm relative group flex flex-col gap-3">
              <div class="urdu-text text-right text-base text-slate-800" dir="rtl">${urduHtml}</div>
            </div>
          `
              : ''
          }

          ${citationsHtml}

          <div class="flex items-center gap-4 px-1">
            <div class="flex items-center gap-1.5 text-[10px] text-slate-400 font-medium ${role === 'user' ? 'justify-end w-full' : ''}">
              <span>${nowTime()}</span>
              ${role === 'user' ? '<i class="fa-solid fa-check text-emerald-500"></i>' : ''}
            </div>
            ${
              role === 'assistant'
                ? `
              <div class="flex items-center gap-2">
                <button class="p-1.5 text-slate-300 hover:text-[#1E5D3F] transition-colors" type="button" aria-label="Copy">
                  <i class="fa-regular fa-copy text-xs"></i>
                </button>
                <button class="p-1.5 text-slate-300 hover:text-emerald-500 transition-colors" type="button" aria-label="Like">
                  <i class="fa-regular fa-thumbs-up text-xs"></i>
                </button>
                <button class="p-1.5 text-slate-300 hover:text-rose-500 transition-colors" type="button" aria-label="Dislike">
                  <i class="fa-regular fa-thumbs-down text-xs"></i>
                </button>
              </div>
            `
                : ''
            }
          </div>
        </div>

        ${
          role === 'user'
            ? `
          <div class="w-10 h-10 rounded-full bg-slate-200 flex items-center justify-center text-slate-600 shrink-0 mt-1 border-2 border-white shadow-sm overflow-hidden">
            <i class="fa-solid fa-user text-sm"></i>
          </div>
        `
            : ''
        }
      </div>
    `;

    // No inline play button for Urdu messages; voice-mode is English-only.

    return wrapper;
  }

  function addUserMessage(text, lang) {
    const langToStore = lang || currentLanguage;
    history.push({ role: 'user', content: String(text) });
    ensureCurrentChat();
    chatState.messages.push({ role: 'user', content: String(text), ts: Date.now(), lang: langToStore });
    persistCurrentChat();
    const contentHtml = `<div class="text-slate-800 font-medium">${escapeHtml(String(text))}</div>`;
    const el = createMessageEl({ role: 'user', contentHtml });
    messagesList.appendChild(el);
    scrollToBottom();
  }

  function addAssistantMessage({ answer, urduAnswer, citations }, lang) {
    const selected = lang || currentLanguage;
    const isUrdu = selected === 'ur';
    const displayText = isUrdu ? String(urduAnswer || answer || '') : String(answer || urduAnswer || '');

    history.push({ role: 'assistant', content: displayText });
    ensureCurrentChat();
    chatState.messages.push({
      role: 'assistant',
      content: displayText,
      lang: selected,
      citations: Array.isArray(citations) ? citations : [],
      ts: Date.now(),
    });
    persistCurrentChat();
    const contentHtml = isUrdu ? '' : formatAssistantText(displayText);
    const urduHtml = isUrdu ? escapeHtml(displayText) : '';
    const el = createMessageEl({ role: 'assistant', contentHtml, urduHtml, citations });
    messagesList.appendChild(el);
    scrollToBottom();

    // Voice mode: only support English
    if (voiceModeEnabled && displayText && selected === 'en') {
      speakText(displayText, 'en');
    }
  }

  function setHeading(title, subtitle) {
    if (mainTitle) mainTitle.textContent = title;
    if (mainSubtitle) mainSubtitle.textContent = subtitle;
  }

  function setActiveNav(navKey) {
    const items = document.querySelectorAll('a.nav-item[data-nav]');
    const activeClasses = ['bg-[#1E5D3F]', 'text-white', 'shadow-md', 'shadow-emerald-900/10'];
    const inactiveClasses = ['text-slate-600'];

    items.forEach((a) => {
      const isActive = a.getAttribute('data-nav') === navKey;
      a.classList.toggle('active', isActive);

      // Remove any previous active styling
      activeClasses.forEach((c) => a.classList.remove(c));

      if (isActive) {
        inactiveClasses.forEach((c) => a.classList.remove(c));
        activeClasses.forEach((c) => a.classList.add(c));
      } else {
        inactiveClasses.forEach((c) => a.classList.add(c));
      }
    });
  }

  function addSystemNotice(text) {
    addAssistantMessage({ answer: String(text), urduAnswer: '', citations: [] });
  }

  function clearAttachment() {
    try {
      attachedFile = null;
      if (attachedObjectUrl) {
        try { URL.revokeObjectURL(attachedObjectUrl); } catch (__) {}
        attachedObjectUrl = null;
      }
      if (attachmentPreview) {
        attachmentPreview.innerHTML = '';
        attachmentPreview.classList.add('hidden');
      }
      try { if (attachInput) attachInput.value = ''; } catch (__) {}
    } catch (__) {}
    try { onInputChanged(); } catch (__) {}
  }

  function setMainPanel(panel) {
    // panel: 'chat' | 'about' | 'help'
    const inputShell = userInput.closest('.px-12.pb-10.pt-4');

    // Hide all panels first
    if (aboutContent) aboutContent.classList.add('hidden');
    if (helpContent) helpContent.classList.add('hidden');
    if (guideContent) guideContent.classList.add('hidden');
    if (rightsContent) rightsContent.classList.add('hidden');
    if (savedContent) savedContent.classList.add('hidden');
    if (casesContent) casesContent.classList.add('hidden');

    if (panel === 'about') {
      if (aboutContent) aboutContent.classList.remove('hidden');
      messagesList.classList.add('hidden');
      if (inputShell) inputShell.classList.add('hidden');
      return;
    }

    if (panel === 'help') {
      if (helpContent) helpContent.classList.remove('hidden');
      messagesList.classList.add('hidden');
      if (inputShell) inputShell.classList.add('hidden');
      return;
    }

    if (panel === 'guide') {
      if (guideContent) guideContent.classList.remove('hidden');
      messagesList.classList.add('hidden');
      if (inputShell) inputShell.classList.add('hidden');
      return;
    }

    if (panel === 'rights') {
      if (rightsContent) rightsContent.classList.remove('hidden');
      messagesList.classList.add('hidden');
      if (inputShell) inputShell.classList.add('hidden');
      return;
    }

    if (panel === 'saved') {
      if (savedContent) savedContent.classList.remove('hidden');
      messagesList.classList.add('hidden');
      if (inputShell) inputShell.classList.add('hidden');
      return;
    }

    if (panel === 'cases') {
      if (casesContent) casesContent.classList.remove('hidden');
      messagesList.classList.add('hidden');
      if (inputShell) inputShell.classList.add('hidden');
      return;
    }

    // Default: chat
    messagesList.classList.remove('hidden');
    if (inputShell) inputShell.classList.remove('hidden');
  }

  function renderCases() {
    if (!casesList || !casesEmpty) return;

    const cases = demoCases;
    const has = Array.isArray(cases) && cases.length > 0;
    casesEmpty.classList.toggle('hidden', has);
    casesList.classList.toggle('hidden', !has);

    if (!has) {
      casesList.innerHTML = '';
      return;
    }

    casesList.innerHTML = cases
      .map((c) => {
        const status = String(c.status || '');
        const statusBadge =
          status === 'Resolved'
            ? '<span class="inline-flex text-[10px] font-extrabold text-emerald-700 bg-emerald-50 border border-emerald-100 px-3 py-1 rounded-full">Resolved</span>'
            : status === 'In Progress'
              ? '<span class="inline-flex text-[10px] font-extrabold text-amber-700 bg-amber-50 border border-amber-100 px-3 py-1 rounded-full">In Progress</span>'
              : '<span class="inline-flex text-[10px] font-extrabold text-slate-600 bg-slate-50 border border-slate-100 px-3 py-1 rounded-full">Pending</span>';

        return `
          <div class="border border-slate-100 rounded-2xl p-5 bg-white shadow-sm">
            <div class="flex items-start justify-between gap-4">
              <div class="min-w-0">
                <p class="text-sm font-extrabold text-slate-900 truncate">${escapeHtml(String(c.title || 'Case'))}</p>
                <p class="text-[12px] font-bold text-slate-400 mt-1">Case ID: ${escapeHtml(String(c.id || '-'))} • Type: ${escapeHtml(String(c.type || '-'))}</p>
              </div>
              <div class="shrink-0">${statusBadge}</div>
            </div>

            <div class="mt-4 grid grid-cols-1 lg:grid-cols-3 gap-3">
              <div class="p-4 rounded-2xl bg-slate-50 border border-slate-100">
                <p class="text-[11px] font-bold text-slate-500 uppercase tracking-wider">Last update</p>
                <p class="text-sm font-extrabold text-slate-900 mt-1">${escapeHtml(String(c.lastUpdate || '-'))}</p>
                <p class="text-[12px] text-slate-600 font-medium mt-1">${escapeHtml(String(c.lastNote || ''))}</p>
              </div>
              <div class="p-4 rounded-2xl bg-slate-50 border border-slate-100 lg:col-span-2">
                <p class="text-[11px] font-bold text-slate-500 uppercase tracking-wider">Next step</p>
                <p class="text-sm font-extrabold text-slate-900 mt-1">${escapeHtml(String(c.nextStep || '-'))}</p>
                <p class="text-[11px] text-slate-400 font-medium mt-2">Tip: Keep screenshots/receipts, dates, and reference numbers.</p>
              </div>
            </div>
          </div>
        `;
      })
      .join('');
  }

  function formatDateTime(ms) {
    const d = new Date(ms);
    return d.toLocaleString([], { year: 'numeric', month: 'short', day: '2-digit', hour: '2-digit', minute: '2-digit' });
  }

  function renderSavedChats() {
    if (!savedEmpty || !savedList) return;
    const chats = loadAllChats();
    const has = chats.length > 0;

    savedEmpty.classList.toggle('hidden', has);
    savedList.classList.toggle('hidden', !has);

    if (!has) {
      savedList.innerHTML = '';
      return;
    }

    savedList.innerHTML = chats
      .map((c) => {
        const title = escapeHtml(String(c.title || 'Chat'));
        const updatedAt = typeof c.updatedAt === 'number' ? c.updatedAt : Date.now();
        const count = Array.isArray(c.messages) ? c.messages.length : 0;
        const isCurrent = chatState.currentId && c.id === chatState.currentId;

        return `
          <div class="border border-slate-100 rounded-2xl p-5 bg-white shadow-sm flex items-start justify-between gap-4">
            <div class="min-w-0">
              <p class="text-sm font-extrabold text-slate-900 truncate">${title}</p>
              <p class="text-[12px] font-bold text-slate-400 mt-1">Updated: ${escapeHtml(formatDateTime(updatedAt))} • Messages: ${count}</p>
              ${isCurrent ? '<span class="inline-flex mt-2 text-[10px] font-extrabold text-[#1E5D3F] bg-emerald-50 border border-emerald-100 px-3 py-1 rounded-full">Current</span>' : ''}
            </div>
            <div class="flex items-center gap-2 shrink-0">
              <button data-open-chat="${escapeHtml(String(c.id))}" type="button" class="px-4 py-2 rounded-full bg-[#1E5D3F] text-white text-xs font-extrabold hover:bg-[#15452d] transition-colors">Open</button>
              <button data-delete-chat="${escapeHtml(String(c.id))}" type="button" class="px-4 py-2 rounded-full border border-slate-100 bg-slate-50 text-slate-600 text-xs font-extrabold hover:bg-slate-100 transition-colors">Delete</button>
            </div>
          </div>
        `;
      })
      .join('');
  }

  function openChatById(id) {
    const chats = loadAllChats();
    const found = chats.find((c) => c && c.id === id);
    if (!found) return;

    chatState.currentId = found.id;
    chatState.messages = Array.isArray(found.messages) ? found.messages : [];
    localStorage.setItem(STORAGE_CURRENT_ID_KEY, chatState.currentId);

    history.length = 0;
    chatState.messages.forEach((m) => {
      if (m && (m.role === 'user' || m.role === 'assistant')) {
        history.push({ role: m.role, content: String(m.content || '') });
      }
    });

    // Show chat view
    setHeading('How can I help you today?', 'Ask any legal question in simple words...');
    setMainPanel('chat');
    setActiveNav('home');
    renderConversationToUi(chatState.messages);
  }

  function deleteChatById(id) {
    const chats = loadAllChats();
    const next = chats.filter((c) => c && c.id !== id);
    saveAllChats(next);

    if (chatState.currentId === id) {
      chatState.currentId = newId();
      chatState.messages = [];
      history.length = 0;
      localStorage.setItem(STORAGE_CURRENT_ID_KEY, chatState.currentId);
      persistCurrentChat();
    }

    renderSavedChats();
  }

  function startNewChat(options = {}) {
    const shouldPersistEmpty = options.persistEmpty !== false;

    if (shouldPersistEmpty) {
      ensureCurrentChat();
    }

    // Create a new empty chat
    chatState.currentId = newId();
    chatState.messages = [];
    history.length = 0;
    localStorage.setItem(STORAGE_CURRENT_ID_KEY, chatState.currentId);

    if (shouldPersistEmpty) {
      persistCurrentChat();
    }

    setHeading('How can I help you today?', 'Ask any legal question in simple words...');
    setMainPanel('chat');
    setActiveNav('home');
    clearChatUi();
    userInput.focus();
  }

  function wireSidebar() {
    const items = document.querySelectorAll('a.nav-item[data-nav]');
    items.forEach((a) => {
      a.addEventListener('click', (e) => {
        e.preventDefault();
        const key = a.getAttribute('data-nav') || 'home';
        setActiveNav(key);

        switch (key) {
          case 'home':
            setHeading('How can I help you today?', 'Ask any legal question in simple words...');
            setMainPanel('chat');
            break;
          case 'ask':
            setHeading('Ask Legal AI', 'Type your question below to get help...');
            setMainPanel('chat');
            userInput.focus();
            break;
          // 'upload' nav removed (document upload feature disabled)
          case 'cases':
            setHeading('My Cases', 'Track your legal matters in one place');
            setMainPanel('cases');
            renderCases();
            break;
          case 'guide':
            setHeading('Legal Guide', 'Browse guidance topics here...');
            setMainPanel('guide');
            break;
          case 'rights':
            setHeading('Know Your Rights', 'Rights and protections overview...');
            setMainPanel('rights');
            break;
          case 'saved':
            setHeading('Saved Chats', 'Your saved conversations...');
            setMainPanel('saved');
            renderSavedChats();
            break;
          case 'help':
            setHeading('Help & Support', 'Contact us if you need help.');
            setMainPanel('help');
            break;
          case 'about':
            setHeading('About', 'Our company, aim, and team.');
            setMainPanel('about');
            break;
          default:
            setHeading('How can I help you today?', 'Ask any legal question in simple words...');
            setMainPanel('chat');
        }
      });
    });

    // Document upload input removed; upload feature disabled.

    if (savedList) {
      savedList.addEventListener('click', (e) => {
        const t = e.target;
        if (!(t instanceof HTMLElement)) return;

        const openBtn = t.closest('[data-open-chat]');
        if (openBtn && openBtn instanceof HTMLElement) {
          const id = openBtn.getAttribute('data-open-chat');
          if (id) openChatById(id);
          return;
        }

        const delBtn = t.closest('[data-delete-chat]');
        if (delBtn && delBtn instanceof HTMLElement) {
          const id = delBtn.getAttribute('data-delete-chat');
          if (id) deleteChatById(id);
        }
      });
    }
  }

  function addLoadingMessage() {
    const id = `loading-${Date.now()}-${Math.random().toString(16).slice(2)}`;
    const wrapper = document.createElement('div');
    wrapper.id = id;
    wrapper.className = 'flex justify-start animate-fade-in';
    wrapper.innerHTML = `
      <div class="flex max-w-[85%] gap-4">
        <div class="w-10 h-10 rounded-full bg-[#1E5D3F] flex items-center justify-center text-white shrink-0 mt-1 shadow-sm border-2 border-white">
          <i class="fa-solid fa-scale-balanced text-sm"></i>
        </div>
        <div class="p-5 rounded-2xl bg-white border border-slate-100 shadow-sm">
          <p class="text-xs font-bold text-[#1E5D3F] mb-2 flex items-center gap-2">AI Legal Companion</p>
          <div class="flex gap-1">
            <div class="w-1.5 h-1.5 bg-slate-400 rounded-full animate-bounce"></div>
            <div class="w-1.5 h-1.5 bg-slate-400 rounded-full animate-bounce delay-75"></div>
            <div class="w-1.5 h-1.5 bg-slate-400 rounded-full animate-bounce delay-150"></div>
          </div>
        </div>
      </div>
    `;
    messagesList.appendChild(wrapper);
    scrollToBottom();
    return id;
  }

  function removeLoadingMessage(id) {
    const el = document.getElementById(id);
    if (el) el.remove();
  }

  function updateSidebarReferences(citations) {
    const list = document.getElementById('legal-references-list');
    if (!list) return;
    if (!citations || !citations.length) return;

    const refs = citations
      .slice(0, 6)
      .map((ref) => {
        const { label, href } = buildCitationLink(ref);
        const title = escapeHtml(String(label || 'Reference'));
        const linkAttrs = href ? `href="${href}" target="_blank" rel="noreferrer"` : '';
        return `
          <a ${linkAttrs} class="group p-5 rounded-2xl bg-emerald-50/30 border border-emerald-100 hover:border-emerald-200 transition-all cursor-pointer shadow-sm shadow-emerald-900/5 block">
            <div class="flex justify-between items-start mb-3">
              <h4 class="font-extrabold text-[13px] text-slate-800">${title}</h4>
              <div class="w-10 h-10 rounded-xl bg-white flex items-center justify-center text-[#1E5D3F] shadow-sm transform group-hover:scale-110 transition-all">
                <i class="fa-regular fa-file-lines text-lg"></i>
              </div>
            </div>
            <p class="text-[11px] text-slate-500 font-medium line-clamp-2 mb-3 leading-relaxed">Relevant legal document section for your query.</p>
            <span class="text-[11px] font-extrabold text-[#1E5D3F] flex items-center gap-2 group-hover:gap-3 transition-all uppercase tracking-wider">Read More <i class="fa-solid fa-arrow-right"></i></span>
          </a>
        `;
      })
      .join('');

    list.innerHTML = refs;
  }

  // Attachment state + send guard (single declaration — duplicates break the whole script)
  let attachedFile = null;
  let attachedObjectUrl = null;
  let isSending = false;

  function clearAttachment() {
    try {
      if (attachedObjectUrl) {
        URL.revokeObjectURL(attachedObjectUrl);
        attachedObjectUrl = null;
      }
    } catch (__) {}
    attachedFile = null;
    if (attachInput) attachInput.value = '';
    if (attachmentPreview) attachmentPreview.classList.add('hidden');
  }

  async function sendMessage(overrideLang) {
    if (isSending) return;

    const text = String(userInput.value || '').trim();
    // Allow sending with either text OR attachment
    if (!text && !attachedFile) return;

    const langToSend = overrideLang || currentLanguage;

    // Upload attached file if present (retry once — large PDFs / busy disk)
    let uploadedPath = null;
    if (attachedFile) {
      addSystemNotice(`Uploading document: ${attachedFile.name}...`);
      const maxAttempts = 2;
      for (let attempt = 1; attempt <= maxAttempts && !uploadedPath; attempt += 1) {
        if (attempt > 1) {
          addSystemNotice(`Retrying upload (${attempt}/${maxAttempts})...`);
          await new Promise((r) => setTimeout(r, 500));
        }
        try {
          const fd = new FormData();
          fd.append('file', attachedFile, attachedFile.name);
          const uploadResp = await fetch(`${API_BASE}/api/upload_doc`, { method: 'POST', body: fd });
          const uploadData = await uploadResp.json().catch(() => null);
          if (uploadResp.ok && uploadData && uploadData.url) {
            uploadedPath = uploadData.url;
            addSystemNotice(`Document uploaded successfully: ${attachedFile.name}`);
            break;
          }
          if (attempt === maxAttempts) {
            addSystemNotice(describeUploadFailure(langToSend, uploadData));
          }
        } catch (err) {
          console.error('Document upload error', err);
          if (attempt === maxAttempts) {
            addSystemNotice(`Upload error: ${String(err).slice(0, 100)}. Using text only.`);
          }
        }
      }
    }

    // Show user message (text or note about uploaded file)
    const displayText = text || `📎 ${attachedFile ? attachedFile.name : ''}`;
    addUserMessage(displayText, langToSend);

    userInput.value = '';
    userInput.style.height = 'auto';
    sendBtn.disabled = true;
    isSending = true;

    const loadingId = addLoadingMessage();

    try {
      if (!String(text || '').trim() && !uploadedPath && attachedFile) {
        removeLoadingMessage(loadingId);
        addAssistantMessage({
          answer: messageWhenUploadFailedNoText(langToSend),
          urduAnswer: '',
          citations: [],
        });
        return;
      }

      const payload = { query: text, history: buildHistoryForRequest(), language: langToSend };
      if (uploadedPath) payload.document = uploadedPath;

      const response = await fetch(`${API_BASE}/api/query`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });

      const data = await response.json().catch(() => null);
      if (!response.ok || !data) {
        const hint =
          (data && (data.message || data.answer)) ||
          (data && typeof data.error === 'string' ? data.error : '') ||
          '';
        throw new Error(hint || `HTTP ${response.status}`);
      }

      removeLoadingMessage(loadingId);
      const languageUsed = langToSend;
      addAssistantMessage(
        {
          answer: data.answer || 'No answer returned.',
          urduAnswer: data.urdu_answer || '',
          citations: Array.isArray(data.citations) ? data.citations : [],
        },
        languageUsed,
      );

      if (Array.isArray(data.citations) && data.citations.length) {
        updateSidebarReferences(data.citations);
      }
    } catch (err) {
      console.error(err);
      removeLoadingMessage(loadingId);
      const m = err && err.message ? String(err.message).trim() : '';
      const useServer =
        m &&
        m.length < 450 &&
        !/^http \d+$/i.test(m) &&
        !/^request_failed_/i.test(m);
      addAssistantMessage({
        answer: useServer ? m : friendlyChatError(langToSend),
        urduAnswer: '',
        citations: [],
      });
    } finally {
      // Clear the attached file after attempting to send
      clearAttachment();
      isSending = false;
      onInputChanged();
    }
  }

  function onInputChanged() {
    userInput.style.height = 'auto';
    userInput.style.height = `${userInput.scrollHeight}px`;
    sendBtn.disabled = !String(userInput.value || '').trim() && !attachedFile;
  }

  userInput.addEventListener('input', onInputChanged);

  userInput.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      // Allow sending when there's text or an attached file
      if (String(userInput.value || '').trim() || attachedFile) sendMessage();
    }
  });

  sendBtn.addEventListener('click', sendMessage);

  if (newChatBtn) {
    newChatBtn.addEventListener('click', () => {
      startNewChat();
    });
  }

  if (savedNewChatBtn) {
    savedNewChatBtn.addEventListener('click', () => {
      startNewChat();
    });
  }

  document.querySelectorAll('.suggestion-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      userInput.value = btn.textContent || '';
      onInputChanged();
      sendMessage();
    });
  });

  wireSidebar();

  // Language toggle wiring
  languageButtons.forEach((btn) => {
    if (!(btn instanceof HTMLButtonElement)) return;
    btn.addEventListener('click', () => {
      const lang = btn.getAttribute('data-lang') || 'en';
      setLanguage(lang);
      userInput.focus();
    });
  });
  setLanguage('en');

  // Voice Mode / Speech Recognition (Web Speech API)
  const voiceToggleBtn = document.getElementById('voice-mode-toggle');
  const micBtn = document.getElementById('mic-record-btn');
  // Single Create Account button in navbar (no guest menu/upload)
  const createAccountBtn = document.getElementById('create-account-btn');
  const signupModal = document.getElementById('signup-modal');
  const signupName = document.getElementById('signup-name');
  const signupEmail = document.getElementById('signup-email');
  const signupPassword = document.getElementById('signup-password');
  const signupCancel = document.getElementById('signup-cancel');
  const signupSubmit = document.getElementById('signup-submit');
  const signupAvatarInput = document.getElementById('signup-avatar-input');
  const signupAvatarUploadBtn = document.getElementById('signup-avatar-upload-btn');
  const signupAvatarClear = document.getElementById('signup-avatar-clear');
  const signupAvatarPreview = document.getElementById('signup-avatar-preview');
  const signupAvatarPlaceholder = document.getElementById('signup-avatar-placeholder');
  let voiceModeEnabled = true; // default UI enabled; microphone WILL NOT auto-start (requires user gesture)
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition || null;
  let recognition = null;
  // Flag set when an error occurred during the current recognition session
  let recognitionErrorDuringSession = false;
  let recognizing = false;
  let mediaRecorder = null;
  let mediaChunks = [];
  let mediaStream = null;
  let mediaRecordTimer = null;
  const MEDIA_RECORD_MAX_MS = 15000; // 15s max
  const voiceConfirmEl = document.getElementById('voice-confirm');
  const voiceConfirmSend = document.getElementById('voice-confirm-send');
  const voiceConfirmCancel = document.getElementById('voice-confirm-cancel');
  let voiceAutoSendTimer = null;
  let lastDetectedLang = null; // 'en' | 'ur' | 'roman_ur'
  let pendingSignupAvatar = '';

  // Attachment controls (paperclip)
  const attachBtn = document.querySelector('button[aria-label="Attach"]');
  const attachInput = document.getElementById('attach-input');
  const attachmentPreview = document.getElementById('attachment-preview');

  function buildHistoryForRequest() {
    // Keep payload compact to reduce perceived lag on longer chats.
    return history
      .slice(-MAX_HISTORY_MESSAGES)
      .map((m) => ({
        role: m && m.role === 'assistant' ? 'assistant' : 'user',
        content: String((m && m.content) || ''),
      }));
  }

  function updateVoiceToggleUI() {
    if (!voiceToggleBtn) return;
    voiceToggleBtn.classList.toggle('bg-[#1E5D3F]', voiceModeEnabled);
    voiceToggleBtn.classList.toggle('text-white', voiceModeEnabled);
    voiceToggleBtn.classList.toggle('shadow-md', voiceModeEnabled);
  }

  function updateMicUI() {
    if (!micBtn) return;
    // Visual hint that voice mode is enabled and mic is ready to be used
    micBtn.classList.toggle('bg-slate-100', voiceModeEnabled && !recognizing);
    micBtn.classList.toggle('text-[#1E5D3F]', voiceModeEnabled && !recognizing);
    micBtn.setAttribute('aria-pressed', String(voiceModeEnabled));
  }

  function setGuestAvatar(url) {
    try {
      if (!url) return;
      // Update the Create Account button to show avatar when available
      if (createAccountBtn) {
        createAccountBtn.innerHTML = `<img src="${url}" alt="avatar" class="w-8 h-8 rounded-full object-cover" /><span class="ml-2 text-sm font-bold">Account</span>`;
      }
    } catch (__) {}
  }

  function setSignupAvatar(url) {
    pendingSignupAvatar = url || '';
    try {
      if (signupAvatarPreview) {
        if (pendingSignupAvatar) {
          signupAvatarPreview.src = pendingSignupAvatar;
          signupAvatarPreview.classList.remove('hidden');
        } else {
          signupAvatarPreview.removeAttribute('src');
          signupAvatarPreview.classList.add('hidden');
        }
      }
      if (signupAvatarPlaceholder) {
        signupAvatarPlaceholder.classList.toggle('hidden', Boolean(pendingSignupAvatar));
      }
      if (signupAvatarClear) {
        signupAvatarClear.classList.toggle('hidden', !pendingSignupAvatar);
      }
    } catch (__) {}
  }

  function openSignupModal() {
    if (!signupModal) return;
    signupModal.classList.remove('hidden');
    setSignupAvatar(localStorage.getItem('guest_avatar') || '');
    try { if (signupName) signupName.focus(); } catch (__) {}
  }

  function closeSignupModal() {
    if (!signupModal) return;
    signupModal.classList.add('hidden');
  }

  // no guest dropdown menu — creation happens through the modal

  function initSpeechRecognition() {
    if (!SpeechRecognition) return;
    recognition = new SpeechRecognition();
    recognition.continuous = false;
    recognition.interimResults = true;
    recognition.maxAlternatives = 1;
    // Default: prefer user's selected language; otherwise use English for mixed/roman Urdu.
    recognition.lang = currentLanguage === 'ur' ? 'ur-PK' : 'en-US';

    recognition.onstart = () => {
      recognizing = true;
      recognitionErrorDuringSession = false;
      if (micBtn) {
        micBtn.classList.add('bg-rose-500', 'text-white');
        micBtn.innerHTML = '<i class="fa-solid fa-stop text-lg"></i>';
      }
      // clear any previous voice-send confirmation when starting a new recording
      try {
        if (voiceConfirmEl) voiceConfirmEl.classList.add('hidden');
        if (voiceAutoSendTimer) { clearTimeout(voiceAutoSendTimer); voiceAutoSendTimer = null; }
        lastDetectedLang = null;
      } catch (__) {}
      userInput.placeholder = 'Listening...';
    };

    recognition.onresult = (evt) => {
      let interim = '';
      let final = '';
      for (let i = evt.resultIndex; i < evt.results.length; ++i) {
        if (evt.results[i].isFinal) final += evt.results[i][0].transcript;
        else interim += evt.results[i][0].transcript;
      }
      const textNow = (final || interim).trim();
      userInput.value = textNow;
      onInputChanged();

      // Use shared language detector
      lastDetectedLang = detectLanguageFromText(textNow);
      try {
        const txtEl = document.getElementById('voice-confirm-text');
        if (txtEl && lastDetectedLang) {
          const label = lastDetectedLang === 'ur' ? 'Urdu' : lastDetectedLang === 'roman_ur' ? 'Roman Urdu' : 'English';
          txtEl.textContent = `Send voice input? (detected: ${label})`;
        }
      } catch (__) {}
    };

    recognition.onerror = (e) => {
      // Keep error handling concise to avoid spamming the console with full event objects.
      const code = (e && (e.error || e.type)) ? (e.error || e.type) : 'unknown';
      recognitionErrorDuringSession = true;

      // Handle common errors quietly and provide a useful fallback where possible.
      if (code === 'network' || code === 'service-not-allowed' || code === 'not-allowed') {
        addSystemNotice('Speech recognition service unavailable — using local audio fallback.');
        try { recognition.abort(); } catch (__) {}
        recognition = null;
        // Fallback to MediaRecorder-based transcription
        startMediaRecorder();
        return;
      }

      if (code === 'no-speech' || code === 'aborted' || code === 'audio-capture') {
        // User likely didn't speak or audio capture failed — show a gentle notice.
        addSystemNotice(code === 'no-speech' ? 'No speech detected. Try again.' : 'Microphone capture failed.');
        return;
      }

      // Other errors: warn concisely (avoid logging the full event object)
      console.warn('SpeechRecognition error:', code);
      addSystemNotice('Speech recognition error — ' + code);
    };

    recognition.onend = () => {
      recognizing = false;
      if (micBtn) {
        micBtn.classList.remove('bg-rose-500', 'text-white');
        micBtn.innerHTML = '<i class="fa-solid fa-microphone text-lg"></i>';
      }
      userInput.placeholder = 'Type your question here...';

      const text = String(userInput.value || '').trim();
      // If an error occurred during recognition, do not auto-send the possibly incomplete transcript.
      if (recognitionErrorDuringSession) {
        recognitionErrorDuringSession = false;
        return;
      }

      if (!text) return;

      // Show a small confirmation so the input is not immediately cleared.
      if (voiceConfirmEl) {
        voiceConfirmEl.classList.remove('hidden');
        // clear any previous timer
        if (voiceAutoSendTimer) {
          clearTimeout(voiceAutoSendTimer);
          voiceAutoSendTimer = null;
        }
        voiceAutoSendTimer = setTimeout(() => {
          hideVoiceConfirm();
          // Respect user's selected language; do not override with detection.
          sendMessage(currentLanguage);
        }, 2000);
      } else {
        // Fallback: send immediately
        sendMessage(currentLanguage);
      }
    };
  }

  function startRecognition() {
    if (!SpeechRecognition) {
      // Fallback to MediaRecorder -> /api/transcribe
      startMediaRecorder();
      return;
    }
    // If the browser is offline, avoid starting cloud-based SpeechRecognition.
    try {
      if (typeof navigator !== 'undefined' && navigator && navigator.onLine === false) {
        addSystemNotice('Offline — using local audio fallback.');
        startMediaRecorder();
        return;
      }
    } catch (__){ }
    if (!recognition) initSpeechRecognition();
    recognition.lang = currentLanguage === 'ur' ? 'ur-PK' : 'en-US';
    try {
      recognition.start();
    } catch (err) {
      console.error('recognition.start error', err);
      // If recognition fails to start, fallback to MediaRecorder
      startMediaRecorder();
    }
  }

  function stopRecognition() {
    if (recognition && recognizing) recognition.stop();
  }

  // MediaRecorder fallback for browsers without Web Speech API or when recognition fails.
  async function startMediaRecorder() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      addSystemNotice('Microphone capture not supported in this browser.');
      return;
    }

    try {
      mediaStream = await navigator.mediaDevices.getUserMedia({ audio: true });
      mediaChunks = [];
      mediaRecorder = new MediaRecorder(mediaStream);

      mediaRecorder.ondataavailable = (e) => {
        if (e.data && e.data.size) mediaChunks.push(e.data);
      };

      mediaRecorder.onstop = async () => {
        try {
          const blob = new Blob(mediaChunks, { type: mediaChunks[0]?.type || 'audio/webm' });
          mediaChunks = [];
          addSystemNotice('Uploading audio for transcription...');

          const fd = new FormData();
          fd.append('file', blob, 'recording.webm');

          const resp = await fetch(`${API_BASE}/api/transcribe?wait=true`, { method: 'POST', body: fd });
          const data = await resp.json().catch(() => null);
          if (resp.ok && data) {
            const txt = data.text || (data.mirror && (data.mirror.text || data.mirror.result)) || '';
            if (txt) {
              userInput.value = String(txt || '').trim();
              onInputChanged();
              // Respect user's selected language; do not override with detection.
              sendMessage(currentLanguage);
            } else {
              addSystemNotice('No transcription result returned.');
            }
          } else {
            addSystemNotice('Transcription failed.');
          }
        } catch (err) {
          console.error('MediaRecorder onstop error', err);
          addSystemNotice('Audio upload/transcription error.');
        } finally {
          try {
            if (mediaStream) mediaStream.getTracks().forEach((t) => t.stop());
          } catch (__) {}
          mediaStream = null;
          mediaRecorder = null;
        }
      };

      // UI
      if (micBtn) {
        micBtn.classList.add('bg-rose-500', 'text-white');
        micBtn.innerHTML = '<i class="fa-solid fa-stop text-lg"></i>';
      }

      mediaRecorder.start();
      // Auto stop after max duration
      if (mediaRecordTimer) clearTimeout(mediaRecordTimer);
      mediaRecordTimer = setTimeout(() => {
        try { if (mediaRecorder && mediaRecorder.state !== 'inactive') mediaRecorder.stop(); } catch (__) {}
      }, MEDIA_RECORD_MAX_MS);
    } catch (err) {
      console.error('startMediaRecorder failed', err);
      addSystemNotice('Cannot access microphone for recording.');
    }
  }

  function stopMediaRecorder() {
    try {
      if (mediaRecordTimer) { clearTimeout(mediaRecordTimer); mediaRecordTimer = null; }
      if (mediaRecorder && mediaRecorder.state !== 'inactive') mediaRecorder.stop();
      if (micBtn) {
        micBtn.classList.remove('bg-rose-500', 'text-white');
        micBtn.innerHTML = '<i class="fa-solid fa-microphone text-lg"></i>';
      }
    } catch (err) {
      console.error('stopMediaRecorder', err);
    }
  }

  if (voiceToggleBtn) {
    voiceToggleBtn.addEventListener('click', (e) => {
      e.preventDefault();
      e.stopPropagation();
      voiceModeEnabled = !voiceModeEnabled;
      updateVoiceToggleUI();
      addSystemNotice(voiceModeEnabled ? 'Voice Mode enabled' : 'Voice Mode disabled');
    });
  }

  if (createAccountBtn) {
    createAccountBtn.addEventListener('click', (e) => {
      e.preventDefault();
      e.stopPropagation();
      openSignupModal();
    });
  }

  // guest avatar upload removed (handled via signup modal only)

  // Create account flow
  // inline create account buttons opened the signup modal earlier — handled below

  if (inlineCreateAccountBtn) {
    inlineCreateAccountBtn.addEventListener('click', (e) => {
      e.preventDefault();
      e.stopPropagation();
      openSignupModal();
    });
  }

  if (signupAvatarUploadBtn) {
    signupAvatarUploadBtn.addEventListener('click', (e) => {
      e.preventDefault();
      e.stopPropagation();
      if (signupAvatarInput) signupAvatarInput.click();
    });
  }

  if (signupAvatarClear) {
    signupAvatarClear.addEventListener('click', (e) => {
      e.preventDefault();
      e.stopPropagation();
      setSignupAvatar('');
      try { if (signupAvatarInput) signupAvatarInput.value = ''; } catch (__) {}
    });
  }

  async function uploadAvatarFile(file) {
    if (!file) throw new Error('missing_file');
    // First try multipart/form-data upload
    try {
      const fd = new FormData();
      fd.append('file', file, file.name || 'avatar');
      const resp = await fetch(`${API_BASE}/api/guest/upload`, { method: 'POST', body: fd });
      const data = await resp.json().catch(() => null);
      if (resp.ok && data && data.url) return data.url;
      // If server responded but without url, throw to trigger fallback
      const err = (data && (data.error || data.message)) || `status_${resp.status}`;
      throw new Error(String(err));
    } catch (err) {
      // Fallback: try base64 JSON upload
      try {
        const b64 = await new Promise((res, rej) => {
          const fr = new FileReader();
          fr.onload = () => res(fr.result);
          fr.onerror = rej;
          fr.readAsDataURL(file);
        });
        const resp2 = await fetch(`${API_BASE}/api/guest/upload_base64`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ filename: file.name || 'avatar', data: b64 }) });
        const data2 = await resp2.json().catch(() => null);
        if (resp2.ok && data2 && data2.url) return data2.url;
        const err2 = (data2 && (data2.error || data2.message)) || `status_${resp2.status}`;
        throw new Error(String(err2));
      } catch (err2) {
        // rethrow original or fallback error
        throw err2 || err;
      }
    }
  }

  if (signupAvatarInput) {
    signupAvatarInput.addEventListener('change', async () => {
      const file = signupAvatarInput.files && signupAvatarInput.files[0];
      if (!file) return;
      try {
        const url = await uploadAvatarFile(file);
        localStorage.setItem('guest_avatar', url);
        setGuestAvatar(url);
        setSignupAvatar(url);
      } catch (err) {
        console.error('Signup avatar upload error', err);
        addSystemNotice('Profile photo upload failed. Please try a smaller image (under 8MB).');
      } finally {
        try { signupAvatarInput.value = ''; } catch (__) {}
      }
    });
  }

  if (signupCancel) {
    signupCancel.addEventListener('click', (e) => {
      e.preventDefault();
      e.stopPropagation();
      closeSignupModal();
    });
  }

  if (signupSubmit) {
    signupSubmit.addEventListener('click', async (e) => {
      e.preventDefault();
      e.stopPropagation();
      const name = signupName ? String(signupName.value || '').trim() : '';
      const email = signupEmail ? String(signupEmail.value || '').trim() : '';
      const password = signupPassword ? String(signupPassword.value || '') : '';
      let avatar = pendingSignupAvatar || localStorage.getItem('guest_avatar') || '';
      if (!name || !email || !password) {
        addSystemNotice('Please fill name, email, and password.');
        return;
      }
      try {
        // If user selected an image but it hasn't been uploaded yet, upload now.
        if (!avatar && signupAvatarInput && signupAvatarInput.files && signupAvatarInput.files.length) {
          try {
            const url = await uploadAvatarFile(signupAvatarInput.files[0]);
            avatar = url;
            localStorage.setItem('guest_avatar', url);
            setGuestAvatar(url);
          } catch (err) {
            console.error('Avatar upload before signup failed', err);
            addSystemNotice('Profile photo upload failed. Account creation continues without photo.');
            avatar = '';
          }
        }
        const resp = await fetch(`${API_BASE}/api/signup`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name, email, password, avatar }) });
        const data = await resp.json().catch(() => null);
        if (resp.ok && data && data.user) {
          localStorage.setItem('current_user', JSON.stringify(data.user));
          try {
            if (createAccountBtn) {
              const avatarHtml = data.user.avatar ? `<img src="${data.user.avatar}" alt="avatar" class="w-8 h-8 rounded-full object-cover" />` : '<i class="fa-solid fa-user text-white"></i>';
              createAccountBtn.innerHTML = `${avatarHtml}<span class="ml-2 text-sm font-bold">${data.user.name}</span>`;
            }
            if (data.user.avatar) setGuestAvatar(data.user.avatar);
          } catch (__) {}
          addSystemNotice('Account created. You are now signed in.');
          closeSignupModal();
        } else {
          if (data && data.error === 'email_exists') addSystemNotice('Email already in use.');
          else addSystemNotice('Account creation failed.');
        }
      } catch (err) {
        console.error('Signup error', err);
        addSystemNotice('Account creation failed.');
      }
    });
  }

  // global click handler for other UI elements (guest menu removed)

  if (micBtn) {
    micBtn.addEventListener('click', (e) => {
      e.preventDefault();
      e.stopPropagation();
      if (recognizing) stopRecognition();
      else if (mediaRecorder && mediaRecorder.state !== 'inactive') stopMediaRecorder();
      else startRecognition();
    });
  }

  // Attachment button wiring: open hidden file input
  if (attachBtn) {
    attachBtn.addEventListener('click', (e) => {
      e.preventDefault();
      e.stopPropagation();
      try { if (attachInput) attachInput.click(); } catch (__) {}
    });
  }

  // Handle file selection for chat attachments
  if (attachInput) {
    attachInput.addEventListener('change', (e) => {
      const file = attachInput.files && attachInput.files[0];
      if (!file) return;
      const name = String(file.name || '');
      const ext = name.includes('.') ? name.slice(name.lastIndexOf('.') + 1).toLowerCase() : '';
      const allowed = ['pdf', 'doc', 'docx', 'jpg', 'jpeg', 'png', 'txt'];
      if (!allowed.includes(ext)) {
        addSystemNotice('Unsupported file type. Allowed: PDF, DOC, JPG, PNG, TXT');
        try { attachInput.value = ''; } catch (__) {}
        return;
      }

      attachedFile = file;

      if (attachmentPreview) {
        attachmentPreview.classList.remove('hidden');
        try { if (attachedObjectUrl) { URL.revokeObjectURL(attachedObjectUrl); attachedObjectUrl = null; } } catch (__) {}
        if (['jpg', 'jpeg', 'png'].includes(ext)) {
          try { attachedObjectUrl = URL.createObjectURL(file); } catch (__) { attachedObjectUrl = null; }
          attachmentPreview.innerHTML = `<div class="w-10 h-10 rounded-md overflow-hidden"><img src="${attachedObjectUrl || ''}" class="w-full h-full object-cover"/></div><div class="text-sm font-medium text-slate-700 max-w-[180px] truncate">${escapeHtml(file.name)}</div><button id="remove-attachment" class="ml-2 p-1 text-slate-400 hover:text-rose-500" type="button"><i class="fa-solid fa-xmark"></i></button>`;
        } else {
          attachmentPreview.innerHTML = `<div class="px-3 py-2 rounded-md bg-slate-50 border border-slate-100 text-sm font-medium text-slate-700 max-w-[220px] truncate">${escapeHtml(file.name)}</div><button id="remove-attachment" class="ml-2 p-1 text-slate-400 hover:text-rose-500" type="button"><i class="fa-solid fa-xmark"></i></button>`;
        }

        const rem = document.getElementById('remove-attachment');
        if (rem) {
          rem.addEventListener('click', (ev) => { ev.preventDefault(); clearAttachment(); });
        }
      }

      onInputChanged();
    });
  }

  // Apply initial UI settings: voice mode enabled (UI only), init recognition object, and make right sidebar visible
  try {
    // Initialize recognition instance (do not auto-start microphone)
    if (SpeechRecognition && !recognition) {
      initSpeechRecognition();
    }
  } catch (__) {}

  // Load and render document list for the right sidebar (single-select tabs)
  let referenceDocs = [];
  const selectedRefCategories = new Set(['law_sections']);

  async function loadReferenceDocs() {
    try {
      const resp = await fetch(`${API_BASE}/api/docs`);
      const data = await resp.json().catch(() => null);
      if (!data || !Array.isArray(data.docs)) {
        return;
      }
      referenceDocs = data.docs || [];
      // render initial selection
      renderRefDocs();
      wireRefTabs();
    } catch (err) {
      console.error('Failed to load docs', err);
    }
  }

  function renderRefDocs() {
    const list = document.getElementById('legal-references-list');
    if (!list) return;
    const cats = Array.from(selectedRefCategories);
    const docs = (referenceDocs || []).filter((d) => cats.includes(String(d.category || 'law_sections')));
    if (!docs.length) {
      list.innerHTML = '<div class="p-4 rounded-2xl bg-slate-50 text-slate-500">No documents available.</div>';
      return;
    }

    const html = docs
      .slice(0, 10)
      .map((d) => {
        const safeLabel = escapeHtml(d.label || 'Document');
        const safeDesc = escapeHtml((d.path || '').split('/').slice(-2, -1).join(' ') || 'Relevant local document');
        const href = '/' + encodeURI(String(d.path || '')).replace(/#/g, '%23');
        return `
          <div class="group p-5 rounded-2xl bg-emerald-50/30 border border-emerald-100 hover:border-emerald-200 transition-all cursor-pointer shadow-sm shadow-emerald-900/5">
            <div class="flex justify-between items-start mb-3">
              <h4 class="font-extrabold text-[13px] text-slate-800">${safeLabel}</h4>
              <div class="w-10 h-10 rounded-xl bg-white flex items-center justify-center text-[#1E5D3F] shadow-sm transform group-hover:scale-110 transition-all">
                <i class="fa-regular fa-file-lines text-lg"></i>
              </div>
            </div>
            <p class="text-[11px] text-slate-500 font-medium line-clamp-2 mb-3 leading-relaxed">${safeDesc}</p>
            <div class="flex items-center justify-between">
              <button data-open-doc="${escapeHtml(d.path || '')}" class="text-[11px] font-extrabold text-[#1E5D3F] uppercase tracking-wider hover:underline">Read More ↗</button>
              <a href="${href}" target="_blank" rel="noreferrer" class="text-[11px] text-slate-400">Open file</a>
            </div>
          </div>
        `;
      })
      .join('');

    list.innerHTML = html;
  }

  function wireRefTabs() {
    try {
      const tabs = document.querySelectorAll('#refs-tabs [data-cat]');
      tabs.forEach((btn) => {
        // initialize classes based on selectedRefCategories
        const cat0 = btn.getAttribute('data-cat') || 'law_sections';
        const isActiveInit = selectedRefCategories.has(cat0);
        btn.classList.toggle('text-[#1E5D3F]', isActiveInit);
        btn.classList.toggle('text-slate-400', !isActiveInit);
        btn.classList.toggle('border-b-2', isActiveInit);
        if (isActiveInit) btn.classList.add('border-[#1E5D3F]');

        btn.addEventListener('click', () => {
          const cat = btn.getAttribute('data-cat') || 'law_sections';
          // single-select behavior: only show the clicked category
          selectedRefCategories.clear();
          selectedRefCategories.add(cat);

          tabs.forEach((b) => {
            const c = b.getAttribute('data-cat') || 'law_sections';
            const isActive = selectedRefCategories.has(c);
            b.classList.toggle('text-[#1E5D3F]', isActive);
            b.classList.toggle('text-slate-400', !isActive);
            b.classList.toggle('border-b-2', isActive);
            if (isActive) b.classList.add('border-[#1E5D3F]');
            else b.classList.remove('border-[#1E5D3F]');
          });

          renderRefDocs();
        });
      });
    } catch (__) {}
  }

  // Handle clicks on Read More / Open file
  try {
    const list = document.getElementById('legal-references-list');
    if (list) {
      list.addEventListener('click', (e) => {
        const btn = (e.target && e.target.closest && e.target.closest('[data-open-doc]')) || null;
        if (!btn) return;
        const p = btn.getAttribute('data-open-doc');
        if (!p) return;
        const href = '/' + String(p).replace(/\\/g, '/');
        window.open(href, '_blank');
      });
    }
  } catch (__) {}

  // Kick off loading the docs list for the sidebar
  try {
    loadReferenceDocs();
  } catch (__) {}

  // Update UI to reflect default voice mode enabled
  try {
    updateVoiceToggleUI();
    updateMicUI();
    updateGuestUserUI();
    addSystemNotice('Voice Mode enabled — click the microphone to start recording.');
  } catch (__) {}

  // Ensure the right-hand Legal References panel is visible where possible
  try {
    const right = document.getElementById('right-sidebar');
    if (right) {
      right.classList.remove('hidden');
      right.classList.add('block');
    }
  } catch (__) {}

  // --- Reference modal helpers ---
  function showReferenceModal(title, html) {
    try {
      const modal = document.getElementById('ref-modal');
      const t = document.getElementById('ref-modal-title');
      const body = document.getElementById('ref-modal-body');
      if (t) t.textContent = title || 'Reference';
      if (body) body.innerHTML = html || '<div class="text-slate-500">No content available.</div>';
      if (modal) modal.classList.remove('hidden');
      // make sure modal is focusable
      setTimeout(() => {
        try {
          if (body) body.scrollTop = 0;
        } catch (__) {}
      }, 10);
    } catch (__) {}
  }

  function hideReferenceModal() {
    try {
      const modal = document.getElementById('ref-modal');
      if (modal) modal.classList.add('hidden');
    } catch (__) {}
  }

  const refModalClose = document.getElementById('ref-modal-close');
  if (refModalClose) refModalClose.addEventListener('click', () => hideReferenceModal());

  async function fetchReferenceForTitle(title) {
    if (!title) return showReferenceModal('Reference', '<div class="text-slate-500">No title provided.</div>');
    showReferenceModal(title, '<div class="text-slate-500">Loading…</div>');
    try {
      const resp = await fetch(`${API_BASE}/api/query`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ query: title, history: [], language: currentLanguage }),
      });
      const data = await resp.json().catch(() => null);
      if (!resp.ok || !data) {
        return showReferenceModal(title, '<div class="text-rose-600">No results found.</div>');
      }

      // Respect user's selected language for modal rendering.
      const langUsed = currentLanguage;
      let contentHtml = '';
      if (langUsed === 'ur') {
        contentHtml += `<div class="urdu-text text-right" dir="rtl">${escapeHtml(String(data.urdu_answer || data.answer || ''))}</div>`;
      } else {
        contentHtml += formatAssistantText(String(data.answer || data.urdu_answer || ''));
      }

      if (Array.isArray(data.citations) && data.citations.length) {
        contentHtml += '<div class="mt-6"><h4 class="font-extrabold text-slate-800 mb-2">References</h4><div class="flex flex-wrap gap-2">';
        for (const c of data.citations.slice(0, 8)) {
          const { label, href } = buildCitationLink(c);
          const safeLabel = escapeHtml(label || 'Reference');
          if (href) contentHtml += `<a href="${href}" target="_blank" rel="noreferrer" class="px-3 py-1 rounded bg-emerald-50 text-emerald-700">${safeLabel}</a>`;
          else contentHtml += `<span class="px-3 py-1 rounded bg-slate-50 text-slate-600">${safeLabel}</span>`;
        }
        contentHtml += '</div></div>';
      }

      showReferenceModal(title, contentHtml);
    } catch (err) {
      showReferenceModal(title, `<div class="text-rose-600">Error: ${escapeHtml(String(err))}</div>`);
    }
  }

  // Attach click handlers to right-sidebar anchors that don't point to files.
  try {
    const right = document.getElementById('right-sidebar');
    if (right) {
      right.querySelectorAll('a').forEach((a) => {
        const href = a.getAttribute('href') || '';
        // Only intercept anchors that don't navigate to an actual file (keep real links intact)
        if (href && href !== '#' && !href.startsWith('/')) return;
        a.addEventListener('click', (e) => {
          e.preventDefault();
          const group = a.closest('.group') || a.closest('div');
          let titleEl = null;
          if (group) titleEl = group.querySelector('h4, h5, h3');
          const title = titleEl ? String(titleEl.textContent || '').trim() : (a.textContent || 'Reference');
          fetchReferenceForTitle(title);
        });
      });
    }
  } catch (__) {}

  // Voice confirm helpers
  function hideVoiceConfirm(cancelled = false) {
    try {
      if (voiceConfirmEl) voiceConfirmEl.classList.add('hidden');
      if (voiceAutoSendTimer) {
        clearTimeout(voiceAutoSendTimer);
        voiceAutoSendTimer = null;
      }
    } catch (__) {}
    if (cancelled) {
      // keep the transcript in the input for manual editing
      userInput.focus();
    }
  }

  if (voiceConfirmSend) {
    voiceConfirmSend.addEventListener('click', () => {
      hideVoiceConfirm();
      // Respect user's selected language; do not override with detection.
      sendMessage(currentLanguage);
    });
  }

  if (voiceConfirmCancel) {
    voiceConfirmCancel.addEventListener('click', () => {
      hideVoiceConfirm(true);
    });
  }

  // On refresh: always start with a clean chat UI
  // (do not auto-restore the last conversation)
  // Restore guest avatar and user if present
  try {
    const av = localStorage.getItem('guest_avatar');
    if (av) setGuestAvatar(av);
    const cu = localStorage.getItem('current_user');
    if (cu) {
      try {
        const u = JSON.parse(cu);
        if (u && u.name) {
          try {
            if (createAccountBtn) {
              const avatarHtml = u.avatar ? `<img src="${u.avatar}" alt="avatar" class="w-8 h-8 rounded-full object-cover" />` : '<i class="fa-solid fa-user text-white"></i>';
              createAccountBtn.innerHTML = `${avatarHtml}<span class="ml-2 text-sm font-bold">${u.name}</span>`;
            }
            if (u.avatar) setGuestAvatar(u.avatar);
          } catch (__) {}
        }
      } catch (__) {}
    }
  } catch (__) {}

  if (signupModal) {
    signupModal.addEventListener('click', (e) => {
      if (e.target === signupModal) closeSignupModal();
    });
  }

  startNewChat({ persistEmpty: false });
});
