/* Arogya Personal Companion • Frontend Controller */

let currentSessionId = null;
let currentUser = null;
let lastWaveformTick = 0;
let idleWaveformPhase = 0;
let groundingTimer = null;
let groundingRunning = false;
let groundingMode = "box";
let checkinMoodVal = 3;
let checkinStressVal = 2;

// Offline Voice & Audio Capture State (Phases 3-4)
let audioContext = null;
let activeMicStream = null;
let mediaRecorder = null;
let recordedChunks = [];
let isRecording = false;
let isVoiceModalActive = false;
let isMicMuted = false;
let isSpeakerEnabled = localStorage.getItem("arogya_offline_speaker") !== "0";
let voiceWebSocket = null;
let pcmSourceNode = null;
let pcmProcessorNode = null;
let pcmDummyGain = null;
let liveAnalyserSource = null;
let liveAnalyser = null;
let liveFreqData = null;
let liveStreamBubble = null;
let liveStreamTurnId = null;
let pendingVoiceTextTurnId = null;
let pendingVoiceTextBuf = "";
let liveAudioStartedTurnId = null;

// Gapless 24 kHz Web Audio Playback Queue (Phase 4)
let playbackGain = null;
let playbackAnalyser = null;
let playbackFreqData = null;
let nextPlaybackTime = 0;
let activePlaybackTurnId = null;
let minAcceptedTurnId = 0;
let activePlaybackSources = [];
let restTtsAbortController = null;
let lastSentPlaybackState = false;
let jitterTurnId = null;
let jitterQueue = [];
let jitterBufferedSec = 0;
let jitterTimer = null;
let jitterReleased = false;
let isAudioTurnActive = false;
let playbackStopDebounceTimer = null;

function apiFetch(url, options = {}) {
    options.credentials = "include";
    options.headers = options.headers || {};
    const token = localStorage.getItem("arogya_offline_token");
    if (token && !options.headers["Authorization"]) {
        options.headers["Authorization"] = `Bearer ${token}`;
    }
    return fetch(url, options);
}

function getActiveLanguagePref() {
    if (currentUser && currentUser.language_pref) {
        return currentUser.language_pref;
    }
    return localStorage.getItem("arogya_language_pref") || "auto";
}

function getEffectiveUiLang() {
    return window.ArogyaI18n ? window.ArogyaI18n.getUiLang(getActiveLanguagePref()) : "en";
}

async function saveLanguagePreference(pref) {
    const clean = ["auto", "en", "te", "ta", "hi"].includes(pref) ? pref : "auto";
    localStorage.setItem("arogya_language_pref", clean);
    if (currentUser) currentUser.language_pref = clean;
    const hdr = document.getElementById("langSelectHeader");
    if (hdr) hdr.value = clean;
    window.ArogyaI18n?.applyTranslations(clean);
    await apiFetch("/api/auth/preferences", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ language_pref: clean }),
    }).catch(() => null);
    if (voiceWebSocket && voiceWebSocket.readyState === WebSocket.OPEN) {
        voiceWebSocket.send(JSON.stringify({ type: "config", language_pref: clean }));
    }
}

function speakCrisisAloud() {
    const pref = getActiveLanguagePref();
    const uiLang = getEffectiveUiLang();
    const title = window.ArogyaI18n ? window.ArogyaI18n.t("crisis_title", pref) : "You are not alone.";
    const body = window.ArogyaI18n ? window.ArogyaI18n.t("crisis_body", pref) : "Call Tele-MANAS at 14416.";
    window.ArogyaI18n?.speakWithDeviceTts(`${title}. ${body}`, uiLang);
}

let onboardingStepIdx = 0;

function renderOnboardingStep() {
    const pref = getActiveLanguagePref();
    const i = onboardingStepIdx;
    const n = i + 1;
    const counter = document.getElementById("onboardStepCounter");
    const heading = document.getElementById("onboardStepHeading");
    const body = document.getElementById("onboardStepBody");
    const backBtn = document.getElementById("onboardBackBtn");
    const nextBtn = document.getElementById("onboardNextBtn");
    const dots = document.getElementById("onboardDots");
    if (counter) counter.textContent = `${n} / 4`;
    if (heading) heading.textContent = window.ArogyaI18n ? window.ArogyaI18n.t(`onboard_step_${n}_title`, pref) : `Step ${n}`;
    if (body) body.textContent = window.ArogyaI18n ? window.ArogyaI18n.t(`onboard_step_${n}_body`, pref) : "";
    if (backBtn) backBtn.style.visibility = i === 0 ? "hidden" : "visible";
    if (nextBtn) {
        nextBtn.textContent = window.ArogyaI18n
            ? window.ArogyaI18n.t(i >= 3 ? "onboard_done" : "onboard_next", pref)
            : (i >= 3 ? "Start Talking" : "Next");
    }
    if (dots) {
        dots.innerHTML = "";
        for (let k = 0; k < 4; k++) {
            const dot = document.createElement("span");
            dot.style.cssText = `width:8px; height:8px; border-radius:50%; background:${k === i ? "var(--text-primary)" : "var(--border-hover)"}; display:inline-block;`;
            dots.appendChild(dot);
        }
    }
}

function openOnboardingModal(startIdx = 0) {
    onboardingStepIdx = Math.max(0, Math.min(3, startIdx));
    renderOnboardingStep();
    document.getElementById("onboardingModal")?.classList.remove("hidden");
}

function closeOnboardingModal(markDone = true) {
    if (markDone) localStorage.setItem("arogya_onboard_done", "1");
    document.getElementById("onboardingModal")?.classList.add("hidden");
}

document.addEventListener("DOMContentLoaded", async () => {
    registerOfflineServiceWorker();
    initTheme();
    initNavigationAndModals();
    initAudioDevices();
    await loadCurrentUser();
    await loadSessions();
    startRibbonVisualizer();
    if (localStorage.getItem("arogya_onboard_done") !== "1") {
        openOnboardingModal(0);
    }
});

function registerOfflineServiceWorker() {
    if ("serviceWorker" in navigator) {
        navigator.serviceWorker.register("/sw.js").catch(() => {});
    }
}

function initTheme() {
    const saved = localStorage.getItem("arogya_offline_theme") || "dark";
    document.documentElement.setAttribute("data-theme", saved);
    const themeBtn = document.getElementById("menuThemeBtn");
    if (themeBtn) {
        themeBtn.addEventListener("click", () => {
            const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
            document.documentElement.setAttribute("data-theme", next);
            localStorage.setItem("arogya_offline_theme", next);
            closeMenuDropdown();
        });
    }
}

async function loadCurrentUser() {
    try {
        const res = await apiFetch("/api/auth/me");
        const data = await res.json();
        currentUser = data.user;
        const isAuth = Boolean(data.authenticated);

        const signInBtn = document.getElementById("authSignInBtn");
        const profileWrap = document.getElementById("userProfileDropdown");
        const nameLabel = document.getElementById("userNameLabel");
        const avatarFallback = document.getElementById("userAvatarFallback");
        const popupName = document.getElementById("popupUserName");
        const popupAvatar = document.getElementById("popupUserAvatarFallback");
        const sideName = document.getElementById("sidebarUserName");
        const sideStatus = document.getElementById("sidebarUserEmail");
        const sideAvatar = document.getElementById("sidebarUserAvatar");
        const greeting = document.getElementById("welcomeUserGreeting");
        const compLabel = document.getElementById("menuCompanionNameLabel");
        const voiceLabel = document.getElementById("sidebarVoiceLabel");
        const menuVoiceLabel = document.getElementById("menuCurrentVoiceLabel");

        const displayName = (currentUser && currentUser.display_name) || "Guest Space";
        const initial = displayName.charAt(0).toUpperCase();
        const companionName = (currentUser && currentUser.companion_name) || "Arogya";
        const voiceLabelText = (currentUser && currentUser.voice_id === "en_male") ? "Indian English (Male)" : "Indian English (Female)";

        const popupEmail = document.getElementById("popupUserEmail");
        if (isAuth) {
            signInBtn?.classList.add("hidden");
            profileWrap?.classList.remove("hidden");
            if (nameLabel) nameLabel.textContent = displayName;
            if (avatarFallback) avatarFallback.textContent = initial;
            if (popupName) popupName.textContent = displayName;
            if (popupEmail) popupEmail.textContent = "Private profile on this device";
            if (popupAvatar) popupAvatar.textContent = initial;
            if (sideName) sideName.textContent = displayName;
            if (sideStatus) sideStatus.textContent = "Private on this device";
            if (sideAvatar) sideAvatar.textContent = initial;
            if (greeting) greeting.textContent = `Welcome back, ${displayName}`;
        } else {
            const guestComp = localStorage.getItem("arogya_guest_companion");
            const guestVoice = localStorage.getItem("arogya_guest_voice");
            if (guestComp && currentUser) currentUser.companion_name = guestComp;
            if (guestVoice && currentUser) currentUser.voice_id = guestVoice;
            signInBtn?.classList.remove("hidden");
            profileWrap?.classList.add("hidden");
            if (sideName) sideName.textContent = "Guest Space";
            if (sideStatus) sideStatus.textContent = "Sign in to save separately";
            if (sideAvatar) sideAvatar.textContent = "G";
            if (greeting) greeting.textContent = `Welcome to ${(currentUser && currentUser.companion_name) || companionName}`;
        }

        const effectiveComp = (currentUser && currentUser.companion_name) || companionName;
        const effectiveVoiceLabel = (currentUser && currentUser.voice_id === "en_male") ? "Indian English (Male)" : "Indian English (Female)";
        if (compLabel) compLabel.textContent = `Companion: ${effectiveComp}`;
        if (voiceLabel) voiceLabel.textContent = `Voice: ${effectiveVoiceLabel}`;
        if (menuVoiceLabel) menuVoiceLabel.textContent = `Voice: ${effectiveVoiceLabel}`;

        const langPref = (currentUser && currentUser.language_pref) || localStorage.getItem("arogya_language_pref") || "auto";
        localStorage.setItem("arogya_language_pref", langPref);
        const hdrLang = document.getElementById("langSelectHeader");
        if (hdrLang) hdrLang.value = langPref;
        window.ArogyaI18n?.applyTranslations(langPref);
        if (greeting && window.ArogyaI18n) {
            greeting.textContent = isAuth
                ? `${window.ArogyaI18n.t("welcome_back_prefix", langPref)} ${displayName}`
                : `${window.ArogyaI18n.t("welcome_to_prefix", langPref)} ${effectiveComp}`;
        }
    } catch (err) {
        console.warn("[!] Auth status load notice:", err);
    }
}

