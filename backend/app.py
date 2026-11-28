import json
import os
import secrets
import smtplib
import uuid
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from functools import wraps
from urllib.request import Request, urlopen

from flask import Flask, jsonify, request
from flask_cors import CORS
from werkzeug.security import check_password_hash, generate_password_hash

try:
    import psycopg
    from psycopg.rows import dict_row
except ImportError:
    psycopg = None
    dict_row = None

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "mecaconnect-guinee-secret-key-2026")
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()

CORS(
    app,
    resources={
        r"/api/*": {
            "origins": [
                "https://mecaconnect-3m4w.onrender.com",
                "http://localhost:3000",
                "http://localhost:5173",
                "http://localhost:5500",
                "http://127.0.0.1:5500",
                "http://127.0.0.1:5000",
                "*",
            ]
        }
    },
    allow_headers=["Content-Type", "Authorization"],
    methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
)

OTP_STORE = {}
TOKENS_STORE = {}
USERS_BY_ID = {}
INTERVENTIONS_STORE = []
PAYMENTS_STORE = []


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def use_postgres() -> bool:
    return bool(DATABASE_URL and psycopg is not None)


def get_pg_conn():
    return psycopg.connect(DATABASE_URL, row_factory=dict_row)


def init_db():
    if not use_postgres():
        return
    with get_pg_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    nom TEXT NOT NULL,
                    telephone TEXT DEFAULT '',
                    email TEXT DEFAULT '',
                    role TEXT NOT NULL DEFAULT 'chauffeur',
                    ville TEXT NOT NULL DEFAULT 'Conakry',
                    password_hash TEXT NOT NULL,
                    verified BOOLEAN NOT NULL DEFAULT TRUE,
                    created_at TIMESTAMPTZ NOT NULL
                );
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS auth_tokens (
                    token TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE
                );
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS otp_codes (
                    target TEXT PRIMARY KEY,
                    channel TEXT NOT NULL,
                    code TEXT NOT NULL,
                    expires_at TIMESTAMPTZ NOT NULL,
                    verified BOOLEAN NOT NULL DEFAULT FALSE
                );
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS interventions (
                    id TEXT PRIMARY KEY,
                    chauffeur_id TEXT NOT NULL,
                    chauffeur_nom TEXT NOT NULL,
                    type_panne TEXT NOT NULL,
                    localisation TEXT NOT NULL,
                    description TEXT DEFAULT '',
                    montant_gnf BIGINT NOT NULL DEFAULT 150000,
                    statut TEXT NOT NULL DEFAULT 'en_attente',
                    mecanicien_id TEXT,
                    mecanicien_nom TEXT,
                    created_at TIMESTAMPTZ NOT NULL,
                    updated_at TIMESTAMPTZ
                );
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS payments (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    montant_gnf BIGINT NOT NULL,
                    currency TEXT NOT NULL DEFAULT 'GNF',
                    mode_paiement TEXT NOT NULL,
                    operateur TEXT NOT NULL,
                    om_validation_mode TEXT,
                    om_promo_code TEXT,
                    telephone TEXT DEFAULT '',
                    statut TEXT NOT NULL,
                    payment_url TEXT,
                    created_at TIMESTAMPTZ NOT NULL
                );
                """
            )
        conn.commit()


def normalize_guinea_phone(phone: str) -> str:
    digits = "".join(ch for ch in str(phone or "") if ch.isdigit())
    if not digits:
        return ""
    if digits.startswith("224") and len(digits) == 12:
        return f"+{digits}"
    if len(digits) == 9 and digits.startswith("6"):
        return f"+224{digits}"
    return str(phone or "").strip()


def is_valid_guinea_phone(phone: str) -> bool:
    norm = normalize_guinea_phone(phone)
    return len(norm) == 13 and norm.startswith("+2246") and norm[1:].isdigit()


def is_valid_email(email: str) -> bool:
    val = (email or "").strip().lower()
    if "@" not in val or val.startswith("@") or val.endswith("@"):
        return False
    domain = val.split("@", 1)[1]
    return "." in domain and not domain.startswith(".") and not domain.endswith(".")


def send_email_otp(to_email: str, code: str) -> tuple[bool, str]:
    """
    Envoie le code OTP à 6 chiffres par e-mail via :
      1) Resend API : RESEND_API_KEY + MAIL_FROM (ex: onboarding@resend.dev ou noreply@votredomaine.com)
      2) SMTP : SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, MAIL_FROM
    """
    subject = "Code de vérification MécaConnect Guinée"
    text_body = (
        f"Bonjour,\n\n"
        f"Votre code de vérification MécaConnect Guinée est : {code}\n"
        f"Ce code expire dans 15 minutes. Ne partagez ce code à personne.\n\n"
        f"— L'équipe MécaConnect Guinée"
    )
    html_body = (
        f"<p>Bonjour,</p>"
        f"<p>Votre code de vérification <strong>MécaConnect Guinée</strong> est :</p>"
        f"<p style='font-size:24px;font-weight:bold;letter-spacing:4px;'>{code}</p>"
        f"<p>Ce code expire dans <strong>15 minutes</strong>. Ne partagez ce code à personne.</p>"
    )

    resend_api_key = os.environ.get("RESEND_API_KEY", "").strip()
    mail_from = os.environ.get("MAIL_FROM", "").strip()

    if resend_api_key and mail_from:
        payload = json.dumps(
            {
                "from": mail_from,
                "to": [to_email],
                "subject": subject,
                "text": text_body,
                "html": html_body,
            }
        ).encode("utf-8")
        req = Request(
            "https://api.resend.com/emails",
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {resend_api_key}",
            },
            method="POST",
        )
        try:
            with urlopen(req, timeout=15) as resp:
                if 200 <= resp.status < 300:
                    return True, "E-mail envoyé via Resend."
                return False, f"Échec Resend (code {resp.status})."
        except Exception as exc:
            return False, f"Erreur envoi e-mail Resend : {exc}"

    smtp_host = os.environ.get("SMTP_HOST", "").strip()
    smtp_port = int(os.environ.get("SMTP_PORT", "587").strip() or "587")
    smtp_user = os.environ.get("SMTP_USER", "").strip()
    smtp_password = os.environ.get("SMTP_PASSWORD", "").strip()
    sender_addr = mail_from or smtp_user

    if smtp_host and sender_addr:
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = sender_addr
        msg["To"] = to_email
        msg.set_content(text_body)
        msg.add_alternative(html_body, subtype="html")
        try:
            with smtplib.SMTP(smtp_host, smtp_port, timeout=15) as server:
                server.starttls()
                if smtp_user and smtp_password:
                    server.login(smtp_user, smtp_password)
                server.send_message(msg)
            return True, "E-mail envoyé via SMTP."
        except Exception as exc:
            return False, f"Erreur envoi e-mail SMTP : {exc}"

    if os.environ.get("EXPOSE_DEV_OTP", "false").lower() == "true":
        return True, "Mode dev : code généré sans serveur e-mail externe."

    return False, (
        "Aucun service d'envoi d'e-mail n'est configuré sur le serveur "
        "(définissez RESEND_API_KEY + MAIL_FROM ou SMTP_HOST + SMTP_USER + SMTP_PASSWORD)."
    )


def serialize_user(user: dict, include_token: str | None = None) -> dict:
    created = user.get("created_at")
    created_str = created.isoformat() if hasattr(created, "isoformat") else str(created or "")
    payload = {
        "id": user["id"],
        "nom": user["nom"],
        "telephone": user.get("telephone") or "",
        "email": user.get("email") or "",
        "role": user.get("role") or "chauffeur",
        "ville": user.get("ville") or "Conakry",
        "verified": bool(user.get("verified", True)),
        "created_at": created_str,
    }
    if include_token:
        payload["token"] = include_token
    return payload


def save_otp_record(target: str, channel: str, code: str, expires_at: datetime):
    if use_postgres():
        with get_pg_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO otp_codes (target, channel, code, expires_at, verified)
                    VALUES (%s, %s, %s, %s, FALSE)
                    ON CONFLICT (target) DO UPDATE
                    SET channel = EXCLUDED.channel,
                        code = EXCLUDED.code,
                        expires_at = EXCLUDED.expires_at,
                        verified = FALSE;
                    """,
                    (target, channel, code, expires_at),
                )
            conn.commit()
    else:
        OTP_STORE[target] = {
            "channel": channel,
            "code": code,
            "expires_at": expires_at,
            "verified": False,
        }


