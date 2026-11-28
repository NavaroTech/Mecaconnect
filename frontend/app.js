(() => {
  const API_BASE =
    window.MECACONNECT_API_BASE ||
    (window.location.hostname === "localhost" || window.location.hostname === "127.0.0.1"
      ? "http://localhost:5000/api"
      : "https://mecaconnect-api.onrender.com/api");

  const STORAGE_USER_KEY = "mecaconnect_user";
  const STORAGE_TOKEN_KEY = "mecaconnect_token";

  const PROTECTED_PAGES = new Set([
    "chauffeur.html",
    "mecanicien.html",
    "demande.html",
    "paiement.html",
    "notifications.html",
    "profil.html",
    "admin.html"
  ]);

  function getCurrentPage() {
    const raw = window.location.pathname.split("/").pop() || "index.html";
    return raw.toLowerCase();
  }

  function getStoredUser() {
    try {
      const raw = localStorage.getItem(STORAGE_USER_KEY);
      if (!raw) return null;
      const parsed = JSON.parse(raw);
      return parsed && typeof parsed === "object" ? parsed : null;
    } catch (_) {
      return null;
    }
  }

  function getStoredToken() {
    const user = getStoredUser();
    return localStorage.getItem(STORAGE_TOKEN_KEY) || (user && user.token) || "";
  }

  function isAuthenticated() {
    const user = getStoredUser();
    const token = getStoredToken();
    return Boolean(user && (user.id || user.email || user.telephone || token));
  }

  function saveSession(user, token) {
    if (user) {
      localStorage.setItem(STORAGE_USER_KEY, JSON.stringify(user));
    }
    if (token) {
      localStorage.setItem(STORAGE_TOKEN_KEY, token);
    } else if (user && user.token) {
      localStorage.setItem(STORAGE_TOKEN_KEY, user.token);
    }
  }

  function clearSession() {
    localStorage.removeItem(STORAGE_USER_KEY);
    localStorage.removeItem(STORAGE_TOKEN_KEY);
  }

  function getDefaultHomeForRole(role) {
    if (role === "admin") return "admin.html";
    if (role === "mecanicien") return "mecanicien.html";
    if (role === "chauffeur") return "chauffeur.html";
    return "profil.html";
  }

  // Protection des pages privées et séparation stricte des rôles Chauffeur / Mécanicien
  function enforceRouteAccess() {
    const page = getCurrentPage();
    const loggedIn = isAuthenticated();
    const user = getStoredUser();

    if (PROTECTED_PAGES.has(page) && !loggedIn) {
      window.location.replace(`connexion.html?next=${encodeURIComponent(page)}`);
      return false;
    }

    if (loggedIn && user) {
      const role = (user.role || "").toLowerCase();
      if (role === "chauffeur" && (page === "mecanicien.html" || page === "admin.html")) {
        window.location.replace("chauffeur.html");
        return false;
      }
      if (role === "mecanicien" && (page === "chauffeur.html" || page === "demande.html" || page === "admin.html")) {
        window.location.replace("mecanicien.html");
        return false;
      }
      if (page === "admin.html" && role !== "admin") {
        window.location.replace(getDefaultHomeForRole(role));
        return false;
      }
    }

    return true;
  }

  if (!enforceRouteAccess()) {
    return;
  }

  function normalizeGuineaPhone(phone) {
    const digits = String(phone || "").replace(/\D/g, "");
    if (!digits) return "";
    if (digits.startsWith("224") && digits.length === 12) {
      return `+${digits}`;
    }
    if (digits.length === 9 && digits.startsWith("6")) {
      return `+224${digits}`;
    }
    return String(phone || "").trim();
  }

  function isValidGuineaPhone(phone) {
    return /^\+2246\d{8}$/.test(normalizeGuineaPhone(phone));
  }

  function formatGnf(value) {
    const amount = Number(value || 0);
    if (Number.isNaN(amount)) return "0 GNF";
    return `${Math.round(amount).toLocaleString("fr-FR")} GNF`;
  }

  function escapeHtml(text) {
    return String(text ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#039;");
  }

  async function apiRequest(endpoint, options = {}) {
    const token = getStoredToken();
    const headers = {
      "Content-Type": "application/json",
      ...(options.headers || {})
    };
    if (token) {
      headers.Authorization = `Bearer ${token}`;
    }

    const response = await fetch(`${API_BASE}${endpoint}`, {
      ...options,
      headers
    });

    const contentType = response.headers.get("content-type") || "";
    const data = contentType.includes("application/json")
      ? await response.json()
      : { message: await response.text() };

    if (!response.ok) {
      throw new Error(data.error || data.message || `Erreur serveur (${response.status})`);
    }
    return data;
  }

  function setStatusMessage(target, text, type = "info") {
    const el = typeof target === "string" ? document.getElementById(target) : target;
    if (!el) return;
    el.textContent = text || "";
    el.classList.remove("hidden");
    if (!text) {
      el.classList.add("hidden");
      return;
    }
    el.style.display = "block";
    el.style.color = type === "success" ? "#15803d" : type === "error" ? "#dc2626" : "#1d4ed8";
  }

  // Supprime tout élément technique résiduel (Vérification API, Tester l'API, etc.)
  function removeTechnicalWidgets() {
    ["btnTestApi", "apiStatusBadge", "quickEstimateSection"].forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.remove();
    });
  }

  // Menu mobile à trois barres horizontales (Hamburger)
  function initMobileHamburgerMenu() {
    const toggleBtn = document.getElementById("mobileMenuToggle");
    const mainNav = document.getElementById("mainNav");
    if (!toggleBtn || !mainNav) return;

    toggleBtn.addEventListener("click", () => {
      const isOpen = mainNav.classList.toggle("open");
      toggleBtn.setAttribute("aria-expanded", isOpen ? "true" : "false");
    });

    mainNav.querySelectorAll("a").forEach((link) => {
      link.addEventListener("click", () => {
        mainNav.classList.remove("open");
        toggleBtn.setAttribute("aria-expanded", "false");
      });
    });
  }

  // Navigation dynamique :
  // - Visiteur non connecté : voit toutes les rubriques (Chauffeur, Mécanicien, etc.), mais cliquer dessus redirige vers connexion.html
  // - Utilisateur connecté : séparation stricte (Chauffeur ne voit pas Mécanicien, et inversement)
  function updateNavigationAndAccess() {
    const user = getStoredUser();
    const loggedIn = isAuthenticated();
    const role = (user?.role || "").toLowerCase();

    const greetingEl = document.getElementById("userGreeting");
    if (greetingEl) {
      if (loggedIn && user) {
        const displayName = user.nom || user.telephone || user.email || "Membre";
        greetingEl.innerHTML = `Bonjour, <strong>${escapeHtml(displayName)}</strong>`;
      } else {
        greetingEl.innerHTML = `Bonjour, <strong>Invité</strong>`;
      }
    }

    document.querySelectorAll("[data-guest-only]").forEach((el) => {
      el.style.display = loggedIn ? "none" : "";
    });
    document.querySelectorAll("[data-auth-only]").forEach((el) => {
      el.style.display = loggedIn ? "" : "none";
    });

    // Filtrage strict par rôle une fois connecté
    document.querySelectorAll("[data-role-only]").forEach((el) => {
      const allowedRoles = (el.getAttribute("data-role-only") || "")
        .split(",")
        .map((r) => r.trim().toLowerCase())
        .filter(Boolean);

      if (!loggedIn) {
        // Visiteur : voit les rubriques pour découvrir la plateforme
        el.style.display = "";
      } else if (allowedRoles.includes(role)) {
        el.style.display = "";
      } else {
        el.style.display = "none";
      }
    });

    // Intercepter les clics des visiteurs non connectés vers les espaces privés -> redirection vers connexion.html
    document.querySelectorAll("a[href]").forEach((link) => {
      const rawHref = link.getAttribute("href") || "";
      const targetPage = rawHref.split("?")[0].toLowerCase();
      if (!PROTECTED_PAGES.has(targetPage)) return;

      if (!loggedIn && !link.dataset.guestRedirectBound) {
        link.dataset.guestRedirectBound = "1";
        link.addEventListener("click", (e) => {
          e.preventDefault();
          window.location.href = `connexion.html?next=${encodeURIComponent(targetPage)}`;
        });
      }
    });

    document.querySelectorAll("#logoutBtn, [data-auth-logout]").forEach((btn) => {
      if (btn.dataset.logoutBound) return;
      btn.dataset.logoutBound = "1";
      btn.addEventListener("click", () => {
        clearSession();
        window.location.href = "connexion.html";
      });
    });
  }

  // Page de connexion (connexion.html)
  function initLoginPage() {
    const form = document.getElementById("loginForm");
    if (!form) return;

    const statusBox = document.getElementById("loginStatus");
    const params = new URLSearchParams(window.location.search);
    const nextTarget = params.get("next");

    const noticeEl = document.getElementById("loginRedirectNotice");
    if (noticeEl && nextTarget) {
      noticeEl.textContent = "Connectez-vous pour accéder à cet espace, ou créez un compte gratuitement ci-dessous.";
      noticeEl.classList.remove("hidden");
    }

    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const rawIdentifier = (document.getElementById("loginIdentifier")?.value || "").trim();
      const password = document.getElementById("loginPassword")?.value || "";

      if (!rawIdentifier || !password) {
        setStatusMessage(statusBox, "Veuillez saisir votre numéro de téléphone (+224) ou e-mail ainsi que votre mot de passe.", "error");
        return;
      }

      const isEmail = rawIdentifier.includes("@");
      const identifier = isEmail ? rawIdentifier.toLowerCase() : normalizeGuineaPhone(rawIdentifier);

      if (!isEmail && !isValidGuineaPhone(identifier)) {
        setStatusMessage(statusBox, "Format téléphone invalide. Utilisez +2246XXXXXXXX ou une adresse e-mail.", "error");
        return;
      }

      setStatusMessage(statusBox, "Connexion en cours...", "info");

      try {
        const res = await apiRequest("/auth/login", {
          method: "POST",
          body: JSON.stringify({
            identifier,
            email: isEmail ? identifier : undefined,
            telephone: !isEmail ? identifier : undefined,
            password
          })
        });

        const user = res.user || res.utilisateur || res;
        saveSession(user, res.token || user.token || "");
        setStatusMessage(statusBox, "Connexion réussie. Redirection...", "success");

        const role = (user.role || "chauffeur").toLowerCase();
        if (nextTarget && PROTECTED_PAGES.has(nextTarget.toLowerCase())) {
          window.location.href = nextTarget;
        } else {
          window.location.href = getDefaultHomeForRole(role);
        }
      } catch (err) {
        setStatusMessage(statusBox, `Erreur de connexion : ${err.message}`, "error");
      }
    });
  }

  // Page d'inscription (inscription.html) :
  // - Choix entre Numéro de téléphone (+224) OU Adresse e-mail
  // - Vérification OTP à 6 chiffres valable 15 min avec message "Ne partagez ce code à personne"
  function initRegisterPage() {
    const form = document.getElementById("registerForm");
    if (!form) return;

    const state = {
      channel: "sms", // "sms" (téléphone) ou "email"
      verified: false,
      expiresAt: null,
      timerId: null,
      selfieDataUrl: ""
    };

    const statusBox = document.getElementById("registerStatus");
    const countdownEl = document.getElementById("otpCountdown");
    const tabPhoneBtn = document.getElementById("tabPhoneChannel");
    const tabEmailBtn = document.getElementById("tabEmailChannel");
    const phoneBlock = document.getElementById("phoneRegisterBlock");
    const emailBlock = document.getElementById("emailRegisterBlock");

    const phoneInput = document.getElementById("regPhone");
    const emailInput = document.getElementById("regEmail");
    const otpInput = document.getElementById("otpCodeInput");
    const sendOtpBtn = document.getElementById("sendOtpBtn");
    const verifyOtpBtn = document.getElementById("verifyOtpBtn");

    function resetOtpTimer() {
      if (state.timerId) {
        clearInterval(state.timerId);
        state.timerId = null;
      }
      state.expiresAt = null;
      state.verified = false;
      if (countdownEl) {
        countdownEl.textContent = "";
      }
    }

    function switchChannel(newChannel) {
      state.channel = newChannel;
      resetOtpTimer();
      if (otpInput) otpInput.value = "";
      if (tabPhoneBtn && tabEmailBtn && phoneBlock && emailBlock) {
        if (newChannel === "sms") {
          tabPhoneBtn.classList.add("active");
          tabEmailBtn.classList.remove("active");
          phoneBlock.classList.remove("hidden");
          emailBlock.classList.add("hidden");
        } else {
          tabEmailBtn.classList.add("active");
          tabPhoneBtn.classList.remove("active");
          emailBlock.classList.remove("hidden");
          phoneBlock.classList.add("hidden");
        }
      }
    }

    if (tabPhoneBtn) tabPhoneBtn.addEventListener("click", () => switchChannel("sms"));
    if (tabEmailBtn) tabEmailBtn.addEventListener("click", () => switchChannel("email"));

    function startCountdown(expiresAtIso) {
      if (state.timerId) clearInterval(state.timerId);
      state.expiresAt = expiresAtIso
        ? new Date(expiresAtIso).getTime()
        : Date.now() + 15 * 60 * 1000;

      const updateTick = () => {
        const remaining = state.expiresAt - Date.now();
        if (remaining <= 0) {
          clearInterval(state.timerId);
          state.timerId = null;
          state.verified = false;
          if (countdownEl) {
            countdownEl.textContent = "Ce code à 6 chiffres a expiré (validité : 15 min). Renvoyez un nouveau code.";
            countdownEl.style.color = "#dc2626";
          }
          return;
        }
        const totalSec = Math.floor(remaining / 1000);
        const min = String(Math.floor(totalSec / 60)).padStart(2, "0");
        const sec = String(totalSec % 60).padStart(2, "0");
        if (countdownEl) {
          countdownEl.textContent = `Code à 6 chiffres valable ${min}:${sec} (expire dans 15 min). Ne partagez ce code à personne.`;
          countdownEl.style.color = "#1d4ed8";
        }
      };

      updateTick();
      state.timerId = setInterval(updateTick, 1000);
    }

    if (sendOtpBtn) {
      sendOtpBtn.addEventListener("click", async () => {
        let target = "";
        if (state.channel === "sms") {
          target = normalizeGuineaPhone(phoneInput?.value || "");
          if (phoneInput) phoneInput.value = target;
          if (!isValidGuineaPhone(target)) {
            setStatusMessage(statusBox, "Numéro guinéen invalide. Utilisez le format +2246XXXXXXXX.", "error");
            return;
          }
        } else {
          target = (emailInput?.value || "").trim().toLowerCase();
          if (!target || !target.includes("@")) {
            setStatusMessage(statusBox, "Veuillez saisir une adresse e-mail valide.", "error");
            return;
          }
        }

        try {
          state.verified = false;
          setStatusMessage(statusBox, "Envoi du code de vérification à 6 chiffres...", "info");
          const res = await apiRequest("/auth/send-otp", {
            method: "POST",
            body: JSON.stringify({
              channel: state.channel,
              target,
              code_length: 6,
              expires_in_minutes: 15
            })
          });

          startCountdown(res.expires_at);
          const channelLabel = state.channel === "sms" ? `par SMS au ${target}` : `par e-mail à ${target}`;
          const testHint = res.dev_code ? ` [Code test : ${res.dev_code}]` : "";
          setStatusMessage(
            statusBox,
            `Code à 6 chiffres envoyé ${channelLabel}. Ce code expire dans 15 minutes. Ne partagez ce code à personne.${testHint}`,
            "success"
          );
        } catch (err) {
          setStatusMessage(statusBox, err.message, "error");
        }
      });
    }

    if (verifyOtpBtn) {
      verifyOtpBtn.addEventListener("click", async () => {
        const target =
          state.channel === "sms"
            ? normalizeGuineaPhone(phoneInput?.value || "")
            : (emailInput?.value || "").trim().toLowerCase();
        const code = (otpInput?.value || "").replace(/\D/g, "").trim();
        if (otpInput) otpInput.value = code;

        if (!/^\d{6}$/.test(code)) {
          setStatusMessage(statusBox, "Veuillez saisir le code exact à 6 chiffres.", "error");
          return;
        }
        if (state.expiresAt && Date.now() > state.expiresAt) {
          state.verified = false;
          setStatusMessage(statusBox, "Ce code a expiré après 15 minutes. Veuillez en demander un nouveau.", "error");
          return;
        }

        try {
          await apiRequest("/auth/verify-otp", {
            method: "POST",
            body: JSON.stringify({
              channel: state.channel,
              target,
              code
            })
          });
          state.verified = true;
          if (state.timerId) {
            clearInterval(state.timerId);
            state.timerId = null;
          }
          if (countdownEl) {
            countdownEl.textContent = "Identifiant vérifié avec succès.";
            countdownEl.style.color = "#15803d";
          }
          setStatusMessage(statusBox, "Vérification réussie ! Vous pouvez finaliser la création du compte.", "success");
        } catch (err) {
          state.verified = false;
          setStatusMessage(statusBox, err.message, "error");
        }
      });
    }

    // Caméra Selfie KYC (optionnelle ou requise selon configuration)
    const startCameraBtn = document.getElementById("startCameraBtn");
    const captureSelfieBtn = document.getElementById("captureSelfieBtn");
    const videoEl = document.getElementById("kycVideo");
    const canvasEl = document.getElementById("kycCanvas");
    const selfiePreview = document.getElementById("selfiePreview");
    let mediaStream = null;

    if (startCameraBtn && videoEl) {
      startCameraBtn.addEventListener("click", async () => {
        try {
          mediaStream = await navigator.mediaDevices.getUserMedia({
            video: { facingMode: "user" },
            audio: false
          });
          videoEl.srcObject = mediaStream;
          videoEl.classList.remove("hidden");
          await videoEl.play();
          setStatusMessage(statusBox, "Caméra activée. Capturez votre selfie de vérification.", "info");
        } catch (err) {
          setStatusMessage(statusBox, `Caméra indisponible : ${err.message}`, "error");
        }
      });
    }

    if (captureSelfieBtn && videoEl && canvasEl) {
      captureSelfieBtn.addEventListener("click", () => {
        if (!videoEl.videoWidth) {
          setStatusMessage(statusBox, "Activez d'abord la caméra.", "error");
          return;
        }
        canvasEl.width = videoEl.videoWidth;
        canvasEl.height = videoEl.videoHeight;
        canvasEl.getContext("2d").drawImage(videoEl, 0, 0, canvasEl.width, canvasEl.height);
        state.selfieDataUrl = canvasEl.toDataURL("image/jpeg", 0.85);
        if (selfiePreview) {
          selfiePreview.src = state.selfieDataUrl;
          selfiePreview.classList.remove("hidden");
        }
        if (mediaStream) {
          mediaStream.getTracks().forEach((t) => t.stop());
          mediaStream = null;
        }
        setStatusMessage(statusBox, "Selfie capturé avec succès.", "success");
      });
    }

    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const nom = (document.getElementById("regNom")?.value || "").trim();
      const role = document.getElementById("regRole")?.value || "chauffeur";
      const ville = (document.getElementById("regVille")?.value || "Conakry").trim();
      const password = document.getElementById("regPassword")?.value || "";
      const telephone = state.channel === "sms" ? normalizeGuineaPhone(phoneInput?.value || "") : "";
      const email = state.channel === "email" ? (emailInput?.value || "").trim().toLowerCase() : "";

      if (!nom || !password) {
        setStatusMessage(statusBox, "Veuillez renseigner votre nom complet et un mot de passe.", "error");
        return;
      }
      if (state.channel === "sms" && !isValidGuineaPhone(telephone)) {
        setStatusMessage(statusBox, "Veuillez saisir un numéro de téléphone guinéen valide (+2246XXXXXXXX).", "error");
        return;
      }
      if (state.channel === "email" && (!email || !email.includes("@"))) {
        setStatusMessage(statusBox, "Veuillez saisir une adresse e-mail valide.", "error");
        return;
      }
      if (!state.verified) {
        setStatusMessage(
          statusBox,
          "Veuillez d'abord vérifier le code à 6 chiffres reçu par SMS ou e-mail avant de créer votre compte.",
          "error"
        );
        return;
      }

      try {
        setStatusMessage(statusBox, "Création de votre compte en cours...", "info");
        const res = await apiRequest("/auth/register", {
          method: "POST",
          body: JSON.stringify({
            nom,
            telephone: telephone || undefined,
            email: email || undefined,
            role,
            ville,
            password,
            verification_channel: state.channel,
            verified: true,
            selfie_data: state.selfieDataUrl || undefined
          })
        });

        const user = res.user || res.utilisateur || res;
        saveSession(user, res.token || user.token || "");
        setStatusMessage(statusBox, "Compte créé avec succès ! Redirection...", "success");
        window.location.href = getDefaultHomeForRole((user.role || role).toLowerCase());
      } catch (err) {
        setStatusMessage(statusBox, `Échec de l'inscription : ${err.message}`, "error");
      }
    });
  }

  // Page de paiement GNF (paiement.html) :
  // - Choix entre plusieurs modes : Orange Money, MTN MoMo, Carte Bancaire, Espèces
  // - Si Orange Money : choix entre redirection vers son compte Orange Money OU saisie d'un code promo/autorisation Orange Money
  function initPaymentPage() {
    if (getCurrentPage() !== "paiement.html") return;
    const form = document.getElementById("paymentForm");
    if (!form) return;

    const statusBox = document.getElementById("paymentStatus");
    const historyContainer = document.getElementById("paymentsHistoryList");
    const omSubpanel = document.getElementById("orangeMoneyOptionsPanel");
    const omPromoInputGroup = document.getElementById("omPromoCodeGroup");
    const omRedirectInfo = document.getElementById("omRedirectInfo");
    const user = getStoredUser();

    let selectedMethod = "orange_money";
    let selectedOmMode = "redirect"; // "redirect" ou "promo_code"

    function updatePaymentModeUI() {
      document.querySelectorAll(".payment-method-card").forEach((card) => {
        card.classList.toggle("active", card.dataset.method === selectedMethod);
      });

      if (omSubpanel) {
        omSubpanel.classList.toggle("hidden", selectedMethod !== "orange_money");
      }

      if (omPromoInputGroup && omRedirectInfo) {
        if (selectedOmMode === "promo_code") {
          omPromoInputGroup.classList.remove("hidden");
          omRedirectInfo.classList.add("hidden");
        } else {
          omPromoInputGroup.classList.add("hidden");
          omRedirectInfo.classList.remove("hidden");
        }
      }
    }

    document.querySelectorAll(".payment-method-card").forEach((card) => {
      card.addEventListener("click", () => {
        selectedMethod = card.dataset.method || "orange_money";
        updatePaymentModeUI();
      });
    });

    document.querySelectorAll("input[name='omValidationMode']").forEach((radio) => {
      radio.addEventListener("change", () => {
        selectedOmMode = radio.value;
        updatePaymentModeUI();
      });
    });

    const amountInput = document.getElementById("amountGnf");
    const formattedSpan = document.getElementById("formattedAmount");
    if (amountInput && formattedSpan) {
      const refreshAmount = () => {
        formattedSpan.textContent = `Montant à régler : ${formatGnf(amountInput.value)}`;
      };
      amountInput.addEventListener("input", refreshAmount);
      refreshAmount();
    }

    async function loadPayments() {
      if (!historyContainer) return;
      try {
        const data = await apiRequest("/payments");
        const payments = Array.isArray(data) ? data : data.payments || [];
        if (!payments.length) {
          historyContainer.innerHTML = "<p>Aucune transaction GNF enregistrée.</p>";
          return;
        }
        historyContainer.innerHTML = payments
          .map(
            (p) => `
            <div class="card" style="margin-bottom:10px;">
              <strong>${formatGnf(p.montant_gnf)}</strong> — ${escapeHtml(p.operateur || p.mode_paiement || "Orange Money")}
              <div>Statut : <strong>${escapeHtml(p.statut || "confirme")}</strong></div>
            </div>`
          )
          .join("");
      } catch (err) {
        historyContainer.innerHTML = `<p style="color:#dc2626;">${escapeHtml(err.message)}</p>`;
      }
    }

    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const montantGnf = Number(amountInput?.value || 0);
      const telephone = normalizeGuineaPhone(document.getElementById("payPhone")?.value || user?.telephone || "");
      const omPromoCode = (document.getElementById("omPromoCode")?.value || "").trim();

      if (montantGnf <= 0) {
        setStatusMessage(statusBox, "Veuillez saisir un montant valide en GNF.", "error");
        return;
      }

      if (selectedMethod === "orange_money") {
        if (!isValidGuineaPhone(telephone)) {
          setStatusMessage(statusBox, "Saisissez votre numéro Orange Money Guinée (+2246XXXXXXXX).", "error");
          return;
        }
        if (selectedOmMode === "promo_code" && !omPromoCode) {
          setStatusMessage(
            statusBox,
            "Veuillez insérer le code promo / code de paiement généré par Orange Money pour confirmer.",
            "error"
          );
          return;
        }
      }

      try {
        setStatusMessage(statusBox, "Initialisation du paiement en GNF...", "info");
        const res = await apiRequest("/payments", {
          method: "POST",
          body: JSON.stringify({
            user_id: user?.id,
            montant_gnf: montantGnf,
            mode_paiement: selectedMethod,
            operateur: selectedMethod,
            om_validation_mode: selectedMethod === "orange_money" ? selectedOmMode : undefined,
            om_promo_code: selectedMethod === "orange_money" && selectedOmMode === "promo_code" ? omPromoCode : undefined,
            telephone
          })
        });

        // Si Orange Money avec redirection vers le compte/portail Orange Money
        if (selectedMethod === "orange_money" && selectedOmMode === "redirect") {
          const paymentUrl =
            res.payment_url ||
            res.redirect_url ||
            `https://webpayment.orange-money.com/gn?amount=${encodeURIComponent(montantGnf)}&msisdn=${encodeURIComponent(telephone)}`;

          setStatusMessage(
            statusBox,
            `Redirection vers votre espace Orange Money pour confirmer le paiement de ${formatGnf(montantGnf)}...`,
            "success"
          );
          setTimeout(() => {
            window.location.href = paymentUrl;
          }, 1200);
          return;
        }

        setStatusMessage(
          statusBox,
          `Paiement de ${formatGnf(montantGnf)} confirmé avec succès !`,
          "success"
        );
        loadPayments();
      } catch (err) {
        setStatusMessage(statusBox, err.message, "error");
      }
    });

    updatePaymentModeUI();
    loadPayments();
  }

  // Page profil (profil.html)
  function initProfilePage() {
    if (getCurrentPage() !== "profil.html") return;
    const user = getStoredUser();
    if (!user) return;

    const map = {
      profileName: user.nom || "Membre",
      profileEmail: user.email || "Non renseigné",
      profilePhone: user.telephone || "Non renseigné",
      profileRole: (user.role || "chauffeur").toUpperCase(),
      profileCity: user.ville || "Conakry"
    };
    Object.entries(map).forEach(([id, val]) => {
      const el = document.getElementById(id);
      if (el) el.textContent = val;
    });
  }

  // Page chauffeur & demande (chauffeur.html, demande.html)
  function initDriverPage() {
    if (!["chauffeur.html", "demande.html"].includes(getCurrentPage())) return;
    const form = document.getElementById("breakdownForm");
    const listContainer = document.getElementById("driverRequestsList");
    const user = getStoredUser();

    async function loadRequests() {
      if (!listContainer) return;
      try {
        const data = await apiRequest("/interventions");
        const items = Array.isArray(data) ? data : data.interventions || [];
        if (!items.length) {
          listContainer.innerHTML = "<p>Aucune demande d'intervention enregistrée.</p>";
          return;
        }
        listContainer.innerHTML = items
          .map(
            (item) => `
            <div class="card" style="margin-bottom:12px;">
              <strong>${escapeHtml(item.type_panne || "Dépannage")}</strong>
              <p>Lieu : ${escapeHtml(item.localisation || "Conakry")} — Tarif : ${formatGnf(item.montant_gnf)}</p>
              <p>Statut : <strong>${escapeHtml(item.statut || "en_attente")}</strong></p>
            </div>`
          )
          .join("");
      } catch (err) {
        listContainer.innerHTML = `<p style="color:#dc2626;">${escapeHtml(err.message)}</p>`;
      }
    }

    if (form) {
      const statusBox = document.getElementById("driverStatus");
      form.addEventListener("submit", async (e) => {
        e.preventDefault();
        const typePanne = (document.getElementById("typePanne")?.value || "Panne mécanique").trim();
        const localisation = (document.getElementById("localisation")?.value || "Conakry").trim();
        const description = (document.getElementById("descriptionPanne")?.value || "").trim();
        const montantGnf = Number(document.getElementById("amountGnf")?.value || 150000);

        try {
          setStatusMessage(statusBox, "Envoi de votre demande...", "info");
          await apiRequest("/interventions", {
            method: "POST",
            body: JSON.stringify({
              chauffeur_id: user?.id,
              chauffeur_nom: user?.nom,
              type_panne: typePanne,
              localisation,
              description,
              montant_gnf: montantGnf
            })
          });
          setStatusMessage(statusBox, "Demande envoyée aux mécaniciens proches.", "success");
          form.reset();
          loadRequests();
        } catch (err) {
          setStatusMessage(statusBox, err.message, "error");
        }
      });
    }

    loadRequests();
  }

  // Page mécanicien (mecanicien.html)
  function initMechanicPage() {
    if (getCurrentPage() !== "mecanicien.html") return;
    const container = document.getElementById("mechanicMissionsList");
    const user = getStoredUser();

    async function loadMissions() {
      if (!container) return;
      try {
        const data = await apiRequest("/interventions");
        const items = Array.isArray(data) ? data : data.interventions || [];
        if (!items.length) {
          container.innerHTML = "<p>Aucune mission disponible pour le moment.</p>";
          return;
        }
        container.innerHTML = items
          .map(
            (item) => `
            <div class="card" style="margin-bottom:12px;">
              <h4>${escapeHtml(item.type_panne || "Intervention")} — ${escapeHtml(item.localisation || "Guinée")}</h4>
              <p>${escapeHtml(item.description || "")}</p>
              <p>Montant : <strong>${formatGnf(item.montant_gnf)}</strong> | Statut : <strong>${escapeHtml(item.statut || "en_attente")}</strong></p>
              <div style="display:flex;gap:8px;">
                <button type="button" class="btn btn-primary" data-mission-id="${item.id}" data-next-status="acceptee">Accepter</button>
                <button type="button" class="btn btn-secondary" data-mission-id="${item.id}" data-next-status="terminee">Terminer</button>
              </div>
            </div>`
          )
          .join("");

        container.querySelectorAll("button[data-mission-id]").forEach((btn) => {
          btn.addEventListener("click", async () => {
            try {
              await apiRequest(`/interventions/${btn.dataset.missionId}/status`, {
                method: "PATCH",
                body: JSON.stringify({
                  statut: btn.dataset.nextStatus,
                  mecanicien_id: user?.id,
                  mecanicien_nom: user?.nom
                })
              });
              loadMissions();
            } catch (err) {
              alert(err.message);
            }
          });
        });
      } catch (err) {
        container.innerHTML = `<p style="color:#dc2626;">${escapeHtml(err.message)}</p>`;
      }
    }

    loadMissions();
  }

  document.addEventListener("DOMContentLoaded", () => {
    removeTechnicalWidgets();
    initMobileHamburgerMenu();
    updateNavigationAndAccess();
    initLoginPage();
    initRegisterPage();
    initPaymentPage();
    initProfilePage();
    initDriverPage();
    initMechanicPage();
  });
})();