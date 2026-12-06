const API_BASE_URL = "https://mecaconnect.vercel.app/api";

const MecaSession = {
  saveUser(user) {
    localStorage.setItem("mecaconnect_user", JSON.stringify(user));
  },
  getUser() {
    try {
      return JSON.parse(localStorage.getItem("mecaconnect_user"));
    } catch {
      return null;
    }
  },
  clear() {
    localStorage.removeItem("mecaconnect_user");
  },
  redirectByRole(role) {
    if (role === "mechanic") {
      window.location.href = "mecanicien.html";
    } else if (role === "admin") {
      window.location.href = "admin.html";
    } else {
      window.location.href = "chauffeur.html";
    }
  },
};

function showFeedback(el, type, message) {
  if (!el) return;
  el.className = `feedback ${type}`;
  el.textContent = message;
}

function formatGnf(val) {
  const num = Number(val || 0);
  return `${num.toLocaleString("fr-FR")} GNF`;
}

function formatComplaintStatus(status) {
  const labels = {
    open: "Ouverte",
    in_review: "En cours d'examen",
    resolved: "Résolue",
  };
  return labels[status] || status;
}

function formatRequestStatusLabel(status) {
  const labels = {
    pending: "En attente",
    searching: "Recherche d'un mécanicien...",
    assigned: "Mécanicien assigné / En route",
    accepted: "Intervention acceptée",
    in_progress: "Intervention en cours",
    completed: "Terminée",
  };
  return labels[status] || status;
}