async function loadSessions() {
    try {
        const res = await apiFetch("/api/sessions");
        const data = await res.json();
        const sessions = data.sessions || [];
        renderSessionsList(sessions);
        if (!currentSessionId && sessions.length > 0) {
            await selectSession(sessions[0].session_id, sessions[0].title);
        }
    } catch (err) {
        console.warn("[!] Session list notice:", err);
    }
}

function renderSessionsList(sessions) {
    const listEl = document.getElementById("sessionsList");
    const countTag = document.getElementById("sessionCountTag");
    if (countTag) countTag.textContent = String(sessions.length);
    if (!listEl) return;

    listEl.innerHTML = "";
    sessions.forEach((sess) => {
        const item = document.createElement("div");
        item.className = `session-item ${sess.session_id === currentSessionId ? "active" : ""}`;

        const titleSpan = document.createElement("span");
        titleSpan.className = "session-item-title";
        titleSpan.textContent = sess.title || "Reflection";
        item.appendChild(titleSpan);

        const delBtn = document.createElement("button");
        delBtn.className = "session-del-btn";
        delBtn.type = "button";
        delBtn.textContent = "✕";
        delBtn.title = "Delete conversation";
        delBtn.addEventListener("click", async (e) => {
            e.stopPropagation();
            await apiFetch(`/api/sessions/${encodeURIComponent(sess.session_id)}`, { method: "DELETE" });
            if (currentSessionId === sess.session_id) {
                currentSessionId = null;
                resetChatToWelcome();
            }
            await loadSessions();
        });
        item.appendChild(delBtn);

        item.addEventListener("click", () => selectSession(sess.session_id, sess.title));
        listEl.appendChild(item);
    });
}

async function createNewSession() {
    const res = await apiFetch("/api/sessions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title: "New Conversation" }),
    });
    const data = await res.json();
    if (data.session) {
        currentSessionId = data.session.session_id;
        const titleEl = document.getElementById("currentSessionTitle");
        if (titleEl) titleEl.textContent = data.session.title;
        resetChatToWelcome();
        await loadSessions();
    }
}

async function selectSession(sessionId, title) {
    currentSessionId = sessionId;
    const titleEl = document.getElementById("currentSessionTitle");
    if (titleEl && title) titleEl.textContent = title;

    const res = await apiFetch(`/api/sessions/${encodeURIComponent(sessionId)}/messages`);
    const data = await res.json();
    const msgs = data.messages || [];
    const stream = document.getElementById("chatStream");
    if (!stream) return;

    if (msgs.length === 0) {
        resetChatToWelcome();
    } else {
        document.getElementById("chatWelcomeCard")?.classList.add("hidden");
        stream.querySelectorAll(".chat-msg").forEach((n) => n.remove());
        msgs.forEach((m) => appendChatBubble(m.role, m.text));
    }
    await refreshInsightsUI(sessionId);
    await loadSessions();
}

function resetChatToWelcome() {
    const stream = document.getElementById("chatStream");
    if (!stream) return;
    stream.querySelectorAll(".chat-msg").forEach((n) => n.remove());
    document.getElementById("chatWelcomeCard")?.classList.remove("hidden");
}

function appendChatBubble(role, text) {
    const stream = document.getElementById("chatStream");
    if (!stream) return null;
    document.getElementById("chatWelcomeCard")?.classList.add("hidden");
    const div = document.createElement("div");
    div.className = `chat-msg ${role === "user" ? "user" : "ai"}`;
    div.textContent = text;
    stream.appendChild(div);
    stream.scrollTop = stream.scrollHeight;
    return div;
}

function formatVocalPace(bpm) {
    if (bpm == null || Number.isNaN(Number(bpm))) return "";
    const n = Number(bpm);
    if (n >= 76) return "Faster vocal pace";
    if (n <= 67) return "Softer / slower pace";
    return "Steady voice pace";
}

function updateInsightsPanel(wellness, dominantState, evidence, extra = {}) {
    const score = typeof wellness === "number" ? Math.round(wellness) : 75;

    const numEl = document.getElementById("wellnessScoreNum");
    if (numEl) numEl.textContent = String(score);

    const circle = document.getElementById("scoreCircle");
    if (circle) {
        const circumference = 251.2;
        circle.style.strokeDashoffset = String(circumference - (score / 100) * circumference);
    }

    const domEl = document.getElementById("dominantEmotion");
    if (domEl) domEl.textContent = `Primary State: ${dominantState || "Calm"}`;

    const confEl = document.getElementById("confidenceBadge");
    const vBio = extra?.voice_biomarkers || null;
    if (confEl) {
        confEl.textContent = vBio ? "Signals: Words + Vocal Prosody" : "Signals: Words Grounded (Offline)";
    }

    const badgeEl = document.getElementById("wellnessBadge");
    if (badgeEl) {
        badgeEl.textContent = score >= 75 ? "Grounded & Balanced" : score >= 55 ? "Carrying Tension" : "Needs Gentle Support";
    }

    const listEl = document.getElementById("evidenceReasonsList");
    if (listEl) {
        listEl.innerHTML = "";

        if (vBio && (vBio.semitone_std !== null || vBio.bpm !== null || vBio.tone_label)) {
            const bioCard = document.createElement("div");
            bioCard.className = "voice-bio-card";
            const bioHead = document.createElement("div");
            bioHead.style.fontWeight = "600";
            bioHead.textContent = `Vocal Prosody: ${vBio.tone_label || "Captured"}`;
            const bioMeta = document.createElement("div");
            bioMeta.style.cssText = "font-size:11.5px; color:var(--text-secondary); margin-top:4px;";
            const semi = vBio.semitone_std != null ? `${Number(vBio.semitone_std).toFixed(2)} st` : "—";
            const pause = vBio.pause_ratio != null ? `${Math.round(Number(vBio.pause_ratio) * 100)}%` : "—";
            const pace = vBio.bpm != null ? formatVocalPace(vBio.bpm) : "—";
            const adj = vBio.vocal_adjustment ? ` (${vBio.vocal_adjustment > 0 ? "+" : ""}${vBio.vocal_adjustment} pts)` : "";
            bioMeta.textContent = `Pitch var ${semi} · Pauses ${pause} · ${pace}${adj}`;
            bioCard.append(bioHead, bioMeta);
            listEl.appendChild(bioCard);
        }

        if (extra?.summary_snippet) {
            const sumCard = document.createElement("div");
            sumCard.style.cssText = "font-size:12px; color:var(--text-secondary); margin-bottom:10px; line-height:1.45;";
            sumCard.textContent = `Summary: ${extra.summary_snippet}`;
            listEl.appendChild(sumCard);
        }

        const dims = Array.isArray(extra?.dimensions) && extra.dimensions.length > 0
            ? extra.dimensions
            : [
                "stress_tension",
                "worry_apprehension",
                "fatigue_exhaustion",
                "emotional_heaviness",
                "loneliness_isolation",
                "sleep_restlessness",
                "rumination_overwhelm",
            ].map((k) => ({
                key: k,
                label: k.replace(/_/g, " "),
                score: Number((evidence && evidence[k] && evidence[k].score) || 0),
                quote: (evidence && evidence[k] && evidence[k].quote) || "",
            }));

        dims.forEach((d) => {
            const row = document.createElement("div");
            row.className = "signal-dim-row";
            const head = document.createElement("div");
            head.className = "signal-dim-head";
            const lbl = document.createElement("span");
            lbl.textContent = d.label;
            const sc = document.createElement("span");
            sc.className = "tabular-num";
            sc.textContent = `${d.score || 0}/3`;
            head.append(lbl, sc);

            const bar = document.createElement("div");
            bar.className = "signal-bar-track";
            const fill = document.createElement("div");
            fill.className = "signal-bar-fill";
            fill.style.width = `${Math.max(d.score > 0 ? 18 : 0, Math.min(100, (Number(d.score || 0) / 3) * 100))}%`;
            bar.appendChild(fill);
            row.append(head, bar);

            if (d.score > 0 && d.quote) {
                const q = document.createElement("div");
                q.style.cssText = "font-size:11.5px; color:var(--text-secondary); font-style:italic; margin-top:4px;";
                q.textContent = `"${d.quote}"`;
                row.appendChild(q);
            }
            listEl.appendChild(row);
        });

        if (Array.isArray(extra?.strengths) && extra.strengths.length > 0) {
            const stBox = document.createElement("div");
            stBox.style.cssText = "font-size:12px; color:var(--text-secondary); margin-top:8px;";
            stBox.textContent = `Strengths noticed: ${extra.strengths.join(", ")}`;
            listEl.appendChild(stBox);
        }
    }
}