def get_otp_record(target: str) -> dict | None:
    if use_postgres():
        with get_pg_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT * FROM otp_codes WHERE target = %s;", (target,))
                return cur.fetchone()
    return OTP_STORE.get(target)


def mark_otp_verified(target: str):
    if use_postgres():
        with get_pg_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("UPDATE otp_codes SET verified = TRUE WHERE target = %s;", (target,))
            conn.commit()
    elif target in OTP_STORE:
        OTP_STORE[target]["verified"] = True


def delete_otp_record(target: str):
    if use_postgres():
        with get_pg_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM otp_codes WHERE target = %s;", (target,))
            conn.commit()
    else:
        OTP_STORE.pop(target, None)


def find_user_by_identifier(identifier: str) -> dict | None:
    raw = (identifier or "").strip()
    if not raw:
        return None

    if use_postgres():
        with get_pg_conn() as conn:
            with conn.cursor() as cur:
                if "@" in raw:
                    cur.execute("SELECT * FROM users WHERE LOWER(email) = LOWER(%s);", (raw,))
                else:
                    norm = normalize_guinea_phone(raw)
                    cur.execute(
                        "SELECT * FROM users WHERE telephone = %s OR telephone = %s;",
                        (norm, raw),
                    )
                return cur.fetchone()

    if "@" in raw:
        email_low = raw.lower()
        for u in USERS_BY_ID.values():
            if (u.get("email") or "").lower() == email_low:
                return u
        return None

    phone_norm = normalize_guinea_phone(raw)
    for u in USERS_BY_ID.values():
        if u.get("telephone") == phone_norm or u.get("telephone") == raw:
            return u
    return None


