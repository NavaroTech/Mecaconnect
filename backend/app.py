import math
import os
from flask import Flask, jsonify, request
from flask_cors import CORS
import psycopg2
from psycopg2.extras import RealDictCursor
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "dev-secret-key-change-me")
CORS(app)

default_upload_dir = (
    "/tmp/uploads" if os.getenv("VERCEL") else os.path.join(os.path.dirname(__file__), "uploads")
)
UPLOAD_FOLDER = os.getenv("UPLOAD_FOLDER", default_upload_dir)
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER

BREAKDOWN_TO_SPECIALTY = {
    "Problème de moteur": "Moteur",
    "Surchauffe du moteur": "Moteur",
    "Batterie déchargée": "Électricité automobile",
    "Panne électrique": "Électricité automobile",
    "Problème de démarrage": "Diagnostic électronique",
    "Pneu crevé": "Pneumatique",
    "Problème de freinage": "Freinage",
    "Autre problème": "Mécanique générale",
}


def get_db_connection():
    database_url = os.getenv("DATABASE_URL")
    if database_url:
        return psycopg2.connect(database_url, cursor_factory=RealDictCursor)

    return psycopg2.connect(
        host=os.getenv("DB_HOST", "localhost"),
        port=os.getenv("DB_PORT", "5432"),
        dbname=os.getenv("DB_NAME", "mecaconnect_db"),
        user=os.getenv("DB_USER", "postgres"),
        password=os.getenv("DB_PASSWORD", "postgres"),
        cursor_factory=RealDictCursor,
    )


def haversine_km(lat1, lon1, lat2, lon2):
    if None in (lat1, lon1, lat2, lon2):
        return 9999.0
    r = 6371.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def create_notification(cur, user_id, title, message):
    cur.execute(
        """
        INSERT INTO notifications (user_id, title, message)
        VALUES (%s, %s, %s);
        """,
        (user_id, title, message),
    )


def get_commission_rate(cur):
    cur.execute("SELECT value FROM platform_settings WHERE key = 'commission_rate_percent';")
    row = cur.fetchone()
    try:
        return float(row["value"]) if row else 10.0
    except (ValueError, TypeError):
        return 10.0


@app.get("/api/health")
def health():
    return jsonify({"status": "ok", "service": "MECACONNECT"}), 200


@app.get("/api/specialties")
def get_specialties():
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, name FROM specialties ORDER BY id ASC;")
            rows = cur.fetchall()
    return jsonify({"specialties": rows}), 200


@app.post("/api/auth/register")
def register():
    data = request.get_json(silent=True) or {}
    full_name = (data.get("full_name") or "").strip()
    phone = (data.get("phone") or "").strip()
    email = (data.get("email") or "").strip() or None
    password = data.get("password") or ""
    role = (data.get("role") or "driver").strip().lower()

    if not full_name or not phone or len(password) < 6:
        return jsonify({"error": "Nom complet, téléphone et mot de passe (6 car. min.) requis."}), 400
    if role not in ("driver", "mechanic"):
        return jsonify({"error": "Rôle invalide."}), 400

    password_hash = generate_password_hash(password)

    conn = None
    try:
        conn = get_db_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id FROM users WHERE phone = %s OR (%s IS NOT NULL AND email = %s);",
                    (phone, email, email),
                )
                if cur.fetchone():
                    return jsonify({"error": "Ce téléphone ou cet email est déjà utilisé."}), 409

                cur.execute(
                    """
                    INSERT INTO users (full_name, phone, email, password_hash, role)
                    VALUES (%s, %s, %s, %s, %s)
                    RETURNING id, full_name, phone, email, role;
                    """,
                    (full_name, phone, email, password_hash, role),
                )
                user = cur.fetchone()
                uid = user["id"]

                if role == "driver":
                    cur.execute(
                        "INSERT INTO drivers (user_id, address) VALUES (%s, %s);",
                        (uid, (data.get("address") or "").strip() or None),
                    )
                else:
                    lat = data.get("latitude")
                    lng = data.get("longitude")
                    location_sql = "NULL"
                    params = [
                        uid,
                        (data.get("business_name") or "").strip() or None,
                        (data.get("license_number") or "").strip() or None,
                        lat,
                        lng,
                    ]
                    if lat is not None and lng is not None:
                        location_sql = "ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography"
                        params.extend([float(lng), float(lat)])

                    cur.execute(
                        f"""
                        INSERT INTO mechanics (user_id, business_name, license_number, latitude, longitude, location)
                        VALUES (%s, %s, %s, %s, %s, {location_sql});
                        """,
                        tuple(params),
                    )
                    for spec_id in data.get("specialty_ids") or []:
                        cur.execute(
                            """
                            INSERT INTO mechanic_specialties (mechanic_id, specialty_id)
                            VALUES (%s, %s) ON CONFLICT DO NOTHING;
                            """,
                            (uid, int(spec_id)),
                        )

                create_notification(
                    cur,
                    uid,
                    "Bienvenue sur MECACONNECT",
                    "Votre compte a été créé. Votre panne, notre solution !",
                )

        return jsonify({"message": "Inscription réussie.", "user": user}), 201
    except Exception as exc:
        if conn:
            conn.rollback()
        return jsonify({"error": f"Erreur inscription : {exc}"}), 500
    finally:
        if conn:
            conn.close()


