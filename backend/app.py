import base64
import json
import os
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from functools import wraps
from urllib.parse import urlencode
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


def send_sms_via_gateway(phone_number: str, message_text: str) -> tuple[bool, str]:
    """
    Envoie un SMS réel vers un numéro de téléphone portable (+224...).
    Supporte :
      0) Africa's Talking (Sandbox & Production) : AT_USERNAME, AT_API_KEY (optionnel : AT_SENDER_ID)
      1) Twilio : TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_FROM_NUMBER (ou TWILIO_MESSAGING_SERVICE_SID)
      2) Passerelle HTTP générique : SMS_API_URL, SMS_API_KEY, SMS_SENDER
    """
    at_username = os.environ.get("AT_USERNAME", "").strip()
    at_api_key = os.environ.get("AT_API_KEY", "").strip()
    at_sender_id = os.environ.get("AT_SENDER_ID", "").strip()

    if at_username and at_api_key:
        url = (
            "https://api.sandbox.africastalking.com/version1/messaging"
            if at_username.lower() == "sandbox"
            else "https://api.africastalking.com/version1/messaging"
        )
        payload = {
            "username": at_username,
            "to": phone_number,
            "message": message_text,
        }
        if at_sender_id:
            payload["from"] = at_sender_id

        data_encoded = urlencode(payload).encode("utf-8")
        req = Request(
            url,
            data=data_encoded,
            headers={
                "Accept": "application/json",
                "Content-Type": "application/x-www-form-urlencoded",
                "apiKey": at_api_key,
            },
            method="POST",
        )
        try:
            with urlopen(req, timeout=15) as resp:
                raw_body = resp.read().decode("utf-8", errors="replace")
                if 200 <= resp.status < 300:
                    try:
                        parsed = json.loads(raw_body)
                        recipients = (
                            parsed.get("SMSMessageData", {})
                            .get("Recipients", [])
                        )
                        if recipients:
                            status_txt = str(recipients[0].get("status", ""))
                            if status_txt.lower() not in ("success", "sent", "queued", ""):
                                return False, f"Africa's Talking : {status_txt} ({raw_body})"
                    except Exception:
                        pass
                    return True, "SMS envoyé via Africa's Talking."
                return False, f"Échec Africa's Talking (code {resp.status}) : {raw_body}"
        except Exception as exc:
            return False, f"Erreur envoi SMS Africa's Talking : {exc}"

    twilio_sid = os.environ.get("TWILIO_ACCOUNT_SID", "").strip()
    twilio_token = os.environ.get("TWILIO_AUTH_TOKEN", "").strip()
    twilio_from = os.environ.get("TWILIO_FROM_NUMBER", "").strip()
    twilio_msg_sid = os.environ.get("TWILIO_MESSAGING_SERVICE_SID", "").strip()

    if twilio_sid and twilio_token and (twilio_from or twilio_msg_sid):
        url = f"https://api.twilio.com/2010-04-01/Accounts/{twilio_sid}/Messages.json"
        payload = {"To": phone_number, "Body": message_text}
        if twilio_msg_sid:
            payload["MessagingServiceSid"] = twilio_msg_sid
        else:
            payload["From"] = twilio_from

        data_encoded = urlencode(payload).encode("utf-8")
        basic_auth = base64.b64encode(f"{twilio_sid}:{twilio_token}".encode("utf-8")).decode("ascii")
        req = Request(
            url,
            data=data_encoded,
            headers={
                "Authorization": f"Basic {basic_auth}",
                "Content-Type": "application/x-www-form-urlencoded",
            },
            method="POST",
        )
        try:
            with urlopen(req, timeout=15) as resp:
                if 200 <= resp.status < 300:
                    return True, "SMS envoyé via Twilio."
                return False, f"Échec Twilio (code {resp.status})."
        except Exception as exc:
            return False, f"Erreur envoi SMS Twilio : {exc}"

    sms_api_url = os.environ.get("SMS_API_URL", "").strip()
    sms_api_key = os.environ.get("SMS_API_KEY", "").strip()
    sms_sender = os.environ.get("SMS_SENDER", "MecaConnect").strip()

    if sms_api_url and sms_api_key:
        body = json.dumps(
            {
                "to": phone_number,
                "sender": sms_sender,
                "message": message_text,
            }
        ).encode("utf-8")
        req = Request(
            sms_api_url,
            data=body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {sms_api_key}",
                "x-api-key": sms_api_key,
            },
            method="POST",
        )
        try:
            with urlopen(req, timeout=15) as resp:
                if 200 <= resp.status < 300:
                    return True, "SMS envoyé via passerelle SMS."
                return False, f"Échec passerelle SMS (code {resp.status})."
        except Exception as exc:
            return False, f"Erreur passerelle SMS : {exc}"

    return False, (
        "Aucune passerelle SMS n'est configurée sur le serveur "
        "(définissez AT_USERNAME/AT_API_KEY ou TWILIO_ACCOUNT_SID/TWILIO_AUTH_TOKEN/TWILIO_FROM_NUMBER)."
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
            "currency": "GNF",
            "country_code": "+224",
            "timestamp": utc_now().isoformat(),
        }
    ), 200