document.addEventListener("DOMContentLoaded", () => {
  const user = MecaSession.getUser();

  // Menu mobile & effet de défilement de la barre de navigation
  const menuToggle = document.getElementById("menuToggle");
  const navbar = document.getElementById("navbar") || document.querySelector(".navbar");
  if (menuToggle && navbar) {
    menuToggle.addEventListener("click", () => {
      navbar.classList.toggle("open");
    });
  }

  if (navbar) {
    const syncNavbarScroll = () => {
      navbar.classList.toggle("scrolled", window.scrollY > 12);
    };
    syncNavbarScroll();
    window.addEventListener("scroll", syncNavbarScroll, { passive: true });
  }

  // Mise à jour des actions de navigation selon l'état de session
  const authNavActions = document.getElementById("authNavActions");
  if (authNavActions && user) {
    const dashboardHref =
      user.role === "mechanic"
        ? "mecanicien.html"
        : user.role === "admin"
        ? "admin.html"
        : "chauffeur.html";
    authNavActions.innerHTML = `
      <a href="${dashboardHref}" class="btn btn-outline">Mon espace</a>
      <button type="button" id="btnLogout" class="btn btn-primary">Déconnexion</button>
    `;
  }

  // Déconnexion
  document.querySelectorAll("#btnLogout").forEach((btn) => {
    btn.addEventListener("click", () => {
      MecaSession.clear();
      window.location.href = "connexion.html";
    });
  });

  // Bannière utilisateur si présente
  const userBanner = document.getElementById("userBanner");
  if (userBanner && user) {
    userBanner.textContent = `Connecté en tant que ${user.full_name} (${user.role}) — ${user.phone}`;
  }

  // Inscription
  const registerForm = document.getElementById("registerForm");
  if (registerForm) {
    const roleSelect = document.getElementById("roleSelect");
    const roleInput = document.getElementById("roleInput");
    const btnDriver = document.getElementById("btnRoleDriver");
    const btnMechanic = document.getElementById("btnRoleMechanic");
    const driverExtra =
      document.getElementById("driverExtra") || document.getElementById("driverFields");
    const mechanicExtra =
      document.getElementById("mechanicExtra") || document.getElementById("mechanicFields");
    const feedback = document.getElementById("registerFeedback");

    let mechanicCoords = { latitude: null, longitude: null };

    function captureMechanicLocation() {
      if (!navigator.geolocation) return;
      navigator.geolocation.getCurrentPosition(
        (pos) => {
          mechanicCoords.latitude = Number(pos.coords.latitude.toFixed(6));
          mechanicCoords.longitude = Number(pos.coords.longitude.toFixed(6));
        },
        () => {},
        { enableHighAccuracy: true, timeout: 10000 }
      );
    }

    function applyRoleState(role) {
      if (roleSelect) roleSelect.value = role;
      if (roleInput) roleInput.value = role;
      const isMech = role === "mechanic";

      if (btnDriver) btnDriver.classList.toggle("active", !isMech);
      if (btnMechanic) btnMechanic.classList.toggle("active", isMech);

      if (driverExtra) {
        driverExtra.style.display = isMech ? "none" : "block";
        driverExtra.classList.toggle("hidden", isMech);
      }
      if (mechanicExtra) {
        mechanicExtra.style.display = isMech ? "block" : "none";
        mechanicExtra.classList.toggle("hidden", !isMech);
      }
      if (isMech) {
        captureMechanicLocation();
      }
    }

    const params = new URLSearchParams(window.location.search);
    const initialRole =
      params.get("role") === "mecanicien" || params.get("role") === "mechanic"
        ? "mechanic"
        : roleSelect?.value || roleInput?.value || "driver";
    applyRoleState(initialRole);

    roleSelect?.addEventListener("change", () => applyRoleState(roleSelect.value));
    btnDriver?.addEventListener("click", () => applyRoleState("driver"));
    btnMechanic?.addEventListener("click", () => applyRoleState("mechanic"));

    registerForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const specialtyIds = Array.from(
        document.querySelectorAll(
          '#specialtiesList input[type="checkbox"]:checked, #specialtiesContainer input[type="checkbox"]:checked'
        )
      ).map((cb) => Number(cb.value));

      const selectedRole = roleInput ? roleInput.value : roleSelect ? roleSelect.value : "driver";

      const payload = {
        role: selectedRole,
        full_name: document.getElementById("fullName").value.trim(),
        phone: document.getElementById("phone").value.trim(),
        email: document.getElementById("email").value.trim() || null,
        password: document.getElementById("password").value,
        address: document.getElementById("address")?.value.trim() || null,
        business_name: document.getElementById("businessName")?.value.trim() || null,
        license_number: document.getElementById("licenseNumber")?.value.trim() || null,
        specialty_ids: specialtyIds,
        latitude: selectedRole === "mechanic" ? mechanicCoords.latitude : null,
        longitude: selectedRole === "mechanic" ? mechanicCoords.longitude : null,
      };

      try {
        const res = await fetch(`${API_BASE_URL}/auth/register`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        const data = await res.json();
        if (!res.ok) {
          showFeedback(feedback, "error", data.error || "Erreur inscription.");
          return;
        }
        MecaSession.saveUser(data.user);
        showFeedback(feedback, "success", "Compte créé ! Redirection...");
        setTimeout(() => MecaSession.redirectByRole(data.user.role), 800);
      } catch {
        showFeedback(feedback, "error", "Backend inaccessible.");
      }
    });
  }

  // Connexion
  const loginForm = document.getElementById("loginForm");
  if (loginForm) {
    const feedback = document.getElementById("loginFeedback");
    loginForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const payload = {
        identifier: document.getElementById("identifier").value.trim(),
        password: document.getElementById("loginPassword").value,
      };

      try {
        const res = await fetch(`${API_BASE_URL}/auth/login`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        const data = await res.json();
        if (!res.ok) {
          showFeedback(feedback, "error", data.error || "Identifiants invalides.");
          return;
        }
        MecaSession.saveUser(data.user);
        showFeedback(feedback, "success", "Connexion réussie ! Redirection...");
        setTimeout(() => MecaSession.redirectByRole(data.user.role), 700);
      } catch {
        showFeedback(feedback, "error", "Backend inaccessible.");
      }
    });
  }

  // Géolocalisation & demande de dépannage
  const btnLocate = document.getElementById("btnLocate");
  const latInput = document.getElementById("latitude");
  const lngInput = document.getElementById("longitude");
  const gpsStatus = document.getElementById("gpsStatus");

  if (btnLocate && latInput && lngInput) {
    btnLocate.addEventListener("click", () => {
      if (!navigator.geolocation) {
        if (gpsStatus) gpsStatus.textContent = "Géolocalisation non supportée.";
        return;
      }
      if (gpsStatus) gpsStatus.textContent = "Recherche de la position...";
      navigator.geolocation.getCurrentPosition(
        (pos) => {
          latInput.value = pos.coords.latitude.toFixed(6);
          lngInput.value = pos.coords.longitude.toFixed(6);
          if (gpsStatus) {
            gpsStatus.textContent = `Position détectée (±${Math.round(pos.coords.accuracy)} m)`;
          }
        },
        () => {
          if (gpsStatus) {
            gpsStatus.textContent = "Position refusée ou indisponible, saisissez manuellement.";
          }
        },
        { enableHighAccuracy: true, timeout: 10000 }
      );
    });
  }

  const breakdownForm = document.getElementById("breakdownForm");
  if (breakdownForm) {
    const feedback = document.getElementById("breakdownFeedback");
    breakdownForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!user || user.role !== "driver") {
        showFeedback(feedback, "error", "Connectez-vous d'abord avec un compte chauffeur.");
        return;
      }

      const formData = new FormData();
      formData.append("driver_id", user.id);
      formData.append("vehicle_type", document.getElementById("vehicleType").value);
      formData.append("brand", document.getElementById("brand").value.trim());
      formData.append("model", document.getElementById("model").value.trim());
      formData.append("license_plate", document.getElementById("licensePlate").value.trim());
      formData.append("breakdown_type", document.getElementById("breakdownType").value);
      formData.append("urgency_level", document.getElementById("urgencyLevel").value);
      formData.append("description", document.getElementById("description").value.trim());
      formData.append("latitude", latInput.value);
      formData.append("longitude", lngInput.value);
      formData.append("phone", document.getElementById("phone").value.trim());

      const photoFile = document.getElementById("photo")?.files?.[0];
      if (photoFile) {
        formData.append("photo", photoFile);
      }

      try {
        const res = await fetch(`${API_BASE_URL}/breakdowns`, {
          method: "POST",
          body: formData,
        });
        const data = await res.json();
        if (!res.ok) {
          showFeedback(feedback, "error", data.error || "Erreur lors de l'envoi.");
          return;
        }
        const propId = data.proposed_intervention?.id;
        showFeedback(
          feedback,
          "success",
          `Demande #${data.request.id} envoyée ! Mécaniciens trouvés : ${data.candidates.length}${propId ? ` — Proposition #${propId} envoyée.` : "."}`
        );
      } catch {
        showFeedback(feedback, "error", "Impossible de joindre le backend.");
      }
    });
  }

  // Réponse mécanicien (par ID manuel)
  const btnAccept = document.getElementById("btnAcceptIntervention");
  const btnRefuse = document.getElementById("btnRefuseIntervention");
  const mechFeedback = document.getElementById("mechanicFeedback");

  async function sendInterventionResponse(action) {
    const interId = document.getElementById("interventionIdInput")?.value;
    if (!interId) {
      showFeedback(mechFeedback, "error", "Saisissez l'ID de l'intervention.");
      return;
    }
    try {
      const res = await fetch(`${API_BASE_URL}/interventions/${interId}/respond`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action }),
      });
      const data = await res.json();
      if (!res.ok) {
        showFeedback(mechFeedback, "error", data.error || "Erreur.");
        return;
      }
      showFeedback(
        mechFeedback,
        "success",
        action === "accept"
          ? `Intervention #${interId} acceptée.`
          : `Intervention #${interId} refusée. ${data.next_intervention ? `Nouvelle proposition #${data.next_intervention.id} envoyée.` : "Aucun autre mécanicien disponible."}`
      );
      if (user && user.role === "mechanic") {
        loadMechanicDashboard();
      }
    } catch {
      showFeedback(mechFeedback, "error", "Backend inaccessible.");
    }
  }

  btnAccept?.addEventListener("click", () => sendInterventionResponse("accept"));
  btnRefuse?.addEventListener("click", () => sendInterventionResponse("refuse"));

  // Liste automatique des demandes, clôture & gestion disponibilité/GPS côté mécanicien
  const mechInterList = document.getElementById("mechanicInterventionsList");
  const btnGoAvailable = document.getElementById("btnGoAvailable");
  const btnGoUnavailable = document.getElementById("btnGoUnavailable");
  const btnRefreshMechanic = document.getElementById("btnRefreshMechanic");
  const mechStatusText = document.getElementById("mechStatusText");

  async function loadMechanicDashboard() {
    if (!user || user.role !== "mechanic" || !mechInterList) return;
    try {
      const res = await fetch(`${API_BASE_URL}/mechanics/${user.id}/interventions`);
      const data = await res.json();
      if (!res.ok) {
        mechInterList.innerHTML = `<p class="feedback error">${data.error || "Erreur chargement."}</p>`;
        return;
      }

      const stats = data.stats || {};
      const kpiRec = document.getElementById("mechKpiReceived");
      const kpiProp = document.getElementById("mechKpiProposed");
      const kpiAcc = document.getElementById("mechKpiAccepted");
      const kpiBal = document.getElementById("mechKpiBalance");
      if (kpiRec) kpiRec.textContent = stats.received ?? 0;
      if (kpiProp) kpiProp.textContent = stats.proposed ?? 0;
      if (kpiAcc) kpiAcc.textContent = stats.accepted ?? 0;
      if (kpiBal) kpiBal.textContent = formatGnf(stats.balance_gnf ?? 0);

      if (mechStatusText && data.mechanic) {
        const m = data.mechanic;
        const posLabel =
          m.latitude != null && m.longitude != null
            ? `${Number(m.latitude).toFixed(5)}, ${Number(m.longitude).toFixed(5)}`
            : "Non renseignée";
        mechStatusText.textContent = `Statut : ${m.is_available ? "Disponible" : "Indisponible"} | Vérifié : ${m.is_verified ? "Oui" : "Non"} | Note : ${Number(m.rating_avg || 0).toFixed(2)}/5 (${m.rating_count || 0}) | Position : ${posLabel}`;
      }

      const items = data.interventions || [];
      if (!items.length) {
        mechInterList.innerHTML = "<p>Aucune proposition ou intervention pour le moment.</p>";
        return;
      }

      mechInterList.innerHTML = items
        .map(
          (item) => `
          <div style="border: 1px solid var(--gris-bordure); border-radius: 8px; padding: 0.9rem; margin-bottom: 0.75rem; background: var(--blanc);">
            <p><strong>Intervention #${item.id}</strong> (Demande #${item.request_id}) — <strong>Statut :</strong> ${item.status}</p>
            <p><strong>Panne :</strong> ${item.breakdown_type} (${item.urgency_level}) — <strong>Véhicule :</strong> ${item.brand} ${item.model} (${item.license_plate})</p>
            <p><strong>Chauffeur :</strong> ${item.driver_name} (${item.driver_phone}) — <strong>Description :</strong> ${item.description}</p>
            ${
              item.status === "proposed"
                ? `<div style="display:flex; gap:0.6rem; flex-wrap:wrap; margin-top:0.6rem;">
                    <button type="button" class="btn btn-primary" onclick="respondMechanicItem(${item.id}, 'accept')">Accepter #${item.id}</button>
                    <button type="button" class="btn btn-outline" onclick="respondMechanicItem(${item.id}, 'refuse')">Refuser #${item.id}</button>
                   </div>`
                : ""
            }
            ${
              item.status === "accepted" || item.status === "in_progress"
                ? `<div style="display:flex; gap:0.6rem; flex-wrap:wrap; margin-top:0.6rem;">
                    <button type="button" class="btn btn-primary" onclick="completeIntervention(${item.id})">Marquer comme terminée #${item.id}</button>
                   </div>`
                : ""
            }
          </div>`
        )
        .join("");
    } catch {
      mechInterList.innerHTML = "<p>Impossible de charger les demandes.</p>";
    }
  }

  window.respondMechanicItem = async function (interId, action) {
    try {
      const res = await fetch(`${API_BASE_URL}/interventions/${interId}/respond`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action }),
      });
      const data = await res.json();
      if (!res.ok) {
        showFeedback(mechFeedback, "error", data.error || "Erreur.");
        return;
      }
      showFeedback(
        mechFeedback,
        "success",
        action === "accept"
          ? `Intervention #${interId} acceptée.`
          : `Intervention #${interId} refusée.`
      );
      loadMechanicDashboard();
    } catch {
      showFeedback(mechFeedback, "error", "Backend inaccessible.");
    }
  };

  window.completeIntervention = async function (interId) {
    try {
      const res = await fetch(`${API_BASE_URL}/interventions/${interId}/complete`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
      });
      const data = await res.json();
      if (!res.ok) {
        showFeedback(mechFeedback, "error", data.error || "Erreur lors de la clôture.");
        return;
      }
      showFeedback(
        mechFeedback,
        "success",
        `Intervention #${interId} marquée comme terminée.`
      );
      loadMechanicDashboard();
    } catch {
      showFeedback(mechFeedback, "error", "Backend inaccessible.");
    }
  };

  async function updateMechanicStatus(isAvailable) {
    if (!user || user.role !== "mechanic") return;
    if (!navigator.geolocation) {
      showFeedback(mechFeedback, "error", "Géolocalisation non prise en charge.");
      return;
    }
    showFeedback(mechFeedback, "success", "Récupération de la position GPS en cours...");
    navigator.geolocation.getCurrentPosition(
      async (pos) => {
        try {
          const res = await fetch(`${API_BASE_URL}/mechanics/${user.id}/location`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              latitude: Number(pos.coords.latitude.toFixed(6)),
              longitude: Number(pos.coords.longitude.toFixed(6)),
              is_available: isAvailable,
            }),
          });
          const data = await res.json();
          if (!res.ok) {
            showFeedback(mechFeedback, "error", data.error || "Erreur mise à jour.");
            return;
          }
          showFeedback(
            mechFeedback,
            "success",
            `Position GPS mise à jour (${isAvailable ? "Disponible" : "Indisponible"}).`
          );
          loadMechanicDashboard();
        } catch {
          showFeedback(mechFeedback, "error", "Backend inaccessible.");
        }
      },
      () => {
        showFeedback(mechFeedback, "error", "Autorisez la géolocalisation dans le navigateur du téléphone.");
      },
      { enableHighAccuracy: true, timeout: 10000 }
    );
  }

  btnGoAvailable?.addEventListener("click", () => updateMechanicStatus(true));
  btnGoUnavailable?.addEventListener("click", () => updateMechanicStatus(false));
  btnRefreshMechanic?.addEventListener("click", loadMechanicDashboard);

  if (user && user.role === "mechanic") {
    loadMechanicDashboard();
  }

  // Paiement & calcul commission
  const paymentForm = document.getElementById("paymentForm");
  if (paymentForm) {
    const payFeedback = document.getElementById("paymentFeedback");
    paymentForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const payload = {
        intervention_id: Number(document.getElementById("payInterventionId").value),
        amount_gnf: Number(document.getElementById("payAmountGnf").value),
        payment_method: document.getElementById("payMethod").value,
      };

      try {
        const res = await fetch(`${API_BASE_URL}/payments`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        const data = await res.json();
        if (!res.ok) {
          showFeedback(payFeedback, "error", data.error || "Erreur paiement.");
          return;
        }
        const p = data.payment;
        showFeedback(
          payFeedback,
          "success",
          `Payé : ${formatGnf(p.amount_gnf)} | Commission (${p.commission_rate}%) : ${formatGnf(p.commission_gnf)} | Revenu mécanicien : ${formatGnf(p.mechanic_earning_gnf)}`
        );
      } catch {
        showFeedback(payFeedback, "error", "Backend inaccessible.");
      }
    });
  }

  // Configuration commission admin
  const commissionForm = document.getElementById("commissionForm");
  if (commissionForm) {
    const rateInput = document.getElementById("commissionRate");
    const adminFeedback = document.getElementById("adminFeedback");

    fetch(`${API_BASE_URL}/admin/commission`)
      .then((r) => r.json())
      .then((d) => {
        if (d.commission_rate_percent !== undefined && rateInput) {
          rateInput.value = d.commission_rate_percent;
        }
      })
      .catch(() => {});

    commissionForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const res = await fetch(`${API_BASE_URL}/admin/commission`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ commission_rate_percent: Number(rateInput.value) }),
        });
        const data = await res.json();
        if (!res.ok) {
          showFeedback(adminFeedback, "error", data.error || "Erreur.");
          return;
        }
        showFeedback(adminFeedback, "success", `Taux enregistré : ${data.commission_rate_percent} %.`);
        if (document.getElementById("adminAccountsList")) {
          loadAdminOverview();
        }
      } catch {
        showFeedback(adminFeedback, "error", "Backend inaccessible.");
      }
    });
  }

  // Tableau de bord administrateur (KPI, validation mécanicien, réclamations & commission)
  const adminAccountsList = document.getElementById("adminAccountsList");
  const adminComplaintsList = document.getElementById("adminComplaintsList");
  const verifyMechanicForm = document.getElementById("verifyMechanicForm");
  const btnRefreshAdmin = document.getElementById("btnRefreshAdmin");
  const mechVerifyFeedback = document.getElementById("mechanicVerifyFeedback");

  async function loadAdminComplaints() {
    if (!adminComplaintsList) return;
    try {
      const res = await fetch(`${API_BASE_URL}/admin/complaints`);
      const data = await res.json();
      if (!res.ok) {
        adminComplaintsList.innerHTML = `<p class="feedback error">${data.error || "Erreur chargement réclamations."}</p>`;
        return;
      }

      const items = data.complaints || [];
      if (!items.length) {
        adminComplaintsList.innerHTML = "<p>Aucune réclamation pour le moment.</p>";
        return;
      }

      adminComplaintsList.innerHTML = items
        .map(
          (c) => `
          <div style="border: 1px solid var(--gris-bordure); border-radius: 8px; padding: 0.9rem; margin-bottom: 0.75rem; background: var(--blanc);">
            <p><strong>Réclamation #${c.id}</strong> — <strong>Statut :</strong> ${formatComplaintStatus(c.status)}${c.intervention_id ? ` — <strong>Intervention #${c.intervention_id}</strong>` : ""}</p>
            <p><strong>Auteur :</strong> ${c.author_name} (${c.author_role}, ${c.author_phone})</p>
            <p><strong>Objet :</strong> ${c.subject}</p>
            <p>${c.message}</p>
            <div style="display:flex; gap:0.6rem; flex-wrap:wrap; margin-top:0.6rem;">
              <button type="button" class="btn btn-outline" onclick="adminSetComplaintStatus(${c.id}, 'in_review')">Passer en examen</button>
              <button type="button" class="btn btn-primary" onclick="adminSetComplaintStatus(${c.id}, 'resolved')">Marquer résolue</button>
            </div>
          </div>`
        )
        .join("");
    } catch {
      adminComplaintsList.innerHTML = "<p>Impossible de charger les réclamations.</p>";
    }
  }

  window.adminSetComplaintStatus = async function (complaintId, status) {
    try {
      const res = await fetch(`${API_BASE_URL}/admin/complaints/${complaintId}/status`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status }),
      });
      const data = await res.json();
      if (!res.ok) {
        showFeedback(mechVerifyFeedback, "error", data.error || "Erreur mise à jour réclamation.");
        return;
      }
      showFeedback(
        mechVerifyFeedback,
        "success",
        `Réclamation #${complaintId} mise à jour (${formatComplaintStatus(status)}).`
      );
      loadAdminComplaints();
    } catch {
      showFeedback(mechVerifyFeedback, "error", "Backend inaccessible.");
    }
  };

  async function loadAdminOverview() {
    if (!adminAccountsList) return;
    try {
      const res = await fetch(`${API_BASE_URL}/admin/overview`);
      const data = await res.json();
      if (!res.ok) {
        adminAccountsList.innerHTML = `<p class="feedback error">${data.error || "Erreur chargement admin."}</p>`;
        return;
      }

      const stats = data.stats || {};
      const kpiUsers = document.getElementById("kpiAdminUsers");
      const kpiPending = document.getElementById("kpiPendingMechanics");
      const kpiBreakdowns = document.getElementById("kpiAdminBreakdowns");
      const kpiComm = document.getElementById("kpiCurrentCommission");
      const rateInput = document.getElementById("commissionRate");

      if (kpiUsers) kpiUsers.textContent = stats.active_users ?? 0;
      if (kpiPending) kpiPending.textContent = stats.pending_mechanics ?? 0;
      if (kpiBreakdowns) kpiBreakdowns.textContent = stats.total_breakdowns ?? 0;
      if (kpiComm && stats.commission_rate_percent !== undefined) {
        kpiComm.textContent = `${stats.commission_rate_percent}%`;
      }
      if (rateInput && stats.commission_rate_percent !== undefined) {
        rateInput.value = stats.commission_rate_percent;
      }

      const accounts = data.accounts || [];
      if (!accounts.length) {
        adminAccountsList.innerHTML = "<p>Aucun compte chauffeur ou mécanicien enregistré.</p>";
        return;
      }

      adminAccountsList.innerHTML = accounts
        .map((acc) => {
          const isMech = acc.role === "mechanic";
          return `
            <div style="border: 1px solid var(--gris-bordure); border-radius: 8px; padding: 0.9rem; margin-bottom: 0.75rem; background: var(--blanc);">
              <p><strong>#${acc.user_id} — ${acc.full_name}</strong> (${acc.role}) — <strong>Tél :</strong> ${acc.phone} — <strong>Actif :</strong> ${acc.is_active ? "Oui" : "Suspendu"}</p>
              ${
                isMech
                  ? `<p><strong>Atelier :</strong> ${acc.business_name || "Non renseigné"} | <strong>Vérifié :</strong> ${acc.is_verified ? "Oui" : "Non"} | <strong>Disponible :</strong> ${acc.is_available ? "Oui" : "Non"} | <strong>Note :</strong> ${Number(acc.rating_avg || 0).toFixed(2)}/5 (${acc.rating_count || 0}) | <strong>Solde :</strong> ${formatGnf(acc.balance_gnf)}</p>`
                  : ""
              }
              <div style="display:flex; gap:0.6rem; flex-wrap:wrap; margin-top:0.6rem;">
                ${
                  isMech
                    ? `<button type="button" class="btn btn-primary" onclick="adminSetMechanicVerified(${acc.user_id}, ${!acc.is_verified})">${acc.is_verified ? "Retirer vérification" : "Valider mécanicien"}</button>`
                    : ""
                }
                <button type="button" class="btn btn-outline" onclick="adminSetUserActive(${acc.user_id}, ${!acc.is_active})">${acc.is_active ? "Suspendre compte" : "Réactiver compte"}</button>
              </div>
            </div>
          `;
        })
        .join("");
    } catch {
      adminAccountsList.innerHTML = "<p>Impossible de charger les données administrateur.</p>";
    }
  }

  window.adminSetMechanicVerified = async function (mechanicUserId, isVerified) {
    try {
      const res = await fetch(`${API_BASE_URL}/admin/mechanics/${mechanicUserId}/verify`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ is_verified: isVerified }),
      });
      const data = await res.json();
      if (!res.ok) {
        showFeedback(mechVerifyFeedback, "error", data.error || "Erreur vérification.");
        return;
      }
      showFeedback(
        mechVerifyFeedback,
        "success",
        `Mécanicien #${mechanicUserId} ${isVerified ? "vérifié" : "mis en attente"}.`
      );
      loadAdminOverview();
    } catch {
      showFeedback(mechVerifyFeedback, "error", "Backend inaccessible.");
    }
  };

  window.adminSetUserActive = async function (targetUserId, isActive) {
    try {
      const res = await fetch(`${API_BASE_URL}/admin/users/${targetUserId}/status`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ is_active: isActive }),
      });
      const data = await res.json();
      if (!res.ok) {
        showFeedback(mechVerifyFeedback, "error", data.error || "Erreur statut.");
        return;
      }
      showFeedback(
        mechVerifyFeedback,
        "success",
        `Compte #${targetUserId} ${isActive ? "réactivé" : "suspendu"}.`
      );
      loadAdminOverview();
    } catch {
      showFeedback(mechVerifyFeedback, "error", "Backend inaccessible.");
    }
  };

  verifyMechanicForm?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const mechId = Number(document.getElementById("mechanicIdInput")?.value);
    const isVerified = document.getElementById("mechanicVerifyStatus")?.value === "true";
    await window.adminSetMechanicVerified(mechId, isVerified);
  });

  btnRefreshAdmin?.addEventListener("click", () => {
    loadAdminOverview();
    loadAdminComplaints();
  });

  if (adminAccountsList) {
    loadAdminOverview();
  }
  if (adminComplaintsList) {
    loadAdminComplaints();
  }

  // Espace chauffeur : véhicules, KPI, suivi, évaluations & réclamations
  const vehicleForm = document.getElementById("vehicleForm");
  const driverVehiclesList = document.getElementById("driverVehiclesList");
  const driverRequestsList = document.getElementById("driverRequestsList");
  const complaintForm = document.getElementById("complaintForm");
  const driverComplaintsList = document.getElementById("driverComplaintsList");
  const btnRefreshDriver = document.getElementById("btnRefreshDriver");

  async function loadDriverVehicles() {
    if (!user || user.role !== "driver" || !driverVehiclesList) return;
    try {
      const res = await fetch(`${API_BASE_URL}/drivers/${user.id}/vehicles`);
      const data = await res.json();
      if (!res.ok) return;

      const items = data.vehicles || [];
      driverVehiclesList.innerHTML = items.length
        ? items
            .map(
              (v) => `
              <div style="border: 1px solid var(--gris-bordure); border-radius: 8px; padding: 0.75rem; margin-bottom: 0.6rem; background: var(--blanc); display:flex; justify-content:space-between; align-items:center; gap:0.75rem; flex-wrap:wrap;">
                <div>
                  <strong>${v.brand} ${v.model}</strong> (${v.vehicle_type}) — <strong>Plaque :</strong> ${v.license_plate}${v.year ? ` (${v.year})` : ""}
                </div>
                <button type="button" class="btn btn-secondary" onclick="deleteDriverVehicle(${v.id})">Supprimer</button>
              </div>`
            )
            .join("")
        : '<p style="color: var(--texte-secondaire);">Aucun véhicule enregistré pour le moment.</p>';
    } catch {
      // silencieux
    }
  }

  window.deleteDriverVehicle = async function (vehicleId) {
    const currentUser = MecaSession.getUser();
    const feedbackEl = document.getElementById("vehicleFeedback");
    if (!currentUser) return;

    try {
      const res = await fetch(`${API_BASE_URL}/drivers/${currentUser.id}/vehicles/${vehicleId}`, {
        method: "DELETE",
      });
      const data = await res.json();
      if (!res.ok) {
        showFeedback(feedbackEl, "error", data.error || "Erreur suppression véhicule.");
        return;
      }
      showFeedback(feedbackEl, "success", "Véhicule supprimé.");
      loadDriverVehicles();
    } catch {
      showFeedback(feedbackEl, "error", "Backend inaccessible.");
    }
  };

  if (vehicleForm) {
    const vehFeedback = document.getElementById("vehicleFeedback");
    vehicleForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!user || user.role !== "driver") {
        showFeedback(vehFeedback, "error", "Connectez-vous avec un compte chauffeur.");
        return;
      }

      const yearRaw = document.getElementById("vehYear")?.value;
      const payload = {
        vehicle_type: document.getElementById("vehType").value,
        brand: document.getElementById("vehBrand").value.trim(),
        model: document.getElementById("vehModel").value.trim(),
        license_plate: document.getElementById("vehPlate").value.trim(),
        year: yearRaw ? Number(yearRaw) : null,
      };

      try {
        const res = await fetch(`${API_BASE_URL}/drivers/${user.id}/vehicles`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        const data = await res.json();
        if (!res.ok) {
          showFeedback(vehFeedback, "error", data.error || "Erreur ajout véhicule.");
          return;
        }
        showFeedback(vehFeedback, "success", "Véhicule enregistré.");
        vehicleForm.reset();
        loadDriverVehicles();
      } catch {
        showFeedback(vehFeedback, "error", "Backend inaccessible.");
      }
    });
  }

  async function loadDriverDashboard() {
    if (!user || user.role !== "driver" || !driverRequestsList) return;
    try {
      const res = await fetch(`${API_BASE_URL}/drivers/${user.id}/dashboard`);
      const data = await res.json();
      if (!res.ok) {
        driverRequestsList.innerHTML = `<p class="feedback error">${data.error || "Erreur chargement suivi."}</p>`;
        return;
      }

      const stats = data.stats || {};
      const kpiTotal = document.getElementById("kpiTotalReq");
      const kpiPending = document.getElementById("kpiPendingReq");
      const kpiActive = document.getElementById("kpiActiveReq");
      const kpiDone = document.getElementById("kpiDoneReq");
      const kpiSpent = document.getElementById("kpiSpentGnf");

      if (kpiTotal) kpiTotal.textContent = stats.total_requests ?? 0;
      if (kpiPending) kpiPending.textContent = stats.pending ?? 0;
      if (kpiActive) kpiActive.textContent = stats.active ?? 0;
      if (kpiDone) kpiDone.textContent = stats.completed ?? 0;
      if (kpiSpent) kpiSpent.textContent = formatGnf(stats.total_spent_gnf ?? 0);

      const items = data.requests || [];
      if (!items.length) {
        driverRequestsList.innerHTML = "<p>Aucune demande de dépannage enregistrée pour le moment.</p>";
        return;
      }

      driverRequestsList.innerHTML = items
        .map((req) => {
          const isCompleted = req.status === "completed" || req.intervention_status === "completed";
          const canReview = isCompleted && req.intervention_id;
          const existingRating = req.review_rating ? Number(req.review_rating) : 5;
          const existingComment = req.review_comment || "";

          return `
          <div style="border: 1px solid var(--gris-bordure); border-radius: 8px; padding: 0.9rem; margin-bottom: 0.75rem; background: var(--blanc);">
            <p><strong>Demande #${req.id}</strong> — <strong>État :</strong> ${formatRequestStatusLabel(req.status)}</p>
            <p><strong>Panne :</strong> ${req.breakdown_type} (${req.urgency_level}) — <strong>Véhicule :</strong> ${req.brand} ${req.model} (${req.license_plate})</p>
            <p><strong>Description :</strong> ${req.description}</p>
            ${
              req.intervention_id
                ? `<p><strong>Intervention #${req.intervention_id}</strong> (${req.intervention_status}) — <strong>Mécanicien :</strong> ${req.mechanic_name || "En attente"}${req.mechanic_business ? ` (${req.mechanic_business})` : ""}${req.mechanic_phone ? ` — Tél : ${req.mechanic_phone}` : ""}</p>`
                : "<p><em>En attente d'une proposition mécanicien...</em></p>"
            }
            ${
              canReview
                ? `
                <div style="margin-top:0.65rem; padding-top:0.65rem; border-top:1px solid var(--gris-bordure);">
                  ${
                    req.review_rating
                      ? `<p style="margin-bottom:0.4rem;"><strong>Votre note actuelle :</strong> ${req.review_rating}/5${req.review_comment ? ` — « ${req.review_comment} »` : ""}</p>`
                      : ""
                  }
                  <div style="display:flex; gap:0.5rem; flex-wrap:wrap; align-items:center;">
                    <select id="reviewRating-${req.intervention_id}">
                      <option value="5" ${existingRating === 5 ? "selected" : ""}>5 ★ — Excellent</option>
                      <option value="4" ${existingRating === 4 ? "selected" : ""}>4 ★ — Très bien</option>
                      <option value="3" ${existingRating === 3 ? "selected" : ""}>3 ★ — Correct</option>
                      <option value="2" ${existingRating === 2 ? "selected" : ""}>2 ★ — Insuffisant</option>
                      <option value="1" ${existingRating === 1 ? "selected" : ""}>1 ★ — Mauvais</option>
                    </select>
                    <input type="text" id="reviewComment-${req.intervention_id}" value="${existingComment.replace(/"/g, "&quot;")}" placeholder="Commentaire (optionnel)" />
                    <button type="button" class="btn btn-primary" onclick="submitDriverReview(${req.intervention_id})">${req.review_rating ? "Modifier l'avis" : "Noter le mécanicien"}</button>
                  </div>
                </div>`
                : ""
            }
          </div>`;
        })
        .join("");
    } catch {
      driverRequestsList.innerHTML = "<p>Impossible de charger le suivi des demandes.</p>";
    }
  }

  window.submitDriverReview = async function (interventionId) {
    const currentUser = MecaSession.getUser();
    const feedbackEl = document.getElementById("driverReviewFeedback");
    if (!currentUser || currentUser.role !== "driver") {
      showFeedback(feedbackEl, "error", "Connectez-vous avec un compte chauffeur.");
      return;
    }

    const rating = Number(document.getElementById(`reviewRating-${interventionId}`)?.value);
    const comment = document.getElementById(`reviewComment-${interventionId}`)?.value?.trim() || null;

    try {
      const res = await fetch(`${API_BASE_URL}/reviews`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          intervention_id: Number(interventionId),
          driver_id: Number(currentUser.id),
          rating,
          comment,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        showFeedback(feedbackEl, "error", data.error || "Erreur lors de l'envoi de l'évaluation.");
        return;
      }
      showFeedback(
        feedbackEl,
        "success",
        `Évaluation enregistrée (${rating}/5). Nouvelle moyenne du mécanicien : ${data.rating_avg}/5.`
      );
      loadDriverDashboard();
    } catch {
      showFeedback(feedbackEl, "error", "Backend inaccessible.");
    }
  };

  async function loadUserComplaints() {
    if (!user || !driverComplaintsList) return;
    try {
      const res = await fetch(`${API_BASE_URL}/complaints/user/${user.id}`);
      const data = await res.json();
      if (!res.ok) return;

      const items = data.complaints || [];
      driverComplaintsList.innerHTML = items.length
        ? items
            .map(
              (c) => `
              <div style="border: 1px solid var(--gris-bordure); border-radius: 8px; padding: 0.8rem; margin-bottom: 0.6rem; background: var(--blanc);">
                <p><strong>Réclamation #${c.id}</strong> — <strong>Statut :</strong> ${formatComplaintStatus(c.status)}${c.intervention_id ? ` — <strong>Intervention #${c.intervention_id}</strong>` : ""}</p>
                <p><strong>Objet :</strong> ${c.subject}</p>
                <p>${c.message}</p>
              </div>`
            )
            .join("")
        : '<p style="color: var(--texte-secondaire);">Aucune réclamation enregistrée.</p>';
    } catch {
      // silencieux
    }
  }

  if (complaintForm) {
    const compFeedback = document.getElementById("complaintFeedback");
    complaintForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!user) {
        showFeedback(compFeedback, "error", "Connectez-vous d'abord.");
        return;
      }
      const interVal = document.getElementById("complaintInterventionId")?.value;
      const payload = {
        user_id: Number(user.id),
        intervention_id: interVal ? Number(interVal) : null,
        subject: document.getElementById("complaintSubject").value.trim(),
        message: document.getElementById("complaintMessage").value.trim(),
      };

      try {
        const res = await fetch(`${API_BASE_URL}/complaints`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        const data = await res.json();
        if (!res.ok) {
          showFeedback(compFeedback, "error", data.error || "Erreur lors de l'envoi.");
          return;
        }
        showFeedback(compFeedback, "success", `Réclamation #${data.complaint.id} enregistrée.`);
        complaintForm.reset();
        loadUserComplaints();
      } catch {
        showFeedback(compFeedback, "error", "Backend inaccessible.");
      }
    });
  }

  btnRefreshDriver?.addEventListener("click", () => {
    loadDriverDashboard();
    loadDriverVehicles();
    loadUserComplaints();
  });

  if (user && user.role === "driver") {
    loadDriverVehicles();
    if (driverRequestsList) {
      loadDriverDashboard();
      setInterval(loadDriverDashboard, 8000);
    }
  }
  if (user && driverComplaintsList) {
    loadUserComplaints();
  }

  // Notifications
  const notifTargets = [
    document.getElementById("notificationsList"),
    document.getElementById("notificationsPageList"),
  ].filter(Boolean);

  if (notifTargets.length && user) {
    fetch(`${API_BASE_URL}/notifications/${user.id}`)
      .then((r) => r.json())
      .then((data) => {
        const items = data.notifications || [];
        notifTargets.forEach((ul) => {
          ul.innerHTML = items.length
            ? items
                .map(
                  (n) =>
                    `<li style="padding: 0.7rem 0; border-bottom: 1px solid var(--gris-bordure);"><strong>${n.title}</strong> — ${n.message}</li>`
                )
                .join("")
            : "<li>Aucune notification pour le moment.</li>";
        });
      })
      .catch(() => {});
  }

  // Profil
  const profileDetails = document.getElementById("profileDetails");
  if (profileDetails) {
    profileDetails.innerHTML = user
      ? `<p><strong>Nom :</strong> ${user.full_name}</p><p><strong>Téléphone :</strong> ${user.phone}</p><p><strong>Email :</strong> ${user.email || "Non renseigné"}</p><p><strong>Rôle :</strong> ${user.role}</p>`
      : "<p>Aucun utilisateur connecté.</p>";
  }

  // Formulaire contact
  const contactForm = document.getElementById("contactForm");
  if (contactForm) {
    const contactFeedback = document.getElementById("contactFeedback");
    contactForm.addEventListener("submit", (e) => {
      e.preventDefault();
      showFeedback(contactFeedback, "success", "Message enregistré. L'équipe MECACONNECT vous répondra rapidement.");
      contactForm.reset();
    });
  }
});