/* Arogya Local Vault Auth & Portable .arogya Restore Controller */

let selectedProfileId = null;

document.addEventListener("DOMContentLoaded", () => {
    const card = document.getElementById("slidingCard");
    document.getElementById("btnSwitchToSignUp")?.addEventListener("click", () => card?.classList.add("is-signup"));
    document.getElementById("btnSwitchToLogin")?.addEventListener("click", () => card?.classList.remove("is-signup"));
    document.getElementById("localUsernameInput")?.addEventListener("input", () => {
        selectedProfileId = null;
    });

    document.getElementById("btnLocalLogin")?.addEventListener("click", () => submitAuth("login"));
    document.getElementById("btnLocalSignup")?.addEventListener("click", () => submitAuth("signup"));

    document.getElementById("localPasswordInput")?.addEventListener("keydown", (e) => {
        if (e.key === "Enter") submitAuth("login");
    });
    document.getElementById("signupPasswordInput")?.addEventListener("keydown", (e) => {
        if (e.key === "Enter") submitAuth("signup");
    });

    document.getElementById("toggleImportBackupBtn")?.addEventListener("click", () => {
        document.getElementById("importBackupPanel")?.classList.toggle("hidden");
    });
    document.getElementById("btnImportBackup")?.addEventListener("click", submitBackupImport);

    const langSel = document.getElementById("loginLangSelect");
    const savedPref = localStorage.getItem("arogya_language_pref") || "auto";
    if (langSel) {
        langSel.value = savedPref;
        langSel.addEventListener("change", () => {
            const next = langSel.value || "auto";
            localStorage.setItem("arogya_language_pref", next);
            window.ArogyaI18n?.applyTranslations(next);
        });
    }
    window.ArogyaI18n?.applyTranslations(savedPref);

    loadLocalProfiles();
});

function showToast(msg) {
    const toast = document.getElementById("loginToast");
    const msgEl = document.getElementById("toastMessage");
    if (!toast || !msgEl) return;
    msgEl.textContent = msg;
    toast.classList.remove("hidden");
    setTimeout(() => toast.classList.add("hidden"), 3500);
}

async function loadLocalProfiles() {
    const wrap = document.getElementById("existingProfilesList");
    if (!wrap) return;
    try {
        const res = await fetch("/api/auth/profiles");
        const data = await res.json();
        const profiles = data.profiles || [];
        const maxUsers = Number(data.max_users || 7);
        const count = Number(data.count ?? profiles.length);
        const slotEl = document.getElementById("accountSlotsBadge");
        if (slotEl) {
            slotEl.textContent = `· ${count}/${maxUsers} slots`;
        }
        const signupBtn = document.getElementById("btnLocalSignup");
        if (signupBtn && count >= maxUsers) {
            signupBtn.title = `Prototype limit reached (${maxUsers} accounts max)`;
        }
        wrap.innerHTML = "";
        profiles.forEach((p) => {
            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = "profile-pill";
            btn.title = p.display_name;
            btn.textContent = p.has_password ? `🔒 ${p.display_name}` : `${p.display_name}`;
            btn.addEventListener("click", () => {
                selectedProfileId = p.id;
                const nameInput = document.getElementById("localUsernameInput");
                if (nameInput) nameInput.value = p.display_name;
                if (!p.has_password) {
                    submitAuth("login");
                } else {
                    document.getElementById("localPasswordInput")?.focus();
                }
            });
            wrap.appendChild(btn);
        });
    } catch (_) {}
}

async function submitAuth(mode) {
    const name = mode === "signup"
        ? (document.getElementById("signupPreferredNameInput")?.value || "").trim()
        : (document.getElementById("localUsernameInput")?.value || "").trim();
    const password = mode === "signup"
        ? (document.getElementById("signupPasswordInput")?.value || "")
        : (document.getElementById("localPasswordInput")?.value || "");

    if (!name) {
        showToast("Please enter your profile name.");
        return;
    }

    const payload = mode === "login" && selectedProfileId
        ? { name, password: password || null, user_id: selectedProfileId }
        : { name, password: password || null };

    try {
        const res = await fetch(`/api/auth/${mode}`, {
            method: "POST",
            credentials: "include",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
        });
        const data = await res.json();
        if (!res.ok) {
            showToast(data.detail || "Authentication failed.");
            return;
        }
        if (data.session_token) {
            localStorage.setItem("arogya_offline_token", data.session_token);
        }
        window.location.href = "/";
    } catch (_) {
        showToast("Offline server unreachable.");
    }
}

async function submitBackupImport() {
    const fileInput = document.getElementById("importBackupFileInput");
    const pass = (document.getElementById("importBackupPassphraseInput")?.value || "");
    const file = fileInput?.files?.[0];
    if (!file) {
        showToast("Please choose a .arogya backup file.");
        return;
    }
    if (!pass) {
        showToast("Please enter the backup passphrase.");
        return;
    }

    const formData = new FormData();
    formData.append("file", file);
    formData.append("passphrase", pass);

    try {
        const res = await fetch("/api/auth/backup/import", {
            method: "POST",
            credentials: "include",
            body: formData,
        });
        const data = await res.json();
        if (!res.ok) {
            showToast(data.detail || "Could not restore backup.");
            return;
        }
        if (data.session_token) {
            localStorage.setItem("arogya_offline_token", data.session_token);
        }
        window.location.href = "/";
    } catch (_) {
        showToast("Offline restore failed.");
    }
}