@app.route("/api/auth/send-otp", methods=["POST"])
def send_otp():
    data = request.get_json(silent=True) or {}
    channel = (data.get("channel") or "sms").strip().lower()
    raw_target = (data.get("target") or "").strip()

    if channel not in ("sms", "email"):
        return jsonify({"error": "Canal de vérification invalide (sms ou email)."}), 400

    if channel == "sms":
        target = normalize_guinea_phone(raw_target)
        if not is_valid_guinea_phone(target):
            return jsonify(
                {"error": "Numéro guinéen invalide. Utilisez le format +2246XXXXXXXX."}
            ), 400
    else:
        target = raw_target.lower()
        if "@" not in target or "." not in target.split("@")[-1]:
            return jsonify({"error": "Adresse e-mail invalide."}), 400

    code = f"{secrets.randbelow(900000) + 100000:06d}"
    expires_at = utc_now() + timedelta(minutes=15)
    message_text = (
        f"MécaConnect Guinée : votre code de vérification est {code}. "
        f"Ce code expire dans 15 minutes. Ne partagez ce code à personne."
    )

    if channel == "sms":
        sent_ok, provider_info = send_sms_via_gateway(target, message_text)
        if not sent_ok:
            return jsonify({"error": provider_info}), 502

    save_otp_record(target, channel, code, expires_at)

    response_body = {
        "message": (
            f"Code à 6 chiffres envoyé par SMS au {target}. "
            f"Ce code expire dans 15 minutes. Ne partagez ce code à personne."
            if channel == "sms"
            else f"Code à 6 chiffres envoyé par e-mail à {target}. "
            f"Ce code expire dans 15 minutes. Ne partagez ce code à personne."
        ),
        "channel": channel,
        "target": target,
        "expires_at": expires_at.isoformat(),
        "expires_in_minutes": 15,
    }
    if os.environ.get("EXPOSE_DEV_OTP", "false").lower() == "true":
        response_body["dev_code"] = code

    return jsonify(response_body), 200


@app.route("/api/auth/verify-otp", methods=["POST"])
def verify_otp():
    data = request.get_json(silent=True) or {}
    channel = (data.get("channel") or "sms").strip().lower()
    raw_target = (data.get("target") or "").strip()
    code = "".join(ch for ch in str(data.get("code") or "") if ch.isdigit())

    target = normalize_guinea_phone(raw_target) if channel == "sms" else raw_target.lower()
    record = get_otp_record(target)

    if not record:
        return jsonify({"error": "Aucun code actif trouvé pour cet identifiant."}), 400

    if utc_now() > record["expires_at"]:
        delete_otp_record(target)
        return jsonify(
            {
                "error": "Ce code à 6 chiffres a expiré après 15 minutes. Demandez un nouveau code."
            }
        ), 400

    if len(code) != 6 or code != record["code"]:
        return jsonify({"error": "Code à 6 chiffres incorrect."}), 400

    mark_otp_verified(target)
    return jsonify(
        {
            "message": "Code vérifié avec succès. Ne partagez ce code à personne.",
            "verified": True,
            "target": target,
        }
    ), 200