def create_user_record(user: dict, token: str):
    if use_postgres():
        with get_pg_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO users (id, nom, telephone, email, role, ville, password_hash, verified, created_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s);
                    """,
                    (
                        user["id"],
                        user["nom"],
                        user["telephone"],
                        user["email"],
                        user["role"],
                        user["ville"],
                        user["password_hash"],
                        user["verified"],
                        user["created_at"],
                    ),
                )
                cur.execute(
                    "INSERT INTO auth_tokens (token, user_id) VALUES (%s, %s);",
                    (token, user["id"]),
                )
            conn.commit()
    else:
        USERS_BY_ID[user["id"]] = user
        TOKENS_STORE[token] = user["id"]


def store_token_for_user(token: str, user_id: str):
    if use_postgres():
        with get_pg_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO auth_tokens (token, user_id) VALUES (%s, %s) ON CONFLICT (token) DO UPDATE SET user_id = EXCLUDED.user_id;",
                    (token, user_id),
                )
            conn.commit()
    else:
        TOKENS_STORE[token] = user_id


def get_current_user() -> dict | None:
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        return None
    token = auth_header.split(" ", 1)[1].strip()
    if not token:
        return None

    if use_postgres():
        with get_pg_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT u.* FROM users u
                    INNER JOIN auth_tokens t ON t.user_id = u.id
                    WHERE t.token = %s;
                    """,
                    (token,),
                )
                return cur.fetchone()

    user_id = TOKENS_STORE.get(token)
    return USERS_BY_ID.get(user_id) if user_id else None