@app.post("/api/auth/login")
def login():
    data = request.get_json(silent=True) or {}
    identifier = (data.get("identifier") or "").strip()
    password = data.get("password") or ""

    if not identifier or not password:
        return jsonify({"error": "Identifiant et mot de passe requis."}), 400

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, full_name, phone, email, password_hash, role, is_active
                FROM users WHERE phone = %s OR email = %s LIMIT 1;
                """,
                (identifier, identifier),
            )
            user = cur.fetchone()

    if not user or not check_password_hash(user["password_hash"], password):
        return jsonify({"error": "Identifiant ou mot de passe incorrect."}), 401
    if not user["is_active"]:
        return jsonify({"error": "Compte suspendu."}), 403

    return jsonify({
        "message": "Connexion réussie.",
        "user": {
            "id": user["id"],
            "full_name": user["full_name"],
            "phone": user["phone"],
            "email": user["email"],
            "role": user["role"],
        },
    }), 200


@app.get("/api/drivers/<int:user_id>/vehicles")
def get_driver_vehicles(user_id):
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, driver_id, vehicle_type, brand, model, license_plate, year
                FROM vehicles
                WHERE driver_id = %s
                ORDER BY id DESC;
                """,
                (user_id,),
            )
            rows = cur.fetchall()
    return jsonify({"vehicles": rows}), 200


@app.post("/api/drivers/<int:user_id>/vehicles")
def create_driver_vehicle(user_id):
    data = request.get_json(silent=True) or {}
    vehicle_type = (data.get("vehicle_type") or "").strip()
    brand = (data.get("brand") or "").strip()
    model = (data.get("model") or "").strip()
    license_plate = (data.get("license_plate") or "").strip()

    year_raw = data.get("year")
    year = None
    if year_raw not in (None, "", "null"):
        try:
            year = int(year_raw)
        except (ValueError, TypeError):
            return jsonify({"error": "L'année du véhicule doit être un nombre valide."}), 400

    if not vehicle_type or not brand or not model or not license_plate:
        return jsonify({
            "error": "Type de véhicule, marque, modèle et immatriculation sont requis."
        }), 400

    conn = None
    try:
        conn = get_db_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute("SELECT user_id FROM drivers WHERE user_id = %s;", (user_id,))
                if not cur.fetchone():
                    return jsonify({"error": "Profil chauffeur introuvable."}), 404

                cur.execute(
                    """
                    INSERT INTO vehicles (driver_id, vehicle_type, brand, model, license_plate, year)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    RETURNING *;
                    """,
                    (user_id, vehicle_type, brand, model, license_plate, year),
                )
                vehicle = cur.fetchone()

        return jsonify({"message": "Véhicule enregistré.", "vehicle": vehicle}), 201
    except Exception as exc:
        if conn:
            conn.rollback()
        return jsonify({"error": f"Erreur ajout véhicule : {exc}"}), 500
    finally:
        if conn:
            conn.close()


@app.delete("/api/drivers/<int:user_id>/vehicles/<int:vehicle_id>")
def delete_driver_vehicle(user_id, vehicle_id):
    conn = None
    try:
        conn = get_db_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM vehicles WHERE id = %s AND driver_id = %s RETURNING id;",
                    (vehicle_id, user_id),
                )
                deleted = cur.fetchone()
                if not deleted:
                    return jsonify({"error": "Véhicule introuvable."}), 404

        return jsonify({"message": "Véhicule supprimé.", "deleted_id": deleted["id"]}), 200
    except Exception as exc:
        if conn:
            conn.rollback()
        return jsonify({"error": f"Erreur suppression véhicule : {exc}"}), 500
    finally:
        if conn:
            conn.close()


@app.put("/api/mechanics/<int:user_id>/location")
def update_mechanic_location(user_id):
    data = request.get_json(silent=True) or {}
    lat = data.get("latitude")
    lng = data.get("longitude")
    is_available = data.get("is_available")

    if lat is None or lng is None:
        return jsonify({"error": "latitude et longitude sont requises."}), 400

    try:
        lat_val = float(lat)
        lng_val = float(lng)
    except (ValueError, TypeError):
        return jsonify({"error": "latitude et longitude doivent être numériques."}), 400

    conn = None
    try:
        conn = get_db_connection()
        with conn:
            with conn.cursor() as cur:
                if is_available is None:
                    cur.execute(
                        """
                        UPDATE mechanics
                        SET latitude = %s,
                            longitude = %s,
                            location = ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography,
                            updated_at = CURRENT_TIMESTAMP
                        WHERE user_id = %s
                        RETURNING user_id, latitude, longitude, is_available, is_verified;
                        """,
                        (lat_val, lng_val, lng_val, lat_val, user_id),
                    )
                else:
                    cur.execute(
                        """
                        UPDATE mechanics
                        SET latitude = %s,
                            longitude = %s,
                            location = ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography,
                            is_available = %s,
                            updated_at = CURRENT_TIMESTAMP
                        WHERE user_id = %s
                        RETURNING user_id, latitude, longitude, is_available, is_verified;
                        """,
                        (lat_val, lng_val, lng_val, lat_val, bool(is_available), user_id),
                    )
                updated = cur.fetchone()
                if not updated:
                    return jsonify({"error": "Profil mécanicien introuvable."}), 404

        return jsonify({"message": "Position mise à jour.", "mechanic": updated}), 200
    except Exception as exc:
        if conn:
            conn.rollback()
        return jsonify({"error": f"Erreur mise à jour position : {exc}"}), 500
    finally:
        if conn:
            conn.close()