async function refreshInsightsUI(sessionId) {
    if (!sessionId) return;
    try {
        const res = await apiFetch(`/api/insights/${encodeURIComponent(sessionId)}`);
        if (!res.ok) return;
        const data = await res.json();
        updateInsightsPanel(data.overall_wellness, data.dominant_state, data.evidence, data);
    } catch (_) {}
}

window.handleQuickStarter = async function (text) {
    const input = document.getElementById("textInput");
    if (input) input.value = text;
    await submitTextChat();
};

async function submitTextChat() {
    const input = document.getElementById("textInput");
    const text = (input?.value || "").trim();
    if (!text) return;
    input.value = "";
    stopAllPlayback();
    ensurePlaybackGraph();

    if (!currentSessionId) {
        await createNewSession();
    }
    appendChatBubble("user", text);
    const pendingEl = appendChatBubble("ai", "Reflecting...");

    try {
        const res = await apiFetch("/api/chat/text", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                session_id: currentSessionId,
                text,
                language: getActiveLanguagePref(),
            }),
        });
        const data = await res.json();
        if (pendingEl) {
            pendingEl.textContent = data.reply_text || "I'm right here with you.";
        }
        if (data.language) {
            localStorage.setItem("arogya_detected_lang", data.language);
            if (getActiveLanguagePref() === "auto") {
                window.ArogyaI18n?.applyTranslations("auto");
            }
        }
        updateInsightsPanel(data.overall_wellness, data.dominant_state, data.evidence);
        await refreshInsightsUI(currentSessionId);
        if (data.conversation_title) {
            const titleEl = document.getElementById("currentSessionTitle");
            if (titleEl && (titleEl.textContent === "New Conversation" || titleEl.textContent === "Emotional Wellness Reflection")) {
                titleEl.textContent = data.conversation_title;
            }
        }
        if (data.is_crisis) {
            document.getElementById("crisisModal")?.classList.remove("hidden");
        }
        if (isSpeakerEnabled && data.reply_text) {
            if (data.tts_mode === "device" || (data.language && data.language !== "en")) {
                window.ArogyaI18n?.speakWithDeviceTts(data.reply_text, data.tts_lang || data.language);
            } else {
                playStreamingTTS(data.reply_text, data.dominant_state || "");
            }
        }
    } catch (_) {
        if (pendingEl) pendingEl.textContent = "I had trouble responding just now — try sending that again.";
    }
    await loadSessions();
}

function closeMenuDropdown() {
    document.getElementById("headerDropdownMenu")?.classList.add("hidden");
}