def require_auth(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        user = get_current_user()
        if not user:
            return jsonify({"error": "Authentification requise. Veuillez vous connecter."}), 401
        request.current_user = user
        return fn(*args, **kwargs)

    return wrapper


try:
    init_db()
except Exception as exc:
    print(f"[DB INIT WARNING] {exc}")


@app.route("/api/health", methods=["GET"])
def health_check():
    return jsonify(
        {
            "status": "ok",
            "service": "MécaConnect Guinée API",
            "storage": "postgres" if use_postgres() else "memory",
            "otp_channel": "email",
            "currency": "GNF",
            "country_code": "+224",
            "timestamp": utc_now().isoformat(),
        }
    ), 200


@app.route("/api/auth/send-otp", methods=["POST"])
def send_otp():
    data = request.get_json(silent=True) or {}
    raw_target = (data.get("target") or data.get("email") or "").strip().lower()

    if not is_valid_email(raw_target):
        return jsonify({"error": "Veuillez saisir une adresse e-mail valide."}), 400

    code = f"{secrets.randbelow(900000) + 100000:06d}"
    expires_at = utc_now() + timedelta(minutes=15)

    sent_ok, provider_info = send_email_otp(raw_target, code)
    if not sent_ok:
        return jsonify({"error": provider_info}), 502

    save_otp_record(raw_target, "email", code, expires_at)

    response_body = {
        "message": (
            f"Code à 6 chiffres envoyé par e-mail à {raw_target}. "
            f"Ce code expire dans 15 minutes. Ne partagez ce code à personne."
        ),
        "channel": "email",
        "target": raw_target,
        "expires_at": expires_at.isoformat(),
        "expires_in_minutes": 15,
    }
    if os.environ.get("EXPOSE_DEV_OTP", "false").lower() == "true":
        response_body["dev_code"] = code

    return jsonify(response_body), 200


@app.route("/api/auth/verify-otp", methods=["POST"])
def verify_otp():
    data = request.get_json(silent=True) or {}
    raw_target = (data.get("target") or data.get("email") or "").strip().lower()
    code = "".join(ch for ch in str(data.get("code") or "") if ch.isdigit())

    record = get_otp_record(raw_target)
    if not record:
        return jsonify({"error": "Aucun code actif trouvé pour cette adresse e-mail."}), 400

    if utc_now() > record["expires_at"]:
        delete_otp_record(raw_target)
        return jsonify(
            {
                "error": "Ce code à 6 chiffres a expiré après 15 minutes. Demandez un nouveau code."
            }
        ), 400

    if len(code) != 6 or code != record["code"]:
        return jsonify({"error": "Code à 6 chiffres incorrect."}), 400

    mark_otp_verified(raw_target)
    return jsonify(
        {
            "message": "Adresse e-mail vérifiée avec succès. Ne partagez ce code à personne.",
            "verified": True,
            "target": raw_target,
        }
    ), 200


@app.route("/api/auth/register", methods=["POST"])
def register():
    data = request.get_json(silent=True) or {}
    nom = (data.get("nom") or "").strip()
    password = data.get("password") or ""
    role = (data.get("role") or "chauffeur").strip().lower()
    ville = (data.get("ville") or "Conakry").strip()

    telephone = normalize_guinea_phone(data.get("telephone") or "")
    email = (data.get("email") or "").strip().lower()

    if role not in ("chauffeur", "mecanicien", "admin"):
        role = "chauffeur"

    if not nom or not password:
        return jsonify({"error": "Le nom complet et le mot de passe sont obligatoires."}), 400

    if len(password) < 4:
        return jsonify({"error": "Le mot de passe doit contenir au moins 4 caractères."}), 400

    if not is_valid_email(email):
        return jsonify(
            {"error": "Une adresse e-mail valide est requise pour la vérification du compte."}
        ), 400

    if telephone and not is_valid_guinea_phone(telephone):
        return jsonify(
            {"error": "Numéro guinéen invalide. Format attendu : +2246XXXXXXXX."}
        ), 400

    if find_user_by_identifier(email):
        return jsonify({"error": "Cette adresse e-mail est déjà associée à un compte."}), 409

    if telephone and find_user_by_identifier(telephone):
        return jsonify({"error": "Ce numéro de téléphone est déjà associé à un compte."}), 409

    otp_record = get_otp_record(email)
    if not otp_record:
        return jsonify(
            {"error": "Veuillez d'abord demander et vérifier le code à 6 chiffres envoyé par e-mail."}
        ), 400

    if utc_now() > otp_record["expires_at"]:
        delete_otp_record(email)
        return jsonify({"error": "Le code de vérification a expiré après 15 minutes."}), 400

    if not otp_record.get("verified"):
        return jsonify(
            {"error": "Veuillez valider le code à 6 chiffres avant de créer le compte."}
        ), 400

    user_id = str(uuid.uuid4())
    user = {
        "id": user_id,
        "nom": nom,
        "telephone": telephone,
        "email": email,
        "role": role,
        "ville": ville,
        "password_hash": generate_password_hash(password),
        "verified": True,
        "created_at": utc_now(),
    }

    token = secrets.token_urlsafe(32)
    create_user_record(user, token)
    delete_otp_record(email)

    return jsonify(
        {
            "message": "Compte créé avec succès.",
            "token": token,
            "user": serialize_user(user, include_token=token),
        }
    ), 201


@app.route("/api/auth/login", methods=["POST"])
def login():
    data = request.get_json(silent=True) or {}
    identifier = (
        data.get("identifier")
        or data.get("email")
        or data.get("telephone")
        or ""
    ).strip()
    password = data.get("password") or ""

    if not identifier or not password:
        return jsonify(
            {"error": "Veuillez fournir votre e-mail ou téléphone (+224) et votre mot de passe."}
        ), 400

    user = find_user_by_identifier(identifier)
    if not user or not check_password_hash(user["password_hash"], password):
        return jsonify({"error": "Identifiants ou mot de passe incorrects."}), 401

    token = secrets.token_urlsafe(32)
    store_token_for_user(token, user["id"])

    return jsonify(
        {
            "message": "Connexion réussie.",
            "token": token,
            "user": serialize_user(user, include_token=token),
        }
    ), 200


@app.route("/api/auth/me", methods=["GET"])
@require_auth
def get_me():
    return jsonify({"user": serialize_user(request.current_user)}), 200


@app.route("/api/interventions", methods=["GET"])
def list_interventions():
    if use_postgres():
        with get_pg_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT * FROM interventions ORDER BY created_at DESC;")
                rows = cur.fetchall()
        for r in rows:
            if hasattr(r.get("created_at"), "isoformat"):
                r["created_at"] = r["created_at"].isoformat()
            if hasattr(r.get("updated_at"), "isoformat"):
                r["updated_at"] = r["updated_at"].isoformat()
        return jsonify({"interventions": rows}), 200
    return jsonify({"interventions": INTERVENTIONS_STORE}), 200


@app.route("/api/interventions", methods=["POST"])
@require_auth
def create_intervention():
    data = request.get_json(silent=True) or {}
    user = request.current_user

    intervention = {
        "id": str(uuid.uuid4()),
        "chauffeur_id": user["id"],
        "chauffeur_nom": user["nom"],
        "type_panne": (data.get("type_panne") or "Panne mécanique").strip(),
        "localisation": (data.get("localisation") or user.get("ville") or "Conakry").strip(),
        "description": (data.get("description") or "").strip(),
        "montant_gnf": int(data.get("montant_gnf") or 150000),
        "statut": "en_attente",
        "mecanicien_id": None,
        "mecanicien_nom": None,
        "created_at": utc_now(),
        "updated_at": None,
    }

    if use_postgres():
        with get_pg_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO interventions (
                        id, chauffeur_id, chauffeur_nom, type_panne, localisation,
                        description, montant_gnf, statut, mecanicien_id, mecanicien_nom, created_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s);
                    """,
                    (
                        intervention["id"],
                        intervention["chauffeur_id"],
                        intervention["chauffeur_nom"],
                        intervention["type_panne"],
                        intervention["localisation"],
                        intervention["description"],
                        intervention["montant_gnf"],
                        intervention["statut"],
                        None,
                        None,
                        intervention["created_at"],
                    ),
                )
            conn.commit()
    else:
        INTERVENTIONS_STORE.insert(0, intervention)

    serialized = {**intervention, "created_at": intervention["created_at"].isoformat()}
    return jsonify({"message": "Demande d'intervention créée avec succès.", "intervention": serialized}), 201


@app.route("/api/interventions/<intervention_id>/status", methods=["PATCH"])
@require_auth
def update_intervention_status(intervention_id: str):
    data = request.get_json(silent=True) or {}
    new_status = (data.get("statut") or "").strip().lower()
    user = request.current_user

    if new_status not in ("en_attente", "acceptee", "en_route", "terminee", "annulee"):
        return jsonify({"error": "Statut d'intervention invalide."}), 400

    updated_at = utc_now()
    mech_id = user["id"] if new_status in ("acceptee", "en_route", "terminee") else None
    mech_nom = user["nom"] if new_status in ("acceptee", "en_route", "terminee") else None

    if use_postgres():
        with get_pg_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE interventions
                    SET statut = %s, mecanicien_id = %s, mecanicien_nom = %s, updated_at = %s
                    WHERE id = %s
                    RETURNING *;
                    """,
                    (new_status, mech_id, mech_nom, updated_at, intervention_id),
                )
                row = cur.fetchone()
            conn.commit()
        if not row:
            return jsonify({"error": "Intervention introuvable."}), 404
        if hasattr(row.get("created_at"), "isoformat"):
            row["created_at"] = row["created_at"].isoformat()
        if hasattr(row.get("updated_at"), "isoformat"):
            row["updated_at"] = row["updated_at"].isoformat()
        return jsonify({"message": "Statut mis à jour.", "intervention": row}), 200

    for item in INTERVENTIONS_STORE:
        if item["id"] == intervention_id:
            item["statut"] = new_status
            item["mecanicien_id"] = mech_id
            item["mecanicien_nom"] = mech_nom
            item["updated_at"] = updated_at.isoformat()
            return jsonify({"message": "Statut mis à jour.", "intervention": item}), 200

    return jsonify({"error": "Intervention introuvable."}), 404