@app.get("/api/mechanics/<int:user_id>/interventions")
def get_mechanic_interventions(user_id):
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    i.id,
                    i.request_id,
                    i.status,
                    i.proposed_at,
                    i.responded_at,
                    i.completed_at,
                    br.vehicle_type,
                    br.brand,
                    br.model,
                    br.license_plate,
                    br.breakdown_type,
                    br.urgency_level,
                    br.description,
                    br.latitude,
                    br.longitude,
                    br.phone AS driver_phone,
                    u.full_name AS driver_name
                FROM interventions i
                JOIN breakdown_requests br ON br.id = i.request_id
                JOIN users u ON u.id = br.driver_id
                WHERE i.mechanic_id = %s
                ORDER BY i.proposed_at DESC, i.id DESC;
                """,
                (user_id,),
            )
            items = cur.fetchall()

            cur.execute(
                """
                SELECT is_verified, is_available, latitude, longitude, rating_avg, rating_count, balance_gnf
                FROM mechanics
                WHERE user_id = %s;
                """,
                (user_id,),
            )
            mech = cur.fetchone()

    if not mech:
        return jsonify({"error": "Profil mécanicien introuvable."}), 404

    stats = {
        "received": len(items),
        "proposed": sum(1 for x in items if x["status"] == "proposed"),
        "accepted": sum(1 for x in items if x["status"] == "accepted"),
        "completed": sum(1 for x in items if x["status"] == "completed"),
        "balance_gnf": int(mech["balance_gnf"] or 0),
    }

    return jsonify({
        "mechanic": mech,
        "stats": stats,
        "interventions": items,
    }), 200


@app.get("/api/drivers/<int:user_id>/dashboard")
def get_driver_dashboard(user_id):
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT user_id, address, total_requests, total_spent_gnf
                FROM drivers
                WHERE user_id = %s;
                """,
                (user_id,),
            )
            driver = cur.fetchone()
            if not driver:
                return jsonify({"error": "Profil chauffeur introuvable."}), 404

            cur.execute(
                """
                SELECT
                    br.id,
                    br.vehicle_type,
                    br.brand,
                    br.model,
                    br.license_plate,
                    br.breakdown_type,
                    br.urgency_level,
                    br.description,
                    br.latitude,
                    br.longitude,
                    br.phone,
                    br.status,
                    br.created_at,
                    i.id AS intervention_id,
                    i.status AS intervention_status,
                    i.mechanic_id,
                    u_mech.full_name AS mechanic_name,
                    u_mech.phone AS mechanic_phone,
                    m.business_name AS mechanic_business,
                    r.rating AS review_rating,
                    r.comment AS review_comment
                FROM breakdown_requests br
                LEFT JOIN interventions i
                    ON i.request_id = br.id
                   AND i.status IN ('accepted', 'proposed', 'completed')
                LEFT JOIN users u_mech ON u_mech.id = i.mechanic_id
                LEFT JOIN mechanics m ON m.user_id = i.mechanic_id
                LEFT JOIN reviews r ON r.intervention_id = i.id
                WHERE br.driver_id = %s
                ORDER BY br.created_at DESC, br.id DESC, i.id DESC;
                """,
                (user_id,),
            )
            rows = cur.fetchall()

    seen_requests = {}
    for r in rows:
        req_id = r["id"]
        if req_id not in seen_requests:
            seen_requests[req_id] = r
        else:
            existing_st = seen_requests[req_id]["intervention_status"]
            curr_st = r["intervention_status"]
            if existing_st not in ("accepted", "completed") and curr_st in ("accepted", "completed"):
                seen_requests[req_id] = r

    requests_list = list(seen_requests.values())

    pending_count = sum(1 for x in requests_list if x["status"] in ("pending", "searching"))
    active_count = sum(1 for x in requests_list if x["status"] in ("assigned", "accepted", "in_progress"))
    done_count = sum(1 for x in requests_list if x["status"] == "completed")
    total_count = max(int(driver["total_requests"] or 0), len(requests_list))

    return jsonify({
        "driver": {
            "user_id": driver["user_id"],
            "address": driver["address"],
            "total_spent_gnf": int(driver["total_spent_gnf"] or 0),
        },
        "stats": {
            "total_requests": total_count,
            "pending": pending_count,
            "active": active_count,
            "completed": done_count,
            "total_spent_gnf": int(driver["total_spent_gnf"] or 0),
        },
        "requests": requests_list,
    }), 200