function initNavigationAndModals() {
    // Sidebar controls
    document.getElementById("mobileMenuBtn")?.addEventListener("click", () => document.getElementById("sidebar")?.classList.add("open"));
    document.getElementById("closeSidebarBtn")?.addEventListener("click", () => document.getElementById("sidebar")?.classList.remove("open"));
    document.getElementById("newSessionBtn")?.addEventListener("click", createNewSession);

    // User profile popup & sign out
    document.getElementById("userProfileBtn")?.addEventListener("click", (e) => {
        e.stopPropagation();
        document.getElementById("userProfilePopup")?.classList.toggle("hidden");
    });
    document.getElementById("userProfilePopup")?.addEventListener("click", (e) => {
        e.stopPropagation();
    });
    document.getElementById("signOutBtn")?.addEventListener("click", async () => {
        try {
            await apiFetch("/api/auth/logout", { method: "POST" });
        } catch (_) {}
        localStorage.removeItem("arogya_offline_token");
        currentUser = null;
        window.location.href = "/login";
    });
    document.getElementById("deleteAccountBtn")?.addEventListener("click", async () => {
        document.getElementById("userProfilePopup")?.classList.add("hidden");
        if (!currentUser) return;
        const ok = confirm(`Permanently delete local profile '${currentUser.display_name}' and all saved chats/memories?`);
        if (!ok) return;
        let pwd = null;
        if (currentUser.has_password) {
            pwd = prompt("Enter your Password / PIN to confirm permanent account deletion:");
            if (pwd === null) return;
        }
        try {
            const res = await apiFetch("/api/auth/profile/delete", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ password: pwd || null }),
            });
            if (!res.ok) {
                const err = await res.json().catch(() => ({}));
                alert(err.detail || "Could not delete account.");
                return;
            }
            localStorage.removeItem("arogya_offline_token");
            currentUser = null;
            window.location.href = "/login";
        } catch (_) {
            alert("Offline delete failed.");
        }
    });

    // Encrypted .arogya Profile Backup Export
    document.getElementById("exportBackupBtn")?.addEventListener("click", () => {
        document.getElementById("userProfilePopup")?.classList.add("hidden");
        document.getElementById("exportBackupError")?.classList.add("hidden");
        const input = document.getElementById("exportPassphraseInput");
        if (input) input.value = "";
        document.getElementById("exportBackupModal")?.classList.remove("hidden");
    });
    document.getElementById("closeExportBackupModalBtn")?.addEventListener("click", () => {
        document.getElementById("exportBackupModal")?.classList.add("hidden");
    });
    document.getElementById("confirmExportBackupBtn")?.addEventListener("click", async () => {
        const pass = (document.getElementById("exportPassphraseInput")?.value || "");
        const errEl = document.getElementById("exportBackupError");
        if (pass.length < 4) {
            if (errEl) {
                errEl.textContent = "Passphrase must be at least 4 characters.";
                errEl.classList.remove("hidden");
            }
            return;
        }
        try {
            const res = await apiFetch("/api/auth/backup/export", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ passphrase: pass }),
            });
            if (!res.ok) {
                const d = await res.json().catch(() => ({}));
                if (errEl) {
                    errEl.textContent = d.detail || "Export failed.";
                    errEl.classList.remove("hidden");
                }
                return;
            }
            const blob = await res.blob();
            const disp = res.headers.get("Content-Disposition") || "";
            const match = disp.match(/filename="([^"]+)"/);
            const filename = match ? match[1] : "arogya_profile.arogya";
            const a = document.createElement("a");
            a.href = URL.createObjectURL(blob);
            a.download = filename;
            document.body.appendChild(a);
            a.click();
            a.remove();
            document.getElementById("exportBackupModal")?.classList.add("hidden");
        } catch (_) {
            if (errEl) {
                errEl.textContent = "Offline export failed.";
                errEl.classList.remove("hidden");
            }
        }
    });

    // Header consolidated menu
    document.getElementById("headerMoreMenuBtn")?.addEventListener("click", (e) => {
        e.stopPropagation();
        document.getElementById("headerDropdownMenu")?.classList.toggle("hidden");
    });
    document.addEventListener("click", () => {
        closeMenuDropdown();
        document.getElementById("userProfilePopup")?.classList.add("hidden");
    });

    // Rename session
    document.getElementById("editSessionTitleBtn")?.addEventListener("click", async () => {
        if (!currentSessionId) return;
        const current = document.getElementById("currentSessionTitle")?.textContent || "";
        const next = prompt("Rename this conversation:", current);
        if (next && next.trim()) {
            await apiFetch(`/api/sessions/${encodeURIComponent(currentSessionId)}`, {
                method: "PATCH",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ title: next.trim() }),
            });
            document.getElementById("currentSessionTitle").textContent = next.trim();
            await loadSessions();
        }
    });

    // Text send
    document.getElementById("sendBtn")?.addEventListener("click", submitTextChat);
    document.getElementById("textInput")?.addEventListener("keydown", (e) => {
        if (e.key === "Enter") submitTextChat();
    });

    // Insights Drawer
    document.getElementById("menuInsightsBtn")?.addEventListener("click", () => {
        document.getElementById("insightsDrawer")?.classList.add("open");
        closeMenuDropdown();
    });
    document.getElementById("closeInsightsBtn")?.addEventListener("click", () => {
        document.getElementById("insightsDrawer")?.classList.remove("open");
    });

    // Crisis Helpline Modal
    document.getElementById("menuCrisisBtn")?.addEventListener("click", () => {
        document.getElementById("crisisModal")?.classList.remove("hidden");
        closeMenuDropdown();
    });
    document.getElementById("closeCrisisBtn")?.addEventListener("click", () => {
        window.ArogyaI18n?.stopDeviceTts();
        document.getElementById("crisisModal")?.classList.add("hidden");
    });
    document.getElementById("speakCrisisBtn")?.addEventListener("click", speakCrisisAloud);

    // R5 Language Switcher & Replayable Onboarding Modal
    const hdrLangSel = document.getElementById("langSelectHeader");
    if (hdrLangSel) {
        hdrLangSel.value = getActiveLanguagePref();
        hdrLangSel.addEventListener("change", () => saveLanguagePreference(hdrLangSel.value));
    }
    document.getElementById("menuLanguageBtn")?.addEventListener("click", () => {
        const cur = getActiveLanguagePref();
        const radio = document.querySelector(`input[name="arogyaLangPref"][value="${cur}"]`);
        if (radio) radio.checked = true;
        document.getElementById("languageModal")?.classList.remove("hidden");
        closeMenuDropdown();
    });
    document.getElementById("closeLanguageModalBtn")?.addEventListener("click", () => {
        document.getElementById("languageModal")?.classList.add("hidden");
    });
    document.getElementById("confirmLanguageBtn")?.addEventListener("click", async () => {
        const chosen = document.querySelector('input[name="arogyaLangPref"]:checked')?.value || "auto";
        await saveLanguagePreference(chosen);
        document.getElementById("languageModal")?.classList.add("hidden");
    });
    document.getElementById("menuOnboardingBtn")?.addEventListener("click", () => {
        closeMenuDropdown();
        openOnboardingModal(0);
    });
    document.getElementById("onboardSkipBtn")?.addEventListener("click", () => closeOnboardingModal(true));
    document.getElementById("onboardBackBtn")?.addEventListener("click", () => {
        if (onboardingStepIdx > 0) {
            onboardingStepIdx -= 1;
            renderOnboardingStep();
        }
    });
    document.getElementById("onboardNextBtn")?.addEventListener("click", () => {
        if (onboardingStepIdx < 3) {
            onboardingStepIdx += 1;
            renderOnboardingStep();
        } else {
            closeOnboardingModal(true);
        }
    });

    // Grounding Breathing Overlay
    document.getElementById("menuGroundingBtn")?.addEventListener("click", () => {
        document.getElementById("groundingModal")?.classList.remove("hidden");
        startBreathingCycle();
        closeMenuDropdown();
    });
    document.getElementById("closeGroundingBtn")?.addEventListener("click", () => {
        stopBreathingCycle();
        document.getElementById("groundingModal")?.classList.add("hidden");
    });
    document.getElementById("modeBoxBtn")?.addEventListener("click", () => {
        groundingMode = "box";
        document.getElementById("groundingModeBadge").textContent = "BOX 4-4-4-4 • DEEP RELAXATION";
        startBreathingCycle();
    });
    document.getElementById("mode478Btn")?.addEventListener("click", () => {
        groundingMode = "478";
        document.getElementById("groundingModeBadge").textContent = "VAGUS 4-7-8 • CALM NERVOUS SYSTEM";
        startBreathingCycle();
    });
    document.getElementById("toggleBreathingBtn")?.addEventListener("click", () => {
        if (groundingRunning) stopBreathingCycle();
        else startBreathingCycle();
    });

    // Audio & Live Voice Modal open/close listeners wired below
    document.getElementById("voiceDockTypeBtn")?.addEventListener("click", () => {
        document.getElementById("voiceInlineTypeBar")?.classList.toggle("hidden");
    });

    // Voice & Companion modals
    const openVoice = () => {
        const savedVoice = (currentUser && currentUser.voice_id) || "en_female";
        const radio = document.querySelector(`input[name="offlineVoice"][value="${savedVoice}"]`);
        if (radio) radio.checked = true;
        document.getElementById("voiceSelectorModal")?.classList.remove("hidden");
        closeMenuDropdown();
    };
    document.getElementById("menuVoiceSelectorBtn")?.addEventListener("click", openVoice);
    document.getElementById("closeVoiceSelectorBtn")?.addEventListener("click", () => {
        document.getElementById("voiceSelectorModal")?.classList.add("hidden");
    });
    document.getElementById("confirmVoiceBtn")?.addEventListener("click", async () => {
        const selected = document.querySelector('input[name="offlineVoice"]:checked')?.value || "en_female";
        const res = await apiFetch("/api/auth/preferences", {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ voice_id: selected }),
        }).catch(() => null);
        if (!res || !res.ok) {
            localStorage.setItem("arogya_guest_voice", selected);
        }
        if (voiceWebSocket && voiceWebSocket.readyState === WebSocket.OPEN) {
            voiceWebSocket.send(JSON.stringify({ type: "config", voice_id: selected }));
        }
        await loadCurrentUser();
        document.getElementById("voiceSelectorModal")?.classList.add("hidden");
    });

    document.getElementById("menuCompanionNameBtn")?.addEventListener("click", () => {
        const inp = document.getElementById("companionNameInput");
        const vibeSel = document.getElementById("companionVibeSelect");
        if (inp && currentUser) inp.value = currentUser.companion_name || "Arogya";
        if (vibeSel && currentUser) vibeSel.value = currentUser.companion_vibe || "auto";
        document.getElementById("companionNameModal")?.classList.remove("hidden");
        closeMenuDropdown();
    });
    document.getElementById("closeCompanionModalBtn")?.addEventListener("click", () => {
        document.getElementById("companionNameModal")?.classList.add("hidden");
    });
    document.getElementById("saveCompanionModalBtn")?.addEventListener("click", async () => {
        const val = (document.getElementById("companionNameInput")?.value || "").trim();
        const vibe = document.getElementById("companionVibeSelect")?.value || "auto";
        if (val || vibe) {
            const res = await apiFetch("/api/auth/preferences", {
                method: "PATCH",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ companion_name: val || undefined, companion_vibe: vibe }),
            }).catch(() => null);
            if ((!res || !res.ok) && val) {
                localStorage.setItem("arogya_guest_companion", val);
            }
            if (voiceWebSocket && voiceWebSocket.readyState === WebSocket.OPEN) {
                voiceWebSocket.send(JSON.stringify({
                    type: "config",
                    companion_name: val || undefined,
                    companion_vibe: vibe,
                }));
            }
            await loadCurrentUser();
        }
        document.getElementById("companionNameModal")?.classList.add("hidden");
    });

    // Speaker Playback Toggle (Phase 4)
    const syncSpeakerBtn = () => {
        const btn = document.getElementById("speakerToggleBtn");
        if (!btn) return;
        btn.textContent = isSpeakerEnabled ? "🔊" : "🔇";
        btn.title = isSpeakerEnabled ? "Mute spoken replies" : "Unmute spoken replies";
        btn.style.opacity = isSpeakerEnabled ? "1" : "0.55";
    };
    syncSpeakerBtn();
    document.getElementById("speakerToggleBtn")?.addEventListener("click", () => {
        isSpeakerEnabled = !isSpeakerEnabled;
        localStorage.setItem("arogya_offline_speaker", isSpeakerEnabled ? "1" : "0");
        syncSpeakerBtn();
        if (!isSpeakerEnabled) stopAllPlayback();
    });

    // Inline Push-to-Talk Mic Button (POST /api/chat/voice)
    document.getElementById("micBtn")?.addEventListener("click", togglePushToTalkRecording);

    // Live Voice Modal Controls (WS /api/ws/voice 16kHz PCM)
    document.getElementById("startVoiceModeBtn")?.addEventListener("click", enterLiveVoiceMode);
    document.getElementById("endConversationBtn")?.addEventListener("click", exitLiveVoiceMode);
    document.getElementById("modalMicToggleBtn")?.addEventListener("click", () => {
        isMicMuted = !isMicMuted;
        const btn = document.getElementById("modalMicToggleBtn");
        const st = document.getElementById("modalVoiceStateText");
        if (btn) btn.style.opacity = isMicMuted ? "0.45" : "1";
        if (st) st.textContent = isMicMuted ? "Microphone muted" : "Listening to you...";
    });
    document.getElementById("voiceOrbWrapper")?.addEventListener("click", () => {
        const rejectTurn = Math.max(minAcceptedTurnId, (activePlaybackTurnId ?? jitterTurnId ?? pendingVoiceTextTurnId ?? 0) + 1);
        pendingVoiceTextTurnId = null;
        pendingVoiceTextBuf = "";
        liveAudioStartedTurnId = null;
        stopAllPlayback(rejectTurn);
        const modalState = document.getElementById("modalVoiceStateText");
        if (modalState) modalState.textContent = "Listening to you...";
        if (voiceWebSocket && voiceWebSocket.readyState === WebSocket.OPEN) {
            voiceWebSocket.send(JSON.stringify({ type: "interrupt" }));
        }
    });
    document.getElementById("voiceInlineSendBtn")?.addEventListener("click", sendInlineModalText);
    document.getElementById("voiceInlineTextInput")?.addEventListener("keydown", (e) => {
        if (e.key === "Enter") sendInlineModalText();
    });

    // Quick Mood Check-In Modal
    const syncScaleRow = (containerId, activeVal) => {
        document.querySelectorAll(`#${containerId} .checkin-scale-btn`).forEach((btn) => {
            const match = Number(btn.getAttribute("data-val")) === activeVal;
            btn.style.background = match ? "var(--btn-primary-bg)" : "";
            btn.style.color = match ? "var(--btn-primary-text)" : "";
        });
    };
    document.getElementById("checkinMoodOptions")?.addEventListener("click", (e) => {
        const btn = e.target.closest(".checkin-scale-btn");
        if (!btn) return;
        checkinMoodVal = Number(btn.getAttribute("data-val") || 3);
        syncScaleRow("checkinMoodOptions", checkinMoodVal);
    });
    document.getElementById("checkinStressOptions")?.addEventListener("click", (e) => {
        const btn = e.target.closest(".checkin-scale-btn");
        if (!btn) return;
        checkinStressVal = Number(btn.getAttribute("data-val") || 2);
        syncScaleRow("checkinStressOptions", checkinStressVal);
    });
    document.getElementById("menuCheckinBtn")?.addEventListener("click", () => {
        checkinMoodVal = 3;
        checkinStressVal = 2;
        syncScaleRow("checkinMoodOptions", checkinMoodVal);
        syncScaleRow("checkinStressOptions", checkinStressVal);
        const noteEl = document.getElementById("checkinNoteInput");
        if (noteEl) noteEl.value = "";
        document.getElementById("checkinStatusMsg")?.classList.add("hidden");
        document.getElementById("checkinModal")?.classList.remove("hidden");
        closeMenuDropdown();
    });
    document.getElementById("closeCheckinModalBtn")?.addEventListener("click", () => {
        document.getElementById("checkinModal")?.classList.add("hidden");
    });
    document.getElementById("saveCheckinBtn")?.addEventListener("click", async () => {
        const note = (document.getElementById("checkinNoteInput")?.value || "").trim();
        const stMsg = document.getElementById("checkinStatusMsg");
        try {
            const res = await apiFetch("/api/checkin", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ mood_score: checkinMoodVal, stress_score: checkinStressVal, note }),
            });
            if (!res.ok) throw new Error("Save failed");
            if (stMsg) {
                stMsg.textContent = "Saved quietly to your personal trend.";
                stMsg.classList.remove("hidden");
            }
            setTimeout(() => document.getElementById("checkinModal")?.classList.add("hidden"), 850);
        } catch (_) {
            if (stMsg) {
                stMsg.textContent = "Could not save right now.";
                stMsg.classList.remove("hidden");
            }
        }
    });
}

let groundingCycle = 1;
let groundingStartedAt = 0;

function startBreathingCycle() {
    stopBreathingCycle();
    groundingRunning = true;
    groundingCycle = 1;
    groundingStartedAt = Date.now();
    const TOTAL_CYCLES = 4;
    const btn = document.getElementById("toggleBreathingBtn");
    if (btn) btn.textContent = "Pause Breath";

    const phases = groundingMode === "478"
        ? [{ label: "Inhale", sec: 4, cls: "phase-inhale" }, { label: "Hold", sec: 7, cls: "phase-hold" }, { label: "Exhale", sec: 8, cls: "phase-exhale" }]
        : [{ label: "Inhale", sec: 4, cls: "phase-inhale" }, { label: "Hold", sec: 4, cls: "phase-hold" }, { label: "Exhale", sec: 4, cls: "phase-exhale" }, { label: "Rest", sec: 4, cls: "phase-rest" }];

    let idx = 0;
    let remaining = phases[0].sec;
    const labelEl = document.getElementById("phaseInstruction");
    const countEl = document.getElementById("phaseCountdown");
    const cycleEl = document.getElementById("cycleTrackerText");
    const coreEl = document.getElementById("breathingCore");

    const renderTick = () => {
        if (labelEl) labelEl.textContent = phases[idx].label;
        if (countEl) countEl.textContent = `${remaining}s`;
        if (cycleEl) cycleEl.textContent = `Cycle ${groundingCycle} of ${TOTAL_CYCLES}`;
        if (coreEl) {
            coreEl.classList.remove("phase-inhale", "phase-hold", "phase-exhale", "phase-rest");
            coreEl.classList.add(phases[idx].cls);
        }
    };
    renderTick();

    groundingTimer = setInterval(async () => {
        remaining -= 1;
        if (remaining <= 0) {
            idx += 1;
            if (idx >= phases.length) {
                idx = 0;
                groundingCycle += 1;
                if (groundingCycle > TOTAL_CYCLES) {
                    stopBreathingCycle();
                    if (labelEl) labelEl.textContent = "Complete";
                    if (countEl) countEl.textContent = "✓";
                    if (cycleEl) cycleEl.textContent = "4/4 Done • Saving to vault...";
                    const durSec = Math.max(16, Math.round((Date.now() - groundingStartedAt) / 1000));
                    try {
                        await apiFetch("/api/grounding/complete", {
                            method: "POST",
                            headers: { "Content-Type": "application/json" },
                            body: JSON.stringify({
                                mode: groundingMode,
                                cycles_completed: TOTAL_CYCLES,
                                duration_seconds: durSec,
                                session_id: currentSessionId || "",
                            }),
                        });
                        if (cycleEl) cycleEl.textContent = "4/4 Saved to Coping Profile ✓";
                        if (btn) btn.textContent = "Restart Breath";
                    } catch (_) {}
                    return;
                }
            }
            remaining = phases[idx].sec;
        }
        renderTick();
    }, 1000);
}

function stopBreathingCycle() {
    groundingRunning = false;
    if (groundingTimer) {
        clearInterval(groundingTimer);
        groundingTimer = null;
    }
    document.getElementById("breathingCore")?.classList.remove("phase-inhale", "phase-hold", "phase-exhale", "phase-rest");
    const btn = document.getElementById("toggleBreathingBtn");
    if (btn) btn.textContent = "Resume Breath";
}

async function initAudioDevices() {
    const select = document.getElementById("micDeviceSelect");
    if (!select || !navigator.mediaDevices?.enumerateDevices) return;
    try {
        const devices = await navigator.mediaDevices.enumerateDevices();
        const inputs = devices.filter((d) => d.kind === "audioinput");
        select.innerHTML = "";
        const defOpt = document.createElement("option");
        defOpt.value = "";
        defOpt.textContent = "Default Microphone";
        select.appendChild(defOpt);
        inputs.forEach((d, idx) => {
            const opt = document.createElement("option");
            opt.value = d.deviceId;
            opt.textContent = d.label || `Microphone ${idx + 1}`;
            select.appendChild(opt);
        });
    } catch (_) {
        isAudioTurnActive = false;
        flushJitterQueue();
    }
}

async function acquireMicStream() {
    if (activeMicStream && activeMicStream.active) return activeMicStream;
    const deviceId = document.getElementById("micDeviceSelect")?.value || "";
    const constraints = {
        audio: {
            channelCount: 1,
            sampleRate: { ideal: 16000 },
            echoCancellation: true,
            noiseSuppression: true,
            autoGainControl: true,
            ...(deviceId ? { deviceId: { ideal: deviceId } } : {}),
        },
    };
    activeMicStream = await navigator.mediaDevices.getUserMedia(constraints);
    await initAudioDevices();
    attachLiveAnalyser(activeMicStream);
    return activeMicStream;
}

function attachLiveAnalyser(stream) {
    if (!audioContext) {
        audioContext = new (window.AudioContext || window.webkitAudioContext)();
    }
    if (audioContext.state === "suspended") {
        audioContext.resume().catch(() => {});
    }
    if (liveAnalyserSource) {
        try { liveAnalyserSource.disconnect(); } catch (_) {}
    }
    liveAnalyserSource = audioContext.createMediaStreamSource(stream);
    liveAnalyser = audioContext.createAnalyser();
    liveAnalyser.fftSize = 128;
    liveAnalyserSource.connect(liveAnalyser);
    liveFreqData = new Uint8Array(liveAnalyser.frequencyBinCount);
    wakeRibbonVisualizer();
}

function downsampleTo16kPCM(buffer, sampleRate) {
    if (sampleRate === 16000) {
        const out = new Int16Array(buffer.length);
        for (let i = 0; i < buffer.length; i++) {
            const s = Math.max(-1, Math.min(1, buffer[i]));
            out[i] = s < 0 ? s * 0x8000 : s * 0x7FFF;
        }
        return out.buffer;
    }
    const ratio = sampleRate / 16000;
    const newLen = Math.round(buffer.length / ratio);
    const out = new Int16Array(newLen);
    let offsetBuffer = 0;
    for (let i = 0; i < newLen; i++) {
        const nextOffset = Math.round((i + 1) * ratio);
        let sum = 0;
        let cnt = 0;
        for (let j = offsetBuffer; j < nextOffset && j < buffer.length; j++) {
            sum += buffer[j];
            cnt++;
        }
        const s = Math.max(-1, Math.min(1, cnt ? sum / cnt : 0));
        out[i] = s < 0 ? s * 0x8000 : s * 0x7FFF;
        offsetBuffer = nextOffset;
    }
    return out.buffer;
}

async function togglePushToTalkRecording() {
    const micBtn = document.getElementById("micBtn");
    const cap = document.getElementById("orbCaption");
    stopAllPlayback();
    ensurePlaybackGraph();
    if (isRecording && mediaRecorder) {
        isRecording = false;
        if (micBtn) micBtn.style.borderColor = "";
        if (cap) cap.textContent = "Transcribing locally...";
        mediaRecorder.stop();
        return;
    }

    try {
        const stream = await acquireMicStream();
        recordedChunks = [];
        const mime = MediaRecorder.isTypeSupported("audio/webm;codecs=opus") ? "audio/webm;codecs=opus" : "";
        mediaRecorder = mime ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream);
        mediaRecorder.ondataavailable = (e) => {
            if (e.data && e.data.size > 0) recordedChunks.push(e.data);
        };
        mediaRecorder.onstop = async () => {
            const blob = new Blob(recordedChunks, { type: mime || "audio/webm" });
            await uploadVoiceBlob(blob);
        };
        isRecording = true;
        wakeRibbonVisualizer();
        if (micBtn) micBtn.style.borderColor = "#22c55e";
        if (cap) cap.textContent = "Listening locally... tap mic again to send";
        mediaRecorder.start(250);
    } catch (_) {
        if (cap) cap.textContent = "Please allow microphone permission";
    }
}

async function uploadVoiceBlob(blob) {
    const cap = document.getElementById("orbCaption");
    if (!currentSessionId) await createNewSession();

    const pendingUser = appendChatBubble("user", "Transcribing voice...");
    const form = new FormData();
    form.append("file", blob, "voice.webm");
    form.append("session_id", currentSessionId);

    try {
        const res = await apiFetch("/api/chat/voice", { method: "POST", body: form });
        const data = await res.json();
        if (!data.transcript) {
            if (pendingUser) pendingUser.textContent = "(No speech detected)";
            if (cap) cap.textContent = data.reply_text || "Ready";
            return;
        }
        if (pendingUser) pendingUser.textContent = data.transcript;
        appendChatBubble("ai", data.reply_text || "I'm right here with you.");

        const tonePill = document.getElementById("voiceTonePill");
        if (tonePill && data.tone_emotion?.tone_label) {
            tonePill.textContent = `Tone: ${data.tone_emotion.tone_label}`;
            tonePill.classList.remove("hidden");
        }
        updateInsightsPanel(data.overall_wellness, data.dominant_state, data.evidence);
        await refreshInsightsUI(currentSessionId);
        if (data.language) {
            localStorage.setItem("arogya_detected_lang", data.language);
            if (getActiveLanguagePref() === "auto") {
                window.ArogyaI18n?.applyTranslations("auto");
            }
        }
        if (data.is_crisis) document.getElementById("crisisModal")?.classList.remove("hidden");
        if (cap) cap.textContent = "Ready";
        if (isSpeakerEnabled && data.reply_text) {
            if (data.tts_mode === "device" || (data.language && data.language !== "en")) {
                window.ArogyaI18n?.speakWithDeviceTts(data.reply_text, data.tts_lang || data.language);
            } else {
                playStreamingTTS(data.reply_text, data.dominant_state || "");
            }
        }
        await loadSessions();
    } catch (_) {
        if (pendingUser) pendingUser.textContent = "(Voice upload failed)";
        if (cap) cap.textContent = "Voice transcription notice";
    }
}

async function enterLiveVoiceMode() {
    isVoiceModalActive = true;
    isMicMuted = false;
    stopAllPlayback();
    await ensurePlaybackGraph();
    wakeRibbonVisualizer();
    document.getElementById("chatgptVoiceModal")?.classList.remove("hidden");
    const modalState = document.getElementById("modalVoiceStateText");
    if (modalState) modalState.textContent = "Starting microphone...";

    if (!currentSessionId) await createNewSession();

    const voiceStream = document.getElementById("voiceChatStream");
    if (voiceStream) {
        voiceStream.innerHTML = "";
        liveStreamBubble = null;
        liveStreamTurnId = null;
    }

    // Acquire mic & wire audio capture BEFORE marking UI "Listening to you..." so opening words are never lost
    try {
        if (pcmProcessorNode) {
            try { pcmProcessorNode.disconnect(); } catch (_) {}
            pcmProcessorNode = null;
        }
        if (pcmSourceNode) {
            try { pcmSourceNode.disconnect(); } catch (_) {}
            pcmSourceNode = null;
        }
        if (pcmDummyGain) {
            try { pcmDummyGain.disconnect(); } catch (_) {}
            pcmDummyGain = null;
        }
        const stream = await acquireMicStream();
        if (audioContext && audioContext.state === "suspended") {
            try { await audioContext.resume(); } catch (_) {}
        }
        pcmSourceNode = audioContext.createMediaStreamSource(stream);
        pcmProcessorNode = audioContext.createScriptProcessor(4096, 1, 1);
        pcmProcessorNode.onaudioprocess = (e) => {
            if (!isVoiceModalActive || isMicMuted) return;
            if (audioContext && audioContext.state === "suspended") {
                audioContext.resume().catch(() => {});
            }
            if (voiceWebSocket && voiceWebSocket.readyState === WebSocket.OPEN) {
                const pcm = downsampleTo16kPCM(e.inputBuffer.getChannelData(0), audioContext.sampleRate);
                voiceWebSocket.send(pcm);
            }
        };
        pcmDummyGain = audioContext.createGain();
        pcmDummyGain.gain.value = 0;
        pcmSourceNode.connect(pcmProcessorNode);
        pcmProcessorNode.connect(pcmDummyGain);
        pcmDummyGain.connect(audioContext.destination);
    } catch (_) {
        if (modalState) modalState.textContent = "Please allow microphone access";
        return;
    }

    if (modalState) modalState.textContent = "Connecting offline voice...";
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const tok = localStorage.getItem("arogya_offline_token") || "";
    const qs = new URLSearchParams({ token: tok, session_id: currentSessionId });
    voiceWebSocket = new WebSocket(`${proto}//${window.location.host}/api/ws/voice?${qs.toString()}`);
    voiceWebSocket.binaryType = "arraybuffer";

    voiceWebSocket.onopen = () => {
        minAcceptedTurnId = 0;
        lastSentPlaybackState = null;
        sendPlaybackState(false);
        if (voiceWebSocket && currentUser) {
            voiceWebSocket.send(JSON.stringify({
                type: "config",
                token: tok,
                session_id: currentSessionId,
                voice_id: currentUser.voice_id || "en_female",
                companion_name: currentUser.companion_name || "Arogya",
                language_pref: getActiveLanguagePref(),
            }));
        }
        if (modalState) modalState.textContent = "Listening to you...";
    };
    voiceWebSocket.onmessage = (ev) => {
        if (typeof ev.data !== "string") return;
        try {
            handleLiveWsMessage(JSON.parse(ev.data));
        } catch (_) {}
    };
    voiceWebSocket.onerror = () => {
        stopAllPlayback();
        if (isVoiceModalActive && modalState) {
            modalState.textContent = "Connection interrupted — tap ✕ to close";
        }
    };
    voiceWebSocket.onclose = () => {
        stopAllPlayback();
        if (isVoiceModalActive && modalState) {
            modalState.textContent = "Voice session ended — tap ✕ to close";
        }
    };
}

function exitLiveVoiceMode() {
    isVoiceModalActive = false;
    stopAllPlayback();
    if (pcmProcessorNode) {
        try { pcmProcessorNode.disconnect(); } catch (_) {}
        pcmProcessorNode = null;
    }
    if (pcmSourceNode) {
        try { pcmSourceNode.disconnect(); } catch (_) {}
        pcmSourceNode = null;
    }
    if (pcmDummyGain) {
        try { pcmDummyGain.disconnect(); } catch (_) {}
        pcmDummyGain = null;
    }
    if (voiceWebSocket) {
        try { voiceWebSocket.close(); } catch (_) {}
        voiceWebSocket = null;
    }
    document.getElementById("chatgptVoiceModal")?.classList.add("hidden");
    loadSessions();
}

async function ensurePlaybackGraph() {
    if (!audioContext) {
        audioContext = new (window.AudioContext || window.webkitAudioContext)();
    }
    if (audioContext.state === "suspended") {
        try { await audioContext.resume(); } catch (_) {}
    }
    if (!playbackGain) {
        playbackGain = audioContext.createGain();
        playbackGain.gain.value = 1.0;
        playbackAnalyser = audioContext.createAnalyser();
        playbackAnalyser.fftSize = 128;
        playbackFreqData = new Uint8Array(playbackAnalyser.frequencyBinCount);
        playbackGain.connect(playbackAnalyser);
        playbackAnalyser.connect(audioContext.destination);
    }
}

function sendPlaybackState(playing) {
    const nextState = Boolean(playing);
    if (nextState === lastSentPlaybackState) return;
    lastSentPlaybackState = nextState;
    if (voiceWebSocket && voiceWebSocket.readyState === WebSocket.OPEN) {
        try {
            voiceWebSocket.send(JSON.stringify({ type: "playback_state", playing: nextState }));
        } catch (_) {}
    }
}

function stopAllPlayback(rejectUpToTurn = null) {
    if (rejectUpToTurn !== null && rejectUpToTurn !== undefined && !Number.isNaN(Number(rejectUpToTurn))) {
        minAcceptedTurnId = Math.max(minAcceptedTurnId, Number(rejectUpToTurn));
    }
    if (restTtsAbortController) {
        try { restTtsAbortController.abort(); } catch (_) {}
        restTtsAbortController = null;
    }
    if (jitterTimer) {
        clearTimeout(jitterTimer);
        jitterTimer = null;
    }
    if (playbackStopDebounceTimer) {
        clearTimeout(playbackStopDebounceTimer);
        playbackStopDebounceTimer = null;
    }
    jitterQueue = [];
    jitterBufferedSec = 0;
    jitterTurnId = null;
    jitterReleased = false;
    isAudioTurnActive = false;
    activePlaybackTurnId = null;
    nextPlaybackTime = 0;
    while (activePlaybackSources.length > 0) {
        const src = activePlaybackSources.pop();
        try { src.stop(0); } catch (_) {}
        try { src.disconnect(); } catch (_) {}
    }
    window.ArogyaI18n?.stopDeviceTts();
    sendPlaybackState(false);
}

function decodeBase64ToBytes(b64) {
    const bin = atob(b64);
    const len = bin.length;
    const out = new Uint8Array(len);
    for (let i = 0; i < len; i++) out[i] = bin.charCodeAt(i);
    return out;
}

function _schedulePcm16Now(u8Bytes, sampleRate, turnId) {
    if (!u8Bytes || u8Bytes.length < 2) return;
    if (turnId !== null && turnId !== undefined) {
        if (Number(turnId) < minAcceptedTurnId) return;
        if (activePlaybackTurnId !== null && turnId < activePlaybackTurnId) return;
        activePlaybackTurnId = turnId;
    }
    if (playbackStopDebounceTimer) {
        clearTimeout(playbackStopDebounceTimer);
        playbackStopDebounceTimer = null;
    }
    ensurePlaybackGraph();
    const evenLen = u8Bytes.length - (u8Bytes.length % 2);
    const view = new DataView(u8Bytes.buffer, u8Bytes.byteOffset, evenLen);
    const numSamples = evenLen / 2;
    const audioBuf = audioContext.createBuffer(1, numSamples, sampleRate || 24000);
    const chan = audioBuf.getChannelData(0);
    for (let i = 0; i < numSamples; i++) {
        chan[i] = view.getInt16(i * 2, true) / 32768.0;
    }
    const src = audioContext.createBufferSource();
    src.buffer = audioBuf;
    src.connect(playbackGain);
    const now = audioContext.currentTime;
    if (nextPlaybackTime < now + 0.015) {
        nextPlaybackTime = now + 0.025;
    }
    src.start(nextPlaybackTime);
    nextPlaybackTime += audioBuf.duration;
    activePlaybackSources.push(src);
    sendPlaybackState(true);
    wakeRibbonVisualizer();
    src.onended = () => {
        const idx = activePlaybackSources.indexOf(src);
        if (idx >= 0) activePlaybackSources.splice(idx, 1);
        if (activePlaybackSources.length === 0 && !isAudioTurnActive && jitterQueue.length === 0) {
            if (isVoiceModalActive) {
                const ms = document.getElementById("modalVoiceStateText");
                if (ms) ms.textContent = "Listening to you...";
            }
            if (playbackStopDebounceTimer) clearTimeout(playbackStopDebounceTimer);
            playbackStopDebounceTimer = setTimeout(() => {
                if (activePlaybackSources.length === 0 && !isAudioTurnActive) {
                    sendPlaybackState(false);
                }
            }, 350);
        }
    };
}

function flushJitterQueue() {
    if (jitterTimer) {
        clearTimeout(jitterTimer);
        jitterTimer = null;
    }
    jitterReleased = true;
    const modalState = document.getElementById("modalVoiceStateText");
    if (jitterQueue.length > 0 && isVoiceModalActive && modalState) {
        modalState.textContent = "Speaking... (tap orb to stop)";
    }
    if (pendingVoiceTextTurnId !== null && pendingVoiceTextBuf) {
        liveAudioStartedTurnId = pendingVoiceTextTurnId;
        _revealLiveAssistantBubble(pendingVoiceTextTurnId, pendingVoiceTextBuf);
    }
    while (jitterQueue.length > 0) {
        const item = jitterQueue.shift();
        _schedulePcm16Now(item.bytes, item.sr, item.turnId);
    }
    jitterBufferedSec = 0;
}

function enqueuePcm16Bytes(u8Bytes, sampleRate, turnId) {
    if (!u8Bytes || u8Bytes.length < 2) return;
    if (turnId !== null && turnId !== undefined && Number(turnId) < minAcceptedTurnId) return;
    const sr = sampleRate || 24000;
    const effectiveTurn = turnId !== null && turnId !== undefined ? turnId : activePlaybackTurnId;
    if (effectiveTurn !== null && jitterTurnId !== effectiveTurn) {
        jitterTurnId = effectiveTurn;
        jitterQueue = [];
        jitterBufferedSec = 0;
        jitterReleased = false;
        isAudioTurnActive = true;
        if (jitterTimer) {
            clearTimeout(jitterTimer);
            jitterTimer = null;
        }
    }
    if (jitterReleased) {
        _schedulePcm16Now(u8Bytes, sr, turnId);
        return;
    }
    const chunkSec = (u8Bytes.length - (u8Bytes.length % 2)) / (2.0 * sr);
    jitterQueue.push({ bytes: u8Bytes, sr, turnId });
    jitterBufferedSec += chunkSec;
    // Buffer ~2.0s lead (4 chunks) so ~0.8x real-time Svara never under-runs mid-sentence
    if (jitterBufferedSec >= 2.0) {
        flushJitterQueue();
    } else if (!jitterTimer) {
        jitterTimer = setTimeout(() => flushJitterQueue(), 3500);
    }
}

async function playStreamingTTS(text, emotion = "") {
    if (!text || !text.trim() || !isSpeakerEnabled) return;
    stopAllPlayback();
    await ensurePlaybackGraph();
    const controller = new AbortController();
    restTtsAbortController = controller;
    const localTurnId = Date.now();
    activePlaybackTurnId = localTurnId;
    isAudioTurnActive = true;

    try {
        const voiceId = (currentUser && currentUser.voice_id) || "en_female";
        const res = await apiFetch("/api/tts/stream", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ text, emotion, voice_id: voiceId }),
            signal: controller.signal,
        });
        if (!res.ok || !res.body) {
            isAudioTurnActive = false;
            return;
        }
        const reader = res.body.getReader();
        let carry = null;
        while (true) {
            const { done, value } = await reader.read();
            if (done) {
                isAudioTurnActive = false;
                flushJitterQueue();
                break;
            }
            if (controller.signal.aborted || !isSpeakerEnabled) break;
            if (!value || !value.length) continue;
            let chunk = value;
            if (carry && carry.length) {
                const merged = new Uint8Array(carry.length + value.length);
                merged.set(carry, 0);
                merged.set(value, carry.length);
                chunk = merged;
                carry = null;
            }
            if (chunk.length % 2 === 1) {
                carry = chunk.slice(chunk.length - 1);
                chunk = chunk.slice(0, chunk.length - 1);
            }
            if (chunk.length >= 2) {
                enqueuePcm16Bytes(chunk, 24000, localTurnId);
            }
        }
    } catch (_) {
        isAudioTurnActive = false;
        flushJitterQueue();
    }
}

function _revealLiveAssistantBubble(turnId, text) {
    const voiceStream = document.getElementById("voiceChatStream");
    if (!voiceStream || !text) return;
    if (!liveStreamBubble || liveStreamTurnId !== turnId) {
        liveStreamTurnId = turnId;
        liveStreamBubble = document.createElement("div");
        liveStreamBubble.style.cssText = "align-self:flex-start; background:var(--bg-surface); border:1px solid var(--border-base); padding:10px 14px; border-radius:14px; max-width:85%; font-size:14px;";
        liveStreamBubble.textContent = text;
        voiceStream.appendChild(liveStreamBubble);
    } else {
        liveStreamBubble.textContent = text;
    }
    voiceStream.scrollTop = voiceStream.scrollHeight;
}

function handleLiveWsMessage(msg) {
    const modalState = document.getElementById("modalVoiceStateText");
    const voiceStream = document.getElementById("voiceChatStream");
    const telemetryEl = document.getElementById("modalVocalTelemetry");
    const toneBadge = document.getElementById("modalToneBadge");

    if (msg.type === "status") {
        const audioStillPlaying = activePlaybackSources.length > 0 || jitterQueue.length > 0 || isAudioTurnActive;
        if (msg.state === "listening" && !audioStillPlaying) {
            isAudioTurnActive = false;
            sendPlaybackState(false);
        }
        if (modalState) {
            if (msg.state === "processing") modalState.textContent = "Thinking...";
            else if (msg.state === "speaking" || audioStillPlaying) modalState.textContent = audioStillPlaying && jitterReleased ? "Speaking... (tap orb to stop)" : "Preparing voice...";
            else modalState.textContent = "Listening to you...";
        }
    } else if (msg.type === "error") {
        const rejectTurn = Math.max(minAcceptedTurnId, (activePlaybackTurnId ?? jitterTurnId ?? 0) + 1);
        pendingVoiceTextTurnId = null;
        pendingVoiceTextBuf = "";
        liveAudioStartedTurnId = null;
        stopAllPlayback(rejectTurn);
        if (modalState) modalState.textContent = "Listening to you...";
    } else if (msg.type === "interrupted") {
        const rejectTurn = Math.max(minAcceptedTurnId, Number(msg.turn_id ?? activePlaybackTurnId ?? jitterTurnId ?? 0) + 1);
        pendingVoiceTextTurnId = null;
        pendingVoiceTextBuf = "";
        liveAudioStartedTurnId = null;
        stopAllPlayback(rejectTurn);
        if (modalState) modalState.textContent = "Listening to you...";
    } else if (msg.type === "transcript" && msg.role === "user") {
        const userTurn = msg.turn_id != null ? Number(msg.turn_id) : minAcceptedTurnId;
        stopAllPlayback(userTurn);
        liveStreamBubble = null;
        liveStreamTurnId = null;
        pendingVoiceTextTurnId = null;
        pendingVoiceTextBuf = "";
        liveAudioStartedTurnId = null;
        if (voiceStream) {
            const b = document.createElement("div");
            b.style.cssText = "align-self:flex-end; background:var(--btn-primary-bg); color:var(--btn-primary-text); padding:9px 14px; border-radius:14px; max-width:80%; font-size:13.5px;";
            b.textContent = msg.text;
            voiceStream.appendChild(b);
            voiceStream.scrollTop = voiceStream.scrollHeight;
        }
        appendChatBubble("user", msg.text);
    } else if (msg.type === "telemetry") {
        const paceTxt = formatVocalPace(msg.bpm) || "Steady voice pace";
        if (telemetryEl) telemetryEl.textContent = `${paceTxt} • ${msg.tone_label || "Calm"}`;
        if (toneBadge && msg.tone_label) toneBadge.textContent = `Tone: ${msg.tone_label}`;
    } else if (msg.type === "audio_chunk" && msg.pcm16_b64) {
        if (msg.turn_id != null && Number(msg.turn_id) < minAcceptedTurnId) return;
        isAudioTurnActive = true;
        enqueuePcm16Bytes(decodeBase64ToBytes(msg.pcm16_b64), msg.sample_rate || 24000, msg.turn_id);
        if (jitterReleased && modalState) {
            modalState.textContent = "Speaking... (tap orb to stop)";
        }
    } else if (msg.type === "transcript_chunk") {
        if (msg.turn_id != null && Number(msg.turn_id) < minAcceptedTurnId) return;
        if (pendingVoiceTextTurnId !== msg.turn_id) {
            pendingVoiceTextTurnId = msg.turn_id;
            pendingVoiceTextBuf = msg.text || "";
        } else if (msg.text) {
            pendingVoiceTextBuf = (pendingVoiceTextBuf ? pendingVoiceTextBuf + " " : "") + msg.text;
        }
        if (liveAudioStartedTurnId === msg.turn_id) {
            _revealLiveAssistantBubble(msg.turn_id, pendingVoiceTextBuf);
        }
    } else if (msg.type === "transcript_replace") {
        if (msg.turn_id != null && Number(msg.turn_id) < minAcceptedTurnId) return;
        if (msg.text) {
            pendingVoiceTextTurnId = msg.turn_id;
            pendingVoiceTextBuf = msg.text;
            if (liveAudioStartedTurnId === msg.turn_id) {
                _revealLiveAssistantBubble(msg.turn_id, msg.text);
            }
        }
    } else if (msg.type === "turn_complete") {
        if (msg.turn_id != null && Number(msg.turn_id) < minAcceptedTurnId) return;
        isAudioTurnActive = false;
        flushJitterQueue();
        if (msg.full_text) {
            _revealLiveAssistantBubble(msg.turn_id, msg.full_text);
            appendChatBubble("ai", msg.full_text);
        }
        pendingVoiceTextTurnId = null;
        pendingVoiceTextBuf = "";
        liveAudioStartedTurnId = null;
        if (msg.language) {
            localStorage.setItem("arogya_detected_lang", msg.language);
            if (getActiveLanguagePref() === "auto") {
                window.ArogyaI18n?.applyTranslations("auto");
            }
        }
        const useDeviceTts = msg.tts_mode === "device" || (msg.language && msg.language !== "en");
        if (useDeviceTts && msg.full_text && isSpeakerEnabled) {
            sendPlaybackState(true);
            if (modalState) modalState.textContent = window.ArogyaI18n?.t("voice_speaking", getActiveLanguagePref()) || "Speaking...";
            window.ArogyaI18n?.speakWithDeviceTts(msg.full_text, msg.tts_lang || msg.language, () => {
                sendPlaybackState(false);
                if (modalState) modalState.textContent = window.ArogyaI18n?.t("voice_listening", getActiveLanguagePref()) || "Listening to you...";
            });
        } else {
            const stillPlaying = activePlaybackSources.length > 0 || jitterQueue.length > 0;
            if (modalState && !stillPlaying) modalState.textContent = window.ArogyaI18n?.t("voice_listening", getActiveLanguagePref()) || "Listening to you...";
            if (!stillPlaying) {
                sendPlaybackState(false);
            }
        }
        if (msg.overall_wellness !== undefined) {
            updateInsightsPanel(msg.overall_wellness, msg.dominant_state, msg.evidence);
        }
        if (currentSessionId) {
            refreshInsightsUI(currentSessionId);
        }
        if (msg.is_crisis) document.getElementById("crisisModal")?.classList.remove("hidden");
    }
}

