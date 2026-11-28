(function () {
  const DEFAULT_API_BASE = "https://mecaconnect-api.onrender.com/api";

  function getApiBase() {
    if (window.MECACONNECT_API_BASE) {
      return String(window.MECACONNECT_API_BASE).replace(/\/+$/, "");
    }
    const host = window.location.hostname;
    if (host === "localhost" || host === "127.0.0.1") {
      return "http://127.0.0.1:5000/api";
    }
    return DEFAULT_API_BASE;
  }

  function normalizeGuineaPhone(raw) {
    const digits = String(raw || "").replace(/\D+/g, "");
    if (!digits) return "";
    if (digits.startsWith("224") && digits.length === 12) {
      return `+${digits}`;
    }
    if (digits.length === 9 && digits.startsWith("6")) {
      return `+224${digits}`;
    }
    return String(raw || "").trim();
  }

  function isValidGuineaPhone(raw) {
    const norm = normalizeGuineaPhone(raw);
    return /^\+2246\d{8}$/.test(norm);
  }

  function isValidEmailAddress(val) {
    return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(String(val || "").trim());
  }

  function saveAuthSession(token, user) {
    if (token) {
      localStorage.setItem("mecaconnect_token", token);
      localStorage.setItem("token", token);
    }
    if (user) {
      localStorage.setItem("mecaconnect_user", JSON.stringify(user));
      localStorage.setItem("user", JSON.stringify(user));
    }
  }

  function clearAuthSession() {
    localStorage.removeItem("mecaconnect_token");
    localStorage.removeItem("token");
    localStorage.removeItem("mecaconnect_user");
    localStorage.removeItem("user");
    sessionStorage.removeItem("mecaconnect_token");
  }

  function getAuthToken() {
    return (
      localStorage.getItem("mecaconnect_token") ||
      localStorage.getItem("token") ||
      sessionStorage.getItem("mecaconnect_token") ||
      ""
    ).trim();
  }

  function getSavedUser() {
    const raw =
      localStorage.getItem("mecaconnect_user") ||
      localStorage.getItem("user") ||
      "";
    if (!raw) return null;
    try {
      return JSON.parse(raw);
    } catch (_) {
      return null;
    }
  }

  function formatGnf(amount) {
    const num = Number(amount || 0);
    return `${num.toLocaleString("fr-FR")} GNF`;
  }

  function escapeHtml(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  async function apiRequest(path, options = {}) {
    const token = getAuthToken();
    const headers = {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    };
    if (token && !headers.Authorization) {
      headers.Authorization = `Bearer ${token}`;
    }

    const res = await fetch(`${getApiBase()}${path}`, {
      ...options,
      headers,
    });
    const data = await res.json().catch(() => ({}));
    return { ok: res.ok, status: res.status, data };
  }

  /* =========================================================================
     1. INSCRIPTION + OTP PAR E-MAIL
     ========================================================================= */
  function initRegisterPage() {
    const form =
      document.getElementById("register-form") ||
      document.getElementById("inscription-form");
    if (!form) return;

    const nomInput =
      document.getElementById("nom") ||
      document.getElementById("register-nom") ||
      document.getElementById("full-name");
    const phoneInput =
      document.getElementById("telephone") ||
      document.getElementById("register-telephone") ||
      document.getElementById("phone");
    const emailInput =
      document.getElementById("email") ||
      document.getElementById("register-email");
    const roleSelect =
      document.getElementById("role") ||
      document.getElementById("register-role");
    const villeInput =
      document.getElementById("ville") ||
      document.getElementById("register-ville");
    const passwordInput =
      document.getElementById("password") ||
      document.getElementById("register-password");
    const otpCodeInput =
      document.getElementById("otp-code") ||
      document.getElementById("code-otp") ||
      document.getElementById("verification-code");

    const sendOtpBtn =
      document.getElementById("send-otp-btn") ||
      document.getElementById("btn-send-otp");
    const verifyOtpBtn =
      document.getElementById("verify-otp-btn") ||
      document.getElementById("btn-verify-otp");
    const submitBtn =
      document.getElementById("register-submit-btn") ||
      form.querySelector('button[type="submit"]');

    const statusBox =
      document.getElementById("otp-status") ||
      document.getElementById("register-feedback") ||
      document.getElementById("auth-feedback");

    function setRegisterMessage(type, text) {
      if (statusBox) {
        statusBox.textContent = text;
        statusBox.className = `alert visible ${type}`;
        statusBox.style.display = "block";
      } else {
        alert(text);
      }
    }

    function getTargetEmail() {
      return emailInput ? emailInput.value.trim().toLowerCase() : "";
    }

    if (sendOtpBtn) {
      sendOtpBtn.addEventListener("click", async () => {
        const target = getTargetEmail();
        if (!isValidEmailAddress(target)) {
          setRegisterMessage("error", "Veuillez saisir une adresse e-mail valide.");
          return;
        }

        sendOtpBtn.disabled = true;
        const originalLabel = sendOtpBtn.textContent;
        sendOtpBtn.textContent = "Envoi par e-mail...";

        try {
          const { ok, data } = await apiRequest("/auth/send-otp", {
            method: "POST",
            body: JSON.stringify({ channel: "email", target }),
          });
          if (!ok) {
            setRegisterMessage(
              "error",
              data.error || "Impossible d'envoyer le code par e-mail."
            );
            return;
          }
          const extraDev = data.dev_code ? ` (Code dev : ${data.dev_code})` : "";
          setRegisterMessage(
            "success",
            `${data.message || `Code envoyé à ${target}.`}${extraDev}`
          );
        } catch (err) {
          setRegisterMessage(
            "error",
            `Erreur réseau lors de l'envoi par e-mail : ${err && err.message ? err.message : err}`
          );
        } finally {
          sendOtpBtn.disabled = false;
          sendOtpBtn.textContent = originalLabel;
        }
      });
    }

    if (verifyOtpBtn) {
      verifyOtpBtn.addEventListener("click", async () => {
        const target = getTargetEmail();
        const code = otpCodeInput ? otpCodeInput.value.trim() : "";
        if (!isValidEmailAddress(target)) {
          setRegisterMessage("error", "Veuillez saisir une adresse e-mail valide.");
          return;
        }
        if (!code || code.length !== 6) {
          setRegisterMessage(
            "error",
            "Saisissez le code de vérification à 6 chiffres."
          );
          return;
        }

        verifyOtpBtn.disabled = true;
        const originalLabel = verifyOtpBtn.textContent;
        verifyOtpBtn.textContent = "Vérification...";

        try {
          const { ok, data } = await apiRequest("/auth/verify-otp", {
            method: "POST",
            body: JSON.stringify({ channel: "email", target, code }),
          });
          if (!ok) {
            setRegisterMessage("error", data.error || "Code OTP invalide.");
            return;
          }
          setRegisterMessage(
            "success",
            data.message || "E-mail vérifié avec succès."
          );
        } catch (err) {
          setRegisterMessage(
            "error",
            `Erreur réseau lors de la vérification : ${err && err.message ? err.message : err}`
          );
        } finally {
          verifyOtpBtn.disabled = false;
          verifyOtpBtn.textContent = originalLabel;
        }
      });
    }

    form.addEventListener("submit", async (event) => {
      event.preventDefault();

      const nom = nomInput ? nomInput.value.trim() : "";
      const telephone = phoneInput ? normalizeGuineaPhone(phoneInput.value) : "";
      const email = getTargetEmail();
      const role = roleSelect ? roleSelect.value.trim().toLowerCase() : "chauffeur";
      const ville = villeInput ? villeInput.value.trim() : "Conakry";
      const password = passwordInput ? passwordInput.value : "";

      if (submitBtn) {
        submitBtn.disabled = true;
      }

      try {
        const { ok, data } = await apiRequest("/auth/register", {
          method: "POST",
          body: JSON.stringify({
            nom,
            telephone,
            email,
            role,
            ville,
            password,
            verification_channel: "email",
          }),
        });

        if (!ok) {
          setRegisterMessage(
            "error",
            data.error || "Erreur lors de la création du compte."
          );
          return;
        }

        saveAuthSession(data.token, data.user);
        setRegisterMessage("success", data.message || "Compte créé avec succès.");
      } catch (err) {
        setRegisterMessage(
          "error",
          `Erreur réseau lors de l'inscription : ${err && err.message ? err.message : err}`
        );
      } finally {
        if (submitBtn) {
          submitBtn.disabled = false;
        }
      }
    });
  }

  /* =========================================================================
     2. CONNEXION
     ========================================================================= */
  function initLoginPage() {
    const form =
      document.getElementById("login-form") ||
      document.getElementById("connexion-form");
    if (!form) return;

    const identifierInput =
      document.getElementById("login-identifier") ||
      document.getElementById("identifier") ||
      document.getElementById("login-email") ||
      document.getElementById("login-telephone");
    const passwordInput =
      document.getElementById("login-password") ||
      document.getElementById("password");
    const feedbackEl =
      document.getElementById("login-feedback") ||
      document.getElementById("auth-feedback");

    function showLoginMessage(type, text) {
      if (feedbackEl) {
        feedbackEl.textContent = text;
        feedbackEl.className = `alert visible ${type}`;
        feedbackEl.style.display = "block";
      } else {
        alert(text);
      }
    }

    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const identifier = identifierInput ? identifierInput.value.trim() : "";
      const password = passwordInput ? passwordInput.value : "";

      try {
        const { ok, data } = await apiRequest("/auth/login", {
          method: "POST",
          body: JSON.stringify({ identifier, password }),
        });
        if (!ok) {
          showLoginMessage("error", data.error || "Connexion impossible.");
          return;
        }
        saveAuthSession(data.token, data.user);
        showLoginMessage("success", data.message || "Connexion réussie.");
      } catch (err) {
        showLoginMessage(
          "error",
          `Erreur réseau lors de la connexion : ${err && err.message ? err.message : err}`
        );
      }
    });
  }

  /* =========================================================================
     3. PAIEMENT GNF (paiement.html) — CONFIRMATION DIRECTE SANS REDIRECTION
     ========================================================================= */
  function initPaymentPage() {
    const form = document.getElementById("payment-form");
    if (!form) return;

    const modeSelect = document.getElementById("mode-paiement");
    const omBox = document.getElementById("om-options");
    const omModeSelect = document.getElementById("om-validation-mode");
    const promoContainer = document.getElementById("om-promo-container");
    const promoInput = document.getElementById("om-promo-code");
    const phoneInput = document.getElementById("telephone-paiement");
    const amountInput = document.getElementById("montant-gnf");
    const submitBtn = document.getElementById("submit-payment-btn");
    const feedbackEl = document.getElementById("payment-feedback");

    const savedUser = getSavedUser();
    if (phoneInput && savedUser && savedUser.telephone && !phoneInput.value) {
      phoneInput.value = savedUser.telephone;
    }

    function syncPaymentUi() {
      const mode = modeSelect ? modeSelect.value : "orange_money";
      const isOm = mode === "orange_money";
      if (omBox) {
        omBox.classList.toggle("visible", isOm);
      }
      const omMode = omModeSelect ? omModeSelect.value : "direct";
      if (promoContainer) {
        promoContainer.classList.toggle("visible", isOm && omMode === "promo_code");
      }
    }

    if (modeSelect) {
      modeSelect.addEventListener("change", syncPaymentUi);
    }
    if (omModeSelect) {
      omModeSelect.addEventListener("change", syncPaymentUi);
    }
    syncPaymentUi();

    function showFeedback(type, message, paymentData, receiptNumber) {
      if (!feedbackEl) return;
      feedbackEl.className = `alert visible ${type}`;
      feedbackEl.style.display = "block";

      if (type === "error") {
        feedbackEl.textContent = message;
        return;
      }

      const p = paymentData || {};
      const ref = receiptNumber || p.receipt_number || p.id || "—";
      feedbackEl.innerHTML = `
        <div><strong>${escapeHtml(message || "Paiement confirmé.")}</strong></div>
        <div class="receipt">
          <div><strong>Référence :</strong> ${escapeHtml(ref)}</div>
          <div><strong>Montant :</strong> ${escapeHtml(formatGnf(p.montant_gnf))}</div>
          <div><strong>Mode :</strong> ${escapeHtml(p.mode_paiement || "orange_money")}</div>
          <div><strong>Téléphone :</strong> ${escapeHtml(p.telephone || "—")}</div>
          <div><strong>Statut :</strong> ${escapeHtml(p.statut || "confirme")}</div>
        </div>
      `;
    }

    form.addEventListener("submit", async (event) => {
      event.preventDefault();

      const token = getAuthToken();
      if (!token) {
        showFeedback(
          "error",
          "Vous devez être connecté pour effectuer un paiement. Ouvrez la page de connexion ou d'inscription."
        );
        return;
      }

      const montantGnf = Number(amountInput ? amountInput.value : 0);
      const modePaiement = modeSelect ? modeSelect.value : "orange_money";
      const telephone = phoneInput ? normalizeGuineaPhone(phoneInput.value) : "";
      const omValidationMode = omModeSelect ? omModeSelect.value : "direct";
      const omPromoCode = promoInput ? promoInput.value.trim() : "";

      const payload = {
        montant_gnf: montantGnf,
        mode_paiement: modePaiement,
        telephone,
        om_validation_mode: modePaiement === "orange_money" ? omValidationMode : null,
        om_promo_code:
          modePaiement === "orange_money" && omValidationMode === "promo_code"
            ? omPromoCode
            : null,
      };

      if (submitBtn) {
        submitBtn.disabled = true;
        submitBtn.textContent = "Validation en cours...";
      }

      try {
        const { ok, status, data } = await apiRequest("/payments", {
          method: "POST",
          body: JSON.stringify(payload),
        });

        if (!ok) {
          showFeedback(
            "error",
            data.error ||
              `Erreur lors de l'enregistrement du paiement (code ${status}).`
          );
          return;
        }

        showFeedback("success", data.message, data.payment, data.receipt_number);
      } catch (err) {
        showFeedback(
          "error",
          `Impossible de contacter l'API MécaConnect : ${err && err.message ? err.message : err}`
        );
      } finally {
        if (submitBtn) {
          submitBtn.disabled = false;
          submitBtn.textContent = "Confirmer le paiement";
        }
      }
    });
  }

  /* =========================================================================
     4. INTERVENTIONS (optionnel si présent sur la page)
     ========================================================================= */
  function initInterventionPage() {
    const form = document.getElementById("intervention-form");
    if (!form) return;

    const feedbackEl = document.getElementById("intervention-feedback");
    form.addEventListener("submit", async (event) => {
      event.preventDefault();

      const token = getAuthToken();
      if (!token) {
        if (feedbackEl) {
          feedbackEl.textContent =
            "Veuillez vous connecter avant de demander une intervention.";
          feedbackEl.className = "alert visible error";
        }
        return;
      }

      const typePanne = (
        document.getElementById("type-panne")?.value || "Panne mécanique"
      ).trim();
      const localisation = (
        document.getElementById("localisation")?.value || "Conakry"
      ).trim();
      const description = (
        document.getElementById("description")?.value || ""
      ).trim();
      const montantGnf = Number(
        document.getElementById("montant-intervention")?.value || 150000
      );

      try {
        const { ok, data } = await apiRequest("/interventions", {
          method: "POST",
          body: JSON.stringify({
            type_panne: typePanne,
            localisation,
            description,
            montant_gnf: montantGnf,
          }),
        });
        if (feedbackEl) {
          feedbackEl.textContent = ok
            ? data.message || "Demande d'intervention enregistrée."
            : data.error || "Erreur lors de la création de l'intervention.";
          feedbackEl.className = `alert visible ${ok ? "success" : "error"}`;
        }
      } catch (err) {
        if (feedbackEl) {
          feedbackEl.textContent = `Erreur réseau : ${err && err.message ? err.message : err}`;
          feedbackEl.className = "alert visible error";
        }
      }
    });
  }

  window.MecaConnectApp = {
    getApiBase,
    normalizeGuineaPhone,
    isValidGuineaPhone,
    isValidEmailAddress,
    saveAuthSession,
    clearAuthSession,
    getAuthToken,
    getSavedUser,
    formatGnf,
    apiRequest,
  };

  document.addEventListener("DOMContentLoaded", () => {
    initRegisterPage();
    initLoginPage();
    initPaymentPage();
    initInterventionPage();
  });
})();