@app.route("/api/auth/register", methods=["POST"])
def register():
    data = request.get_json(silent=True) or {}
    nom = (data.get("nom") or "").strip()
    password = data.get("password") or ""
    role = (data.get("role") or "chauffeur").strip().lower()
    ville = (data.get("ville") or "Conakry").strip()
    channel = (data.get("verification_channel") or "").strip().lower()

    telephone = normalize_guinea_phone(data.get("telephone") or "")
    email = (data.get("email") or "").strip().lower()

    if role not in ("chauffeur", "mecanicien", "admin"):
        role = "chauffeur"

    if not nom or not password:
        return jsonify({"error": "Le nom complet et le mot de passe sont obligatoires."}), 400

    if len(password) < 4:
        return jsonify({"error": "Le mot de passe doit contenir au moins 4 caractères."}), 400

    has_phone = bool(telephone)
    has_email = bool(email)

    if not has_phone and not has_email:
        return jsonify(
            {"error": "Renseignez un numéro de téléphone (+224) ou une adresse e-mail."}
        ), 400

    if has_phone and not is_valid_guinea_phone(telephone):
        return jsonify(
            {"error": "Numéro guinéen invalide. Format attendu : +2246XXXXXXXX."}
        ), 400

    if has_email and ("@" not in email or "." not in email.split("@")[-1]):
        return jsonify({"error": "Adresse e-mail invalide."}), 400

    if has_phone and find_user_by_identifier(telephone):
        return jsonify({"error": "Ce numéro de téléphone est déjà associé à un compte."}), 409

    if has_email and find_user_by_identifier(email):
        return jsonify({"error": "Cette adresse e-mail est déjà associée à un compte."}), 409

    otp_target = telephone if (channel == "sms" or (not channel and has_phone)) else email
    otp_record = get_otp_record(otp_target)
    if not otp_record:
        return jsonify(
            {"error": "Veuillez d'abord demander et vérifier le code à 6 chiffres."}
        ), 400

    if utc_now() > otp_record["expires_at"]:
        delete_otp_record(otp_target)
        return jsonify({"error": "Le code de vérification a expiré après 15 minutes."}), 400

    if not otp_record.get("verified"):
        return jsonify(
            {"error": "Veuillez valider le code à 6 chiffres avant de créer le compte."}
        ), 400

    user_id = str(uuid.uuid4())
    user = {
        "id": user_id,
        "nom": nom,
        "telephone": telephone if has_phone else "",
        "email": email if has_email else "",
        "role": role,
        "ville": ville,
        "password_hash": generate_password_hash(password),
        "verified": True,
        "created_at": utc_now(),
    }

    token = secrets.token_urlsafe(32)
    create_user_record(user, token)
    delete_otp_record(otp_target)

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
            {"error": "Veuillez fournir votre téléphone (+224) ou e-mail et votre mot de passe."}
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
    mode_paiement = (data.get("mode_paiement") or data.get("operateur") or "orange_money").strip().lower()
    telephone = normalize_guinea_phone(data.get("telephone") or user.get("telephone") or "")
    om_validation_mode = (data.get("om_validation_mode") or "redirect").strip().lower()
    om_promo_code = (data.get("om_promo_code") or "").strip()

    if montant_gnf <= 0:
        return jsonify({"error": "Le montant en GNF doit être supérieur à 0."}), 400

    if mode_paiement not in {"orange_money", "mtn_momo", "carte_bancaire", "especes"}:
        return jsonify({"error": "Mode de paiement non pris en charge."}), 400

    payment_url = None
    statut = "confirme"

    if mode_paiement == "orange_money":
        if om_validation_mode == "promo_code":
            if not om_promo_code:
                return jsonify(
                    {"error": "Veuillez saisir le code promo / code de confirmation Orange Money."}
                ), 400
            statut = "confirme_par_code_orange_money"
        else:
            statut = "en_attente_confirmation_orange_money"
            payment_url = (
                f"https://webpayment.orange-money.com/gn"
                f"?amount={montant_gnf}&currency=GNF&msisdn={telephone}"
            )

    payment = {
        "id": str(uuid.uuid4()),
        "user_id": user["id"],
        "montant_gnf": montant_gnf,
        "currency": "GNF",
        "mode_paiement": mode_paiement,
        "operateur": mode_paiement,
        "om_validation_mode": om_validation_mode if mode_paiement == "orange_money" else None,
        "om_promo_code": om_promo_code if mode_paiement == "orange_money" and om_validation_mode == "promo_code" else None,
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

    serialized = {**payment, "created_at": payment["created_at"].isoformat()}
    response = {"message": "Transaction enregistrée.", "payment": serialized}
    if payment_url:
        response["payment_url"] = payment_url

    return jsonify(response), 201


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=os.environ.get("FLASK_DEBUG", "false").lower() == "true")