@app.route("/api/payments", methods=["GET"])
def list_payments():
    if use_postgres():
        with get_pg_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT * FROM payments ORDER BY created_at DESC;")
                rows = cur.fetchall()
        for r in rows:
            if hasattr(r.get("created_at"), "isoformat"):
                r["created_at"] = r["created_at"].isoformat()
        return jsonify({"payments": rows}), 200
    return jsonify({"payments": PAYMENTS_STORE}), 200


@app.route("/api/payments", methods=["POST"])
@require_auth
def create_payment():
    data = request.get_json(silent=True) or {}
    user = request.current_user

    montant_gnf = int(data.get("montant_gnf") or 0)
    mode_paiement = (
        data.get("mode_paiement") or data.get("operateur") or "orange_money"
    ).strip().lower()
    telephone = normalize_guinea_phone(data.get("telephone") or user.get("telephone") or "")
    om_validation_mode = (data.get("om_validation_mode") or "direct").strip().lower()
    om_promo_code = (data.get("om_promo_code") or "").strip()

    if montant_gnf <= 0:
        return jsonify({"error": "Le montant en GNF doit être supérieur à 0."}), 400

    if mode_paiement not in {"orange_money", "mtn_momo", "carte_bancaire", "especes"}:
        return jsonify({"error": "Mode de paiement non pris en charge."}), 400

    payment_url = None
    statut = "confirme"
    confirmation_message = f"Paiement de {montant_gnf:,} GNF confirmé avec succès.".replace(",", " ")

    if mode_paiement == "orange_money":
        if om_validation_mode == "promo_code":
            if not om_promo_code:
                return jsonify(
                    {"error": "Veuillez saisir le code promo / code de confirmation Orange Money."}
                ), 400
            statut = "confirme_par_code_orange_money"
            confirmation_message = (
                f"Paiement Orange Money de {montant_gnf:,} GNF confirmé via le code "
                f"« {om_promo_code} »."
            ).replace(",", " ")
        else:
            statut = "confirme_orange_money"
            confirmation_message = (
                f"Paiement Orange Money de {montant_gnf:,} GNF enregistré et confirmé "
                f"pour le numéro {telephone or 'Guinée'}."
            ).replace(",", " ")

    receipt_number = f"MC-GN-{uuid.uuid4().hex[:8].upper()}"

    payment = {
        "id": str(uuid.uuid4()),
        "receipt_number": receipt_number,
        "user_id": user["id"],
        "montant_gnf": montant_gnf,
        "currency": "GNF",
        "mode_paiement": mode_paiement,
        "operateur": mode_paiement,
        "om_validation_mode": om_validation_mode if mode_paiement == "orange_money" else None,
        "om_promo_code": (
            om_promo_code
            if mode_paiement == "orange_money" and om_validation_mode == "promo_code"
            else None
        ),
        "telephone": telephone,
        "statut": statut,
        "payment_url": payment_url,
        "created_at": utc_now(),
    }

    if use_postgres():
        with get_pg_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO payments (
                        id, user_id, montant_gnf, currency, mode_paiement, operateur,
                        om_validation_mode, om_promo_code, telephone, statut, payment_url, created_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s);
                    """,
                    (
                        payment["id"],
                        payment["user_id"],
                        payment["montant_gnf"],
                        payment["currency"],
                        payment["mode_paiement"],
                        payment["operateur"],
                        payment["om_validation_mode"],
                        payment["om_promo_code"],
                        payment["telephone"],
                        payment["statut"],
                        payment["payment_url"],
                        payment["created_at"],
                    ),
                )
            conn.commit()
    else:
        PAYMENTS_STORE.insert(0, payment)

    serialized = {
        **payment,
        "created_at": payment["created_at"].isoformat(),
    }
    return jsonify(
        {
            "message": confirmation_message,
            "receipt_number": receipt_number,
            "payment": serialized,
        }
    ), 201


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(
        host="0.0.0.0",
        port=port,
        debug=os.environ.get("FLASK_DEBUG", "false").lower() == "true",
    )