def find_ranked_mechanics(cur, breakdown_type, lat, lng, exclude_mechanic_ids=None):
    exclude_mechanic_ids = exclude_mechanic_ids or []
    preferred_specialty = BREAKDOWN_TO_SPECIALTY.get(breakdown_type, "Mécanique générale")

    cur.execute(
        """
        SELECT
            m.user_id AS mechanic_id,
            u.full_name,
            u.phone,
            m.business_name,
            m.latitude,
            m.longitude,
            m.rating_avg,
            COALESCE(array_agg(DISTINCT s.name) FILTER (WHERE s.name IS NOT NULL), '{}') AS specialties
        FROM mechanics m
        JOIN users u ON u.id = m.user_id
        LEFT JOIN mechanic_specialties ms ON ms.mechanic_id = m.user_id
        LEFT JOIN specialties s ON s.id = ms.specialty_id
        WHERE u.is_active = TRUE
          AND m.is_verified = TRUE
          AND m.is_available = TRUE
          AND NOT (m.user_id = ANY(%s))
        GROUP BY m.user_id, u.full_name, u.phone, m.business_name, m.latitude, m.longitude, m.rating_avg;
        """,
        (exclude_mechanic_ids,),
    )
    rows = cur.fetchall()

    ranked = []
    for r in rows:
        specs = r["specialties"] or []
        has_exact_spec = preferred_specialty in specs or "Mécanique générale" in specs
        dist_km = haversine_km(lat, lng, r["latitude"], r["longitude"])
        spec_penalty = 0.0 if has_exact_spec else 15.0
        score = dist_km + spec_penalty
        ranked.append({
            "mechanic_id": r["mechanic_id"],
            "full_name": r["full_name"],
            "phone": r["phone"],
            "business_name": r["business_name"],
            "specialties": specs,
            "matched_specialty": has_exact_spec,
            "distance_km": round(dist_km, 2),
            "rating_avg": float(r["rating_avg"] or 0),
            "score": round(score, 2),
        })

    ranked.sort(key=lambda item: (item["score"], -item["rating_avg"]))
    return ranked


@app.post("/api/breakdowns")
def create_breakdown():
    photo_url = None
    if request.content_type and "multipart/form-data" in request.content_type:
        data = request.form.to_dict()
        file = request.files.get("photo")
        if file and file.filename:
            filename = secure_filename(file.filename)
            save_path = os.path.join(app.config["UPLOAD_FOLDER"], filename)
            file.save(save_path)
            photo_url = f"/uploads/{filename}"
    else:
        data = request.get_json(silent=True) or {}

    required = [
        "driver_id", "vehicle_type", "brand", "model", "license_plate",
        "breakdown_type", "description", "latitude", "longitude", "phone", "urgency_level",
    ]
    if any(data.get(k) in (None, "") for k in required):
        return jsonify({"error": "Tous les champs obligatoires de la demande doivent être renseignés."}), 400

    driver_id = int(data["driver_id"])
    lat = float(data["latitude"])
    lng = float(data["longitude"])

    conn = None
    try:
        conn = get_db_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute("SELECT user_id FROM drivers WHERE user_id = %s;", (driver_id,))
                if not cur.fetchone():
                    return jsonify({"error": "Profil chauffeur introuvable."}), 404

                cur.execute(
                    """
                    INSERT INTO breakdown_requests (
                        driver_id, vehicle_type, brand, model, license_plate,
                        breakdown_type, description, photo_url, latitude, longitude,
                        location, phone, urgency_level, status
                    )
                    VALUES (
                        %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s,
                        ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography,
                        %s, %s, 'searching'
                    )
                    RETURNING *;
                    """,
                    (
                        driver_id,
                        data["vehicle_type"].strip(),
                        data["brand"].strip(),
                        data["model"].strip(),
                        data["license_plate"].strip(),
                        data["breakdown_type"].strip(),
                        data["description"].strip(),
                        photo_url,
                        lat,
                        lng,
                        lng,
                        lat,
                        data["phone"].strip(),
                        data["urgency_level"].strip(),
                    ),
                )
                req_row = cur.fetchone()

                cur.execute(
                    "UPDATE drivers SET total_requests = total_requests + 1 WHERE user_id = %s;",
                    (driver_id,),
                )

                candidates = find_ranked_mechanics(cur, req_row["breakdown_type"], lat, lng)
                proposed_intervention = None

                if candidates:
                    top_mech = candidates[0]
                    cur.execute(
                        """
                        INSERT INTO interventions (request_id, mechanic_id, status)
                        VALUES (%s, %s, 'proposed')
                        RETURNING *;
                        """,
                        (req_row["id"], top_mech["mechanic_id"]),
                    )
                    proposed_intervention = cur.fetchone()
                    create_notification(
                        cur,
                        top_mech["mechanic_id"],
                        "Nouvelle demande de dépannage",
                        f"Panne signalée ({req_row['breakdown_type']}) à {top_mech['distance_km']} km.",
                    )

                create_notification(
                    cur,
                    driver_id,
                    "Demande envoyée",
                    "Votre demande est enregistrée et la recherche automatique d'un mécanicien est lancée.",
                )

        return jsonify({
            "message": "Demande créée et recherche lancée.",
            "request": req_row,
            "candidates": candidates,
            "proposed_intervention": proposed_intervention,
        }), 201
    except Exception as exc:
        if conn:
            conn.rollback()
        return jsonify({"error": f"Erreur création demande : {exc}"}), 500
    finally:
        if conn:
            conn.close()


@app.post("/api/interventions/<int:intervention_id>/respond")
def respond_intervention(intervention_id):
    data = request.get_json(silent=True) or {}
    action = (data.get("action") or "").strip().lower()
    if action not in ("accept", "refuse"):
        return jsonify({"error": "Action attendue : 'accept' ou 'refuse'."}), 400

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM interventions WHERE id = %s;", (intervention_id,))
            inter = cur.fetchone()
            if not inter:
                return jsonify({"error": "Intervention introuvable."}), 404

            cur.execute("SELECT * FROM breakdown_requests WHERE id = %s;", (inter["request_id"],))
            req_row = cur.fetchone()

            if action == "accept":
                cur.execute(
                    """
                    UPDATE interventions
                    SET status = 'accepted', responded_at = CURRENT_TIMESTAMP
                    WHERE id = %s RETURNING *;
                    """,
                    (intervention_id,),
                )
                updated_inter = cur.fetchone()
                cur.execute(
                    "UPDATE breakdown_requests SET status = 'assigned' WHERE id = %s;",
                    (inter["request_id"],),
                )
                create_notification(
                    cur,
                    req_row["driver_id"],
                    "Mécanicien trouvé / Intervention acceptée",
                    "Un mécanicien a accepté votre demande de dépannage.",
                )
                conn.commit()
                return jsonify({"intervention": updated_inter, "next_candidate": None}), 200

            cur.execute(
                """
                UPDATE interventions
                SET status = 'refused', responded_at = CURRENT_TIMESTAMP
                WHERE id = %s;
                """,
                (intervention_id,),
            )
            cur.execute(
                "SELECT mechanic_id FROM interventions WHERE request_id = %s;",
                (inter["request_id"],),
            )
            tried_ids = [row["mechanic_id"] for row in cur.fetchall()]
            candidates = find_ranked_mechanics(
                cur, req_row["breakdown_type"], req_row["latitude"], req_row["longitude"], tried_ids
            )
            next_inter = None
            if candidates:
                next_mech = candidates[0]
                cur.execute(
                    """
                    INSERT INTO interventions (request_id, mechanic_id, status)
                    VALUES (%s, %s, 'proposed') RETURNING *;
                    """,
                    (inter["request_id"], next_mech["mechanic_id"]),
                )
                next_inter = cur.fetchone()
                create_notification(
                    cur,
                    next_mech["mechanic_id"],
                    "Nouvelle demande de dépannage",
                    f"Nouvelle proposition de dépannage ({req_row['breakdown_type']}).",
                )
            else:
                cur.execute(
                    "UPDATE breakdown_requests SET status = 'pending' WHERE id = %s;",
                    (inter["request_id"],),
                )

            conn.commit()
            return jsonify({"message": "Demande refusée.", "next_intervention": next_inter}), 200


@app.post("/api/interventions/<int:intervention_id>/complete")
def complete_intervention(intervention_id):
    conn = None
    try:
        conn = get_db_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute("SELECT * FROM interventions WHERE id = %s;", (intervention_id,))
                inter = cur.fetchone()
                if not inter:
                    return jsonify({"error": "Intervention introuvable."}), 404

                cur.execute("SELECT * FROM breakdown_requests WHERE id = %s;", (inter["request_id"],))
                req_row = cur.fetchone()

                cur.execute(
                    """
                    UPDATE interventions
                    SET status = 'completed',
                        completed_at = COALESCE(completed_at, CURRENT_TIMESTAMP)
                    WHERE id = %s
                    RETURNING *;
                    """,
                    (intervention_id,),
                )
                updated_inter = cur.fetchone()

                cur.execute(
                    "UPDATE breakdown_requests SET status = 'completed' WHERE id = %s;",
                    (inter["request_id"],),
                )

                if req_row:
                    create_notification(
                        cur,
                        req_row["driver_id"],
                        "Intervention terminée",
                        f"L'intervention #{intervention_id} a été marquée comme terminée. Vous pouvez noter le mécanicien.",
                    )
                create_notification(
                    cur,
                    inter["mechanic_id"],
                    "Intervention clôturée",
                    f"L'intervention #{intervention_id} est enregistrée comme terminée.",
                )

        return jsonify({
            "message": "Intervention marquée comme terminée.",
            "intervention": updated_inter,
        }), 200
    except Exception as exc:
        if conn:
            conn.rollback()
        return jsonify({"error": f"Erreur clôture intervention : {exc}"}), 500
    finally:
        if conn:
            conn.close()


@app.post("/api/reviews")
def create_review():
    data = request.get_json(silent=True) or {}
    try:
        intervention_id = int(data.get("intervention_id"))
        driver_id = int(data.get("driver_id"))
        rating = int(data.get("rating"))
    except (ValueError, TypeError):
        return jsonify({"error": "intervention_id, driver_id et rating (1 à 5) sont requis."}), 400

    if rating < 1 or rating > 5:
        return jsonify({"error": "La note doit être comprise entre 1 et 5."}), 400

    comment = (data.get("comment") or "").strip() or None

    conn = None
    try:
        conn = get_db_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT i.id, i.status, i.mechanic_id, br.driver_id
                    FROM interventions i
                    JOIN breakdown_requests br ON br.id = i.request_id
                    WHERE i.id = %s;
                    """,
                    (intervention_id,),
                )
                row = cur.fetchone()
                if not row:
                    return jsonify({"error": "Intervention introuvable."}), 404
                if int(row["driver_id"]) != driver_id:
                    return jsonify({"error": "Ce chauffeur n'est pas l'auteur de cette demande."}), 403
                if row["status"] != "completed":
                    return jsonify({"error": "L'intervention doit être terminée avant d'être évaluée."}), 400

                mechanic_id = int(row["mechanic_id"])

                cur.execute(
                    """
                    INSERT INTO reviews (intervention_id, driver_id, mechanic_id, rating, comment)
                    VALUES (%s, %s, %s, %s, %s)
                    ON CONFLICT (intervention_id)
                    DO UPDATE SET rating = EXCLUDED.rating, comment = EXCLUDED.comment
                    RETURNING *;
                    """,
                    (intervention_id, driver_id, mechanic_id, rating, comment),
                )
                review = cur.fetchone()

                cur.execute(
                    """
                    SELECT
                        COALESCE(AVG(rating), 0)::numeric(3,2) AS avg_r,
                        COUNT(*)::int AS total_r
                    FROM reviews
                    WHERE mechanic_id = %s;
                    """,
                    (mechanic_id,),
                )
                agg = cur.fetchone()
                avg_rating = float(agg["avg_r"])
                rating_count = int(agg["total_r"])

                cur.execute(
                    "UPDATE mechanics SET rating_avg = %s, rating_count = %s WHERE user_id = %s;",
                    (avg_rating, rating_count, mechanic_id),
                )

                create_notification(
                    cur,
                    mechanic_id,
                    "Nouvelle évaluation reçue",
                    f"Vous avez reçu une note de {rating}/5 pour l'intervention #{intervention_id}.",
                )

        return jsonify({
            "message": "Évaluation enregistrée.",
            "review": review,
            "rating_avg": avg_rating,
            "rating_count": rating_count,
        }), 201
    except Exception as exc:
        if conn:
            conn.rollback()
        return jsonify({"error": f"Erreur évaluation : {exc}"}), 500
    finally:
        if conn:
            conn.close()


@app.post("/api/complaints")
def create_complaint():
    data = request.get_json(silent=True) or {}
    try:
        user_id = int(data.get("user_id"))
    except (ValueError, TypeError):
        return jsonify({"error": "user_id est requis."}), 400

    intervention_raw = data.get("intervention_id")
    intervention_id = None
    if intervention_raw not in (None, "", "null"):
        try:
            intervention_id = int(intervention_raw)
        except (ValueError, TypeError):
            return jsonify({"error": "intervention_id doit être un entier valide."}), 400

    subject = (data.get("subject") or "").strip()
    message = (data.get("message") or "").strip()
    if not subject or not message:
        return jsonify({"error": "L'objet et le message de la réclamation sont requis."}), 400

    conn = None
    try:
        conn = get_db_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id, full_name FROM users WHERE id = %s;", (user_id,))
                user_row = cur.fetchone()
                if not user_row:
                    return jsonify({"error": "Utilisateur introuvable."}), 404

                mechanic_id = None
                if intervention_id is not None:
                    cur.execute(
                        "SELECT id, mechanic_id FROM interventions WHERE id = %s;",
                        (intervention_id,),
                    )
                    inter_row = cur.fetchone()
                    if not inter_row:
                        return jsonify({"error": f"Intervention #{intervention_id} introuvable."}), 404
                    mechanic_id = inter_row["mechanic_id"]

                cur.execute(
                    """
                    INSERT INTO complaints (user_id, intervention_id, subject, message, status)
                    VALUES (%s, %s, %s, %s, 'open')
                    RETURNING *;
                    """,
                    (user_id, intervention_id, subject, message),
                )
                complaint = cur.fetchone()

                create_notification(
                    cur,
                    user_id,
                    "Réclamation enregistrée",
                    f"Votre réclamation « {subject} » a bien été transmise à l'équipe MECACONNECT.",
                )
                if mechanic_id:
                    create_notification(
                        cur,
                        mechanic_id,
                        "Réclamation liée à une intervention",
                        f"Une réclamation a été ouverte concernant l'intervention #{intervention_id}.",
                    )

        return jsonify({"message": "Réclamation enregistrée.", "complaint": complaint}), 201
    except Exception as exc:
        if conn:
            conn.rollback()
        return jsonify({"error": f"Erreur réclamation : {exc}"}), 500
    finally:
        if conn:
            conn.close()


@app.get("/api/complaints/user/<int:user_id>")
def get_user_complaints(user_id):
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, user_id, intervention_id, subject, message, status, created_at
                FROM complaints
                WHERE user_id = %s
                ORDER BY created_at DESC, id DESC;
                """,
                (user_id,),
            )
            rows = cur.fetchall()
    return jsonify({"complaints": rows}), 200


@app.get("/api/admin/complaints")
def admin_list_complaints():
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    c.id,
                    c.user_id,
                    u.full_name AS author_name,
                    u.phone AS author_phone,
                    u.role AS author_role,
                    c.intervention_id,
                    c.subject,
                    c.message,
                    c.status,
                    c.created_at
                FROM complaints c
                JOIN users u ON u.id = c.user_id
                ORDER BY
                    CASE c.status
                        WHEN 'open' THEN 1
                        WHEN 'in_review' THEN 2
                        ELSE 3
                    END,
                    c.created_at DESC,
                    c.id DESC;
                """,
            )
            rows = cur.fetchall()
    return jsonify({"complaints": rows}), 200


@app.post("/api/admin/complaints/<int:complaint_id>/status")
def admin_update_complaint_status(complaint_id):
    data = request.get_json(silent=True) or {}
    status = (data.get("status") or "").strip().lower()
    if status not in ("open", "in_review", "resolved"):
        return jsonify({"error": "Statut invalide ('open', 'in_review' ou 'resolved')."}), 400

    conn = None
    try:
        conn = get_db_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE complaints
                    SET status = %s
                    WHERE id = %s
                    RETURNING *;
                    """,
                    (status, complaint_id),
                )
                updated = cur.fetchone()
                if not updated:
                    return jsonify({"error": "Réclamation introuvable."}), 404

                status_label = {
                    "open": "ouverte",
                    "in_review": "en cours d'examen",
                    "resolved": "résolue",
                }[status]

                create_notification(
                    cur,
                    updated["user_id"],
                    "Mise à jour de votre réclamation",
                    f"Votre réclamation #{complaint_id} (« {updated['subject']} ») est désormais {status_label}.",
                )

        return jsonify({"message": "Statut de réclamation mis à jour.", "complaint": updated}), 200
    except Exception as exc:
        if conn:
            conn.rollback()
        return jsonify({"error": f"Erreur mise à jour réclamation : {exc}"}), 500
    finally:
        if conn:
            conn.close()


@app.post("/api/payments")
def create_payment():
    data = request.get_json(silent=True) or {}
    intervention_id = data.get("intervention_id")
    amount_gnf = data.get("amount_gnf")
    payment_method = (data.get("payment_method") or "mobile_money").strip()

    if not intervention_id or amount_gnf is None:
        return jsonify({"error": "intervention_id et amount_gnf sont requis."}), 400
    if payment_method not in ("cash", "mobile_money", "card"):
        return jsonify({"error": "Mode de paiement invalide."}), 400

    try:
        intervention_id_val = int(intervention_id)
        amount_val = int(float(amount_gnf))
    except (ValueError, TypeError):
        return jsonify({"error": "intervention_id et amount_gnf doivent être numériques."}), 400

    if amount_val < 0:
        return jsonify({"error": "Le montant doit être positif."}), 400

    conn = None
    try:
        conn = get_db_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT i.id, i.mechanic_id, br.driver_id
                    FROM interventions i
                    JOIN breakdown_requests br ON br.id = i.request_id
                    WHERE i.id = %s;
                    """,
                    (intervention_id_val,),
                )
                parties = cur.fetchone()
                if not parties:
                    return jsonify({"error": f"Intervention #{intervention_id_val} introuvable."}), 404

                cur.execute("SELECT id FROM payments WHERE intervention_id = %s;", (intervention_id_val,))
                if cur.fetchone():
                    return jsonify({"error": f"L'intervention #{intervention_id_val} a déjà été payée."}), 409

                rate = get_commission_rate(cur)
                commission_val = int(round(amount_val * (rate / 100.0)))
                earning_val = int(amount_val - commission_val)

                cur.execute(
                    """
                    INSERT INTO payments (
                        intervention_id, amount_gnf, commission_rate,
                        commission_gnf, mechanic_earning_gnf, payment_method,
                        payment_status, paid_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, 'paid', CURRENT_TIMESTAMP)
                    RETURNING *;
                    """,
                    (
                        intervention_id_val,
                        amount_val,
                        rate,
                        commission_val,
                        earning_val,
                        payment_method,
                    ),
                )
                payment = cur.fetchone()

                cur.execute(
                    "UPDATE mechanics SET balance_gnf = balance_gnf + %s WHERE user_id = %s;",
                    (earning_val, parties["mechanic_id"]),
                )
                cur.execute(
                    "UPDATE drivers SET total_spent_gnf = total_spent_gnf + %s WHERE user_id = %s;",
                    (amount_val, parties["driver_id"]),
                )
                create_notification(
                    cur,
                    parties["driver_id"],
                    "Paiement confirmé",
                    f"Paiement de {amount_val:,} GNF confirmé.".replace(",", " "),
                )
                create_notification(
                    cur,
                    parties["mechanic_id"],
                    "Paiement reçu",
                    f"Revenu net crédité : {earning_val:,} GNF (commission {rate}% : {commission_val:,} GNF).".replace(",", " "),
                )

        return jsonify({"payment": payment}), 201
    except Exception as exc:
        if conn:
            conn.rollback()
        return jsonify({"error": f"Erreur paiement : {exc}"}), 500
    finally:
        if conn:
            conn.close()


@app.get("/api/notifications/<int:user_id>")
def get_notifications(user_id):
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, title, message, is_read, created_at
                FROM notifications WHERE user_id = %s ORDER BY created_at DESC;
                """,
                (user_id,),
            )
            rows = cur.fetchall()
    return jsonify({"notifications": rows}), 200


@app.get("/api/admin/commission")
def get_admin_commission():
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            rate = get_commission_rate(cur)
    return jsonify({"commission_rate_percent": rate}), 200


@app.put("/api/admin/commission")
def update_admin_commission():
    data = request.get_json(silent=True) or {}
    rate = data.get("commission_rate_percent")
    try:
        rate_float = float(rate)
        if rate_float < 0 or rate_float > 100:
            raise ValueError()
    except (ValueError, TypeError):
        return jsonify({"error": "Taux de commission invalide (0 à 100)."}), 400

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO platform_settings (key, value, updated_at)
                VALUES ('commission_rate_percent', %s, CURRENT_TIMESTAMP)
                ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = CURRENT_TIMESTAMP;
                """,
                (str(rate_float),),
            )
        conn.commit()

    return jsonify({"message": "Taux mis à jour.", "commission_rate_percent": rate_float}), 200


@app.get("/api/admin/overview")
def admin_overview():
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS total_users FROM users WHERE is_active = TRUE;")
            active_users = cur.fetchone()["total_users"]

            cur.execute("SELECT COUNT(*) AS pending_mechanics FROM mechanics WHERE is_verified = FALSE;")
            pending_mechanics = cur.fetchone()["pending_mechanics"]

            cur.execute("SELECT COUNT(*) AS total_breakdowns FROM breakdown_requests;")
            total_breakdowns = cur.fetchone()["total_breakdowns"]

            rate = get_commission_rate(cur)

            cur.execute(
                """
                SELECT
                    u.id AS user_id,
                    u.full_name,
                    u.phone,
                    u.email,
                    u.role,
                    u.is_active,
                    m.business_name,
                    m.license_number,
                    m.is_verified,
                    m.is_available,
                    m.rating_avg,
                    m.rating_count,
                    m.balance_gnf
                FROM users u
                LEFT JOIN mechanics m ON m.user_id = u.id
                WHERE u.role IN ('driver', 'mechanic')
                ORDER BY u.id DESC;
                """,
            )
            accounts = cur.fetchall()

    return jsonify({
        "stats": {
            "active_users": active_users,
            "pending_mechanics": pending_mechanics,
            "total_breakdowns": total_breakdowns,
            "commission_rate_percent": rate,
        },
        "accounts": accounts,
    }), 200


@app.post("/api/admin/mechanics/<int:mechanic_user_id>/verify")
def admin_verify_mechanic(mechanic_user_id):
    data = request.get_json(silent=True) or {}
    is_verified = bool(data.get("is_verified", True))

    conn = None
    try:
        conn = get_db_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE mechanics
                    SET is_verified = %s,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE user_id = %s
                    RETURNING user_id, is_verified, is_available;
                    """,
                    (is_verified, mechanic_user_id),
                )
                mech = cur.fetchone()
                if not mech:
                    return jsonify({"error": "Mécanicien introuvable."}), 404

                create_notification(
                    cur,
                    mechanic_user_id,
                    "Statut de vérification",
                    "Votre compte mécanicien a été vérifié par l'administrateur."
                    if is_verified
                    else "La vérification de votre compte mécanicien a été retirée.",
                )

        return jsonify({"message": "Statut de vérification mis à jour.", "mechanic": mech}), 200
    except Exception as exc:
        if conn:
            conn.rollback()
        return jsonify({"error": f"Erreur vérification mécanicien : {exc}"}), 500
    finally:
        if conn:
            conn.close()


@app.post("/api/admin/users/<int:target_user_id>/status")
def admin_set_user_status(target_user_id):
    data = request.get_json(silent=True) or {}
    is_active = bool(data.get("is_active", True))

    conn = None
    try:
        conn = get_db_connection()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE users
                    SET is_active = %s
                    WHERE id = %s
                    RETURNING id, full_name, role, is_active;
                    """,
                    (is_active, target_user_id),
                )
                updated_user = cur.fetchone()
                if not updated_user:
                    return jsonify({"error": "Utilisateur introuvable."}), 404

        return jsonify({"message": "Statut du compte mis à jour.", "user": updated_user}), 200
    except Exception as exc:
        if conn:
            conn.rollback()
        return jsonify({"error": f"Erreur statut utilisateur : {exc}"}), 500
    finally:
        if conn:
            conn.close()


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)