/* Arogya Offline v5 • Longitudinal Wellness Analytics Controller */
(function () {
    "use strict";

    const TOKEN_KEY = "arogya_offline_token";
    const THEME_KEY = "arogya_offline_theme";
    let cachedSummary = null;

    function getToken() {
        try {
            return localStorage.getItem(TOKEN_KEY) || "";
        } catch (_) {
            return "";
        }
    }

    function applySavedTheme() {
        try {
            const saved = localStorage.getItem(THEME_KEY) || "dark";
            document.documentElement.setAttribute("data-theme", saved === "light" ? "light" : "dark");
        } catch (_) {
            document.documentElement.setAttribute("data-theme", "dark");
        }
    }

    function toggleTheme() {
        const current = document.documentElement.getAttribute("data-theme") || "dark";
        const next = current === "dark" ? "light" : "dark";
        document.documentElement.setAttribute("data-theme", next);
        try {
            localStorage.setItem(THEME_KEY, next);
        } catch (_) {}
        if (cachedSummary) {
            drawTrajectoryChart(cachedSummary.timeline || [], cachedSummary.kpis?.baseline_wellness);
        }
    }

    function authHeaders() {
        const tok = getToken();
        return tok ? { Authorization: `Bearer ${tok}` } : {};
    }

    function el(id) {
        return document.getElementById(id);
    }

    function escapeNode(text) {
        const span = document.createElement("span");
        span.textContent = String(text ?? "");
        return span;
    }

    async function deleteMemoryTag(kind, value) {
        const res = await fetch("/api/profile/memory/delete", {
            method: "POST",
            headers: { "Content-Type": "application/json", ...authHeaders() },
            body: JSON.stringify({ kind, value }),
        });
        if (res.ok) {
            await loadAnalytics();
        }
    }

    function renderTags(container, items, emptyText, extraClass, kind) {
        if (!container) return;
        container.innerHTML = "";
        if (!Array.isArray(items) || items.length === 0) {
            const empty = document.createElement("span");
            empty.className = "empty-inline";
            empty.textContent = emptyText;
            container.appendChild(empty);
            return;
        }
        items.forEach((raw) => {
            const pill = document.createElement("span");
            pill.className = extraClass ? `tag-pill ${extraClass}` : "tag-pill";
            const txt = document.createElement("span");
            txt.textContent = String(raw);
            pill.appendChild(txt);
            if (kind) {
                const del = document.createElement("button");
                del.type = "button";
                del.className = "tag-del-btn";
                del.title = "Remove from profile";
                del.textContent = "×";
                del.addEventListener("click", () => deleteMemoryTag(kind, String(raw)));
                pill.appendChild(del);
            }
            container.appendChild(pill);
        });
    }

    function renderSymptoms(symptoms) {
        const list = el("symptomList");
        if (!list) return;
        list.innerHTML = "";
        if (!Array.isArray(symptoms) || symptoms.length === 0) {
            const empty = document.createElement("div");
            empty.className = "empty-state";
            empty.textContent = "No grounded symptom markers recorded yet.";
            list.appendChild(empty);
            return;
        }
        symptoms.forEach((sym) => {
            const wrap = document.createElement("div");
            wrap.className = "symptom-item";

            const row = document.createElement("div");
            row.className = "symptom-row";
            const label = document.createElement("span");
            label.textContent = sym.label || sym.key || "Signal";
            const meta = document.createElement("span");
            meta.className = "symptom-meta tabular-num";
            const avg = Number(sym.average_score ?? sym.avg_severity ?? 0).toFixed(1);
            const qCount = Number(sym.quote_count ?? sym.mentions ?? 0);
            meta.textContent = `${qCount} quotes · ${avg}/3`;
            row.appendChild(label);
            row.appendChild(meta);

            const barBg = document.createElement("div");
            barBg.className = "symptom-bar-bg";
            const barFill = document.createElement("div");
            barFill.className = "symptom-bar-fill";
            const pct = Math.max(8, Math.min(100, (Number(sym.average_score ?? sym.avg_severity ?? 0) / 3) * 100));
            barFill.style.width = `${pct}%`;
            barBg.appendChild(barFill);

            wrap.appendChild(row);
            wrap.appendChild(barBg);

            if (Array.isArray(sym.quotes) && sym.quotes.length > 0) {
                const qWrap = document.createElement("div");
                qWrap.className = "quote-list";
                sym.quotes.slice(0, 2).forEach((q) => {
                    const qDiv = document.createElement("div");
                    qDiv.className = "quote-chip";
                    qDiv.textContent = `"${q}"`;
                    qWrap.appendChild(qDiv);
                });
                wrap.appendChild(qWrap);
            }
            list.appendChild(wrap);
        });
    }

    function renderTimeline(timeline) {
        const box = el("timelineList");
        if (!box) return;
        box.innerHTML = "";
        if (!Array.isArray(timeline) || timeline.length === 0) {
            const empty = document.createElement("div");
            empty.className = "empty-state";
            empty.textContent = "No analyzed sessions yet.";
            box.appendChild(empty);
            return;
        }

        [...timeline].reverse().forEach((item) => {
            const card = document.createElement("article");
            card.className = "timeline-item";

            const top = document.createElement("div");
            top.className = "timeline-top";
            const title = document.createElement("div");
            title.className = "timeline-title";
            title.textContent = item.title || "Conversation";
            const score = document.createElement("div");
            score.className = "timeline-score tabular-num";
            const wVal = item.wellness ?? item.overall_wellness;
            score.textContent = wVal != null ? `${Math.round(Number(wVal))}/100` : "—";
            top.appendChild(title);
            top.appendChild(score);

            const meta = document.createElement("div");
            meta.className = "timeline-meta";
            const tsText = [item.date, item.time].filter(Boolean).join(" ") || String(item.timestamp || "").slice(0, 16).replace("T", " ");
            const semiVal = item.voice_semitone ?? item.voice_semitone_std;
            const semiText = semiVal != null ? ` · Voice ${Number(semiVal).toFixed(2)} st` : "";
            meta.textContent = `${item.dominant_emotion || item.dominant_state || "Calm"} · ${tsText}${semiText}`;

            const why = document.createElement("div");
            why.className = "timeline-why";
            const reasonTxt = item.because_of_what || item.summary_snippet || item.summary;
            why.textContent = reasonTxt ? `Because of what: ${reasonTxt}` : "Because of what: Conversational check-in.";

            card.appendChild(top);
            card.appendChild(meta);
            card.appendChild(why);
            box.appendChild(card);
        });
    }

    function drawTrajectoryChart(timeline, baselineScore) {
        const canvas = el("trendCanvas");
        const emptyEl = el("chartEmptyState");
        const badge = el("trajectoryPointBadge");
        if (!canvas) return;

        const points = Array.isArray(timeline) ? timeline : [];
        if (badge) badge.textContent = `${points.length} pts`;
        if (points.length === 0) {
            if (emptyEl) emptyEl.classList.remove("hidden");
            const ctxEmpty = canvas.getContext("2d");
            if (ctxEmpty) ctxEmpty.clearRect(0, 0, canvas.width, canvas.height);
            return;
        }
        if (emptyEl) emptyEl.classList.add("hidden");

        const rect = canvas.getBoundingClientRect();
        const width = Math.max(280, rect.width || 600);
        const height = Math.max(200, rect.height || 240);
        const dpr = Math.min(2, window.devicePixelRatio || 1);
        canvas.width = Math.round(width * dpr);
        canvas.height = Math.round(height * dpr);

        const ctx = canvas.getContext("2d");
        if (!ctx) return;
        ctx.scale(dpr, dpr);
        ctx.clearRect(0, 0, width, height);

        const styles = getComputedStyle(document.documentElement);
        const fg = styles.getPropertyValue("--text-primary").trim() || "#ffffff";
        const muted = styles.getPropertyValue("--text-muted").trim() || "#666666";
        const gridLine = styles.getPropertyValue("--border-subtle").trim() || "#1c1c1c";

        const pad = { top: 20, right: 20, bottom: 28, left: 36 };
        const plotW = width - pad.left - pad.right;
        const plotH = height - pad.top - pad.bottom;

        ctx.font = "11px Inter, sans-serif";
        ctx.fillStyle = muted;
        ctx.strokeStyle = gridLine;
        ctx.lineWidth = 1;

        [0, 25, 50, 75, 100].forEach((val) => {
            const y = pad.top + plotH - (val / 100) * plotH;
            ctx.beginPath();
            ctx.moveTo(pad.left, y);
            ctx.lineTo(pad.left + plotW, y);
            ctx.stroke();
            ctx.fillText(String(val), 6, y + 4);
        });

        if (baselineScore != null && !Number.isNaN(Number(baselineScore))) {
            const baseY = pad.top + plotH - (Math.max(0, Math.min(100, Number(baselineScore))) / 100) * plotH;
            ctx.save();
            ctx.setLineDash([4, 4]);
            ctx.strokeStyle = muted;
            ctx.beginPath();
            ctx.moveTo(pad.left, baseY);
            ctx.lineTo(pad.left + plotW, baseY);
            ctx.stroke();
            ctx.restore();
        }

        const coords = points.map((p, idx) => {
            const x = points.length === 1 ? pad.left + plotW / 2 : pad.left + (idx / (points.length - 1)) * plotW;
            const rawVal = p.wellness ?? p.overall_wellness;
            const val = Math.max(0, Math.min(100, Number(rawVal != null ? rawVal : 75)));
            const y = pad.top + plotH - (val / 100) * plotH;
            const lbl = (p.date ? String(p.date).slice(5, 10) : String(p.timestamp || "").slice(5, 10)) || `#${idx + 1}`;
            return { x, y, val, label: lbl };
        });

        if (coords.length > 1) {
            ctx.beginPath();
            coords.forEach((pt, idx) => (idx === 0 ? ctx.moveTo(pt.x, pt.y) : ctx.lineTo(pt.x, pt.y)));
            ctx.strokeStyle = fg;
            ctx.lineWidth = 2;
            ctx.stroke();
        }

        coords.forEach((pt, idx) => {
            ctx.beginPath();
            ctx.arc(pt.x, pt.y, 4, 0, Math.PI * 2);
            ctx.fillStyle = fg;
            ctx.fill();
            if (points.length <= 10 || idx === 0 || idx === points.length - 1 || idx % 2 === 0) {
                ctx.fillStyle = muted;
                ctx.fillText(pt.label, Math.max(pad.left, Math.min(width - 40, pt.x - 14)), height - 8);
            }
        });
    }

    async function loadAnalytics() {
        const res = await fetch("/api/analytics/summary", { headers: authHeaders() });
        if (res.status === 401) {
            window.location.href = "/login";
            return;
        }
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        cachedSummary = data;

        const kpis = data.kpis || {};
        const memCount = Number(kpis.semantic_memories_count ?? data.semantic_memories_count ?? 0);
        const totalSess = Number(kpis.total_sessions ?? data.total_sessions ?? 0);
        const baseline = kpis.lifetime_wellness ?? kpis.baseline_wellness ?? data.baseline_wellness;
        const delta = Number(kpis.trajectory_delta ?? kpis.trend_delta ?? 0);
        const avgSemi = kpis.average_voice_semitones ?? data.average_voice_semitones;

        el("kpiSessions").textContent = String(totalSess);
        el("kpiMemoriesSub").textContent = `${memCount} remembered detail${memCount === 1 ? "" : "s"}`;
        el("kpiWellness").textContent = baseline != null ? `${Math.round(Number(baseline))}` : "—";
        el("kpiTrendDelta").textContent = kpis.trajectory_desc || (
            delta === 0 ? "Steady baseline trajectory" : `${delta > 0 ? "+" : ""}${delta.toFixed(1)} pts vs initial session`
        );
        el("kpiSemitones").textContent = avgSemi != null ? `${Number(avgSemi).toFixed(2)} st` : "—";
        const voiceSub = el("kpiVoiceMetaSub");
        if (voiceSub) {
            const avgPause = kpis.average_voice_pause_ratio;
            const avgBpm = kpis.average_voice_bpm;
            if (avgPause != null || avgBpm != null) {
                const pPct = avgPause != null ? `${Math.round(Number(avgPause) * 100)}% pauses` : "";
                const bTxt = avgBpm == null ? "" : (avgBpm >= 76 ? "Faster vocal pace" : (avgBpm <= 67 ? "Softer / slower pace" : "Steady voice pace"));
                voiceSub.textContent = [pPct, bTxt].filter(Boolean).join(" · ");
            }
        }
        el("kpiVaultCount").textContent = String(memCount);
        const gSub = el("kpiGroundingSub");
        if (gSub) {
            const gCnt = Number(kpis.grounding_count || 0);
            const gMin = Number(kpis.grounding_minutes || 0);
            const cCnt = Number(kpis.checkin_count || 0);
            gSub.textContent = `${gCnt} breath (${gMin} min) · ${cCnt} check-in${cCnt === 1 ? "" : "s"}`;
        }

        const profile = data.profile || {};
        const vaultScope = el("vaultScopeText");
        if (vaultScope && profile.user_name) {
            vaultScope.textContent = `${profile.user_name} • Private`;
        }

        el("profileContextText").textContent = profile.key_context || "Still getting to know your world.";
        renderTags(el("profileFactsTags"), profile.personal_facts || [], "None recorded yet", "", "fact");
        renderTags(el("profileThemesTags"), profile.recurring_stressors || profile.recurring_themes || [], "None observed yet", "", "stressor");

        const combinedStrengths = [
            ...(Array.isArray(profile.effective_coping) ? profile.effective_coping : []),
            ...(Array.isArray(data.observed_strengths) ? data.observed_strengths : []),
        ];
        renderTags(
            el("profileStrengthsTags"),
            Array.from(new Set(combinedStrengths.filter(Boolean))),
            "None noted yet",
            "strength"
        );
        const checkins = Array.isArray(data.checkin_logs) ? data.checkin_logs : [];
        const checkinItems = checkins.slice(0, 6).map((c) => {
            const d = String(c.created_at || "").slice(5, 10) || "Today";
            const n = c.note ? ` · ${c.note}` : "";
            return `${d}: Mood ${c.mood_score}/5, Stress ${c.stress_score}/5${n}`;
        });
        renderTags(el("recentCheckinsRow"), checkinItems, "No check-ins logged yet", "");

        renderSymptoms(data.symptoms || []);
        renderTimeline(data.timeline || []);
        drawTrajectoryChart(data.timeline || [], baseline);
        void escapeNode;
    }

    async function downloadMarkdownReport() {
        const btn = el("exportReportBtn");
        if (btn) btn.disabled = true;
        try {
            const res = await fetch("/api/analytics/export/download", { headers: authHeaders() });
            if (!res.ok) throw new Error(`Export failed (${res.status})`);
            const blob = await res.blob();
            const url = URL.createObjectURL(blob);
            const a = document.createElement("a");
            a.href = url;
            a.download = "arogya_offline_wellness_report.md";
            document.body.appendChild(a);
            a.click();
            a.remove();
            URL.revokeObjectURL(url);
        } catch (err) {
            console.error("[Analytics] Export error:", err);
        } finally {
            if (btn) btn.disabled = false;
        }
    }

    applySavedTheme();
    document.addEventListener("DOMContentLoaded", () => {
        const themeBtn = el("themeToggleBtn");
        if (themeBtn) themeBtn.addEventListener("click", toggleTheme);

        const exportBtn = el("exportReportBtn");
        if (exportBtn) exportBtn.addEventListener("click", downloadMarkdownReport);

        loadAnalytics().catch((err) => {
            console.error("[Analytics] Load failed:", err);
        });

        window.addEventListener("resize", () => {
            if (cachedSummary) {
                drawTrajectoryChart(cachedSummary.timeline || [], cachedSummary.kpis?.baseline_wellness);
            }
        });
    });
})();