async function sendInlineModalText() {
    const inp = document.getElementById("voiceInlineTextInput");
    const txt = (inp?.value || "").trim();
    if (!txt) return;
    inp.value = "";
    stopAllPlayback();
    ensurePlaybackGraph();

    if (voiceWebSocket && voiceWebSocket.readyState === WebSocket.OPEN) {
        const voiceStream = document.getElementById("voiceChatStream");
        liveStreamBubble = null;
        liveStreamTurnId = null;
        if (voiceStream) {
            const b = document.createElement("div");
            b.style.cssText = "align-self:flex-end; background:var(--btn-primary-bg); color:var(--btn-primary-text); padding:9px 14px; border-radius:14px; max-width:80%; font-size:13.5px;";
            b.textContent = txt;
            voiceStream.appendChild(b);
            voiceStream.scrollTop = voiceStream.scrollHeight;
        }
        appendChatBubble("user", txt);
        voiceWebSocket.send(JSON.stringify({ type: "text_turn", text: txt, language: getActiveLanguagePref() }));
        return;
    }

    const mainInp = document.getElementById("textInput");
    if (mainInp) mainInp.value = txt;
    await submitTextChat();
}

let visualizerRafId = null;

function wakeRibbonVisualizer() {
    if (!visualizerRafId && typeof window._renderRibbonFrame === "function") {
        visualizerRafId = requestAnimationFrame(window._renderRibbonFrame);
    }
}

function startRibbonVisualizer() {
    const canvas = document.getElementById("waveformCanvas");
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    const fillEl = document.getElementById("micMeterFill");
    const statusEl = document.getElementById("micMeterStatus");

    function render(now) {
        visualizerRafId = null;
        const isSpeaking = activePlaybackSources.length > 0 && playbackAnalyser && playbackFreqData;
        const activeAnalyser = isSpeaking ? playbackAnalyser : (liveAnalyser && liveFreqData && (isRecording || isVoiceModalActive) ? liveAnalyser : null);
        const activeData = isSpeaking ? playbackFreqData : liveFreqData;

        // Zero-FPS power saving when completely idle
        if (!activeAnalyser || !activeData) {
            if (fillEl) fillEl.style.width = "0%";
            if (statusEl) statusEl.textContent = "Standby";
            const w = canvas.width;
            const h = canvas.height;
            ctx.clearRect(0, 0, w, h);
            const isDark = document.documentElement.getAttribute("data-theme") !== "light";
            ctx.strokeStyle = isDark ? "rgba(255,255,255,0.28)" : "rgba(0,0,0,0.28)";
            ctx.lineWidth = 1.4;
            ctx.beginPath();
            ctx.moveTo(0, h / 2);
            ctx.lineTo(w, h / 2);
            ctx.stroke();
            return;
        }

        visualizerRafId = requestAnimationFrame(render);
        // Hardware-capped 30 FPS limiter (~33.3ms) while active
        if (now - lastWaveformTick < 33.0) return;
        lastWaveformTick = now;

        const w = canvas.width;
        const h = canvas.height;
        ctx.clearRect(0, 0, w, h);

        const isDark = document.documentElement.getAttribute("data-theme") !== "light";
        ctx.strokeStyle = isDark ? "rgba(255,255,255,0.65)" : "rgba(0,0,0,0.65)";
        ctx.lineWidth = 1.6;
        ctx.beginPath();

        activeAnalyser.getByteFrequencyData(activeData);
        let sum = 0;
        for (let i = 0; i < activeData.length; i++) sum += activeData[i];
        const level = Math.min(100, Math.round((sum / activeData.length / 180) * 100));
        if (fillEl) fillEl.style.width = `${level}%`;
        if (statusEl) statusEl.textContent = isSpeaking ? "Speaking" : (isMicMuted ? "Muted" : (level > 6 ? "Active" : "Quiet"));

        const step = w / activeData.length;
        for (let i = 0; i < activeData.length; i++) {
            const amp = (activeData[i] / 255) * (h * 0.42);
            const x = i * step;
            const y = h / 2 + (i % 2 === 0 ? -amp : amp);
            if (i === 0) ctx.moveTo(x, y);
            else ctx.lineTo(x, y);
        }
        ctx.stroke();
    }

    window._renderRibbonFrame = render;
    render(performance.now());
}

document.addEventListener("DOMContentLoaded", () => {
    const consentModal = document.getElementById("consentModal");
    const statusEl = document.getElementById("consentStatusMsg");
    const storeAudioEl = document.getElementById("consentStoreAudioChk");
    const escEl = document.getElementById("consentEscalationChk");
    const nameEl = document.getElementById("trustedContactNameInput");
    const emailEl = document.getElementById("trustedContactEmailInput");

    document.getElementById("menuConsentBtn")?.addEventListener("click", async () => {
        document.getElementById("headerDropdownMenu")?.classList.add("hidden");
        consentModal?.classList.remove("hidden");
        if (statusEl) statusEl.classList.add("hidden");
        try {
            const res = await fetch("/api/auth/consent", { credentials: "same-origin" });
            if (res.ok) {
                const { consent } = await res.json();
                if (storeAudioEl) storeAudioEl.checked = Boolean(consent?.store_audio);
                if (escEl) escEl.checked = Boolean(consent?.escalation_notify);
                if (nameEl) nameEl.value = consent?.trusted_contact_name || "";
                if (emailEl && consent?.trusted_contact_email_masked) {
                    emailEl.placeholder = `Saved: ${consent.trusted_contact_email_masked}`;
                }
            }
        } catch (_) {}
    });

    document.getElementById("closeConsentModalBtn")?.addEventListener("click", () => {
        consentModal?.classList.add("hidden");
    });

    document.getElementById("saveConsentBtn")?.addEventListener("click", async () => {
        const payload = {
            store_audio: Boolean(storeAudioEl?.checked),
            escalation_notify: Boolean(escEl?.checked),
            trusted_contact_name: (nameEl?.value || "").trim(),
        };
        const rawEmail = (emailEl?.value || "").trim();
        if (rawEmail) payload.trusted_contact_email = rawEmail;

        const res = await fetch("/api/auth/consent", {
            method: "PUT",
            credentials: "same-origin",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
        });
        const data = await res.json().catch(() => ({}));
        if (statusEl) {
            statusEl.classList.remove("hidden");
            statusEl.textContent = res.ok
                ? "Consent settings saved cleanly."
                : (data.detail || "Sign in with a local account first.");
        }
    });
});
