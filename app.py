"""Clean Community – Sanitation & Hygiene Portal.

Run this file after installing requirements to start the Flask development server.
The SQLite database and uploads folder are created automatically on first run.
"""

from __future__ import annotations

import os
import sqlite3
import uuid
from datetime import datetime
from functools import wraps
from pathlib import Path

from flask import (
    Flask,
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from dotenv import load_dotenv
from PIL import Image, UnidentifiedImageError
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename
from weather_service import WeatherService
from translations import TRANSLATIONS, translate


BASE_DIR = Path(__file__).resolve().parent
# Load local secrets before Flask and the weather service read environment settings.
load_dotenv(BASE_DIR / ".env")
DATABASE_PATH = BASE_DIR / "database.db"
UPLOAD_FOLDER = BASE_DIR / "static" / "uploads"
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}
ALLOWED_IMAGE_FORMATS = {"PNG", "JPEG", "WEBP"}
ISSUE_TYPES = (
    "Garbage Overflow",
    "Open Drainage",
    "Dirty Public Toilet",
    "Water Stagnation",
    "Drinking Water Issue",
    "Waste Dumping",
    "Others",
)
STATUSES = ("Pending", "In Progress", "Resolved")

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY", "change-this-demo-secret-before-deploying"),
    UPLOAD_FOLDER=str(UPLOAD_FOLDER),
    MAX_CONTENT_LENGTH=5 * 1024 * 1024,  # Keep uploads manageable for this portal.
    WEATHER_CITY=os.environ.get("WEATHER_CITY", "Bhimavaram,IN"),
)

# Keep all OpenWeatherMap requests and alert decisions in one reusable service.
weather_service = WeatherService(os.environ.get("OPENWEATHER_API_KEY"))
print("API KEY:", os.environ.get("OPENWEATHER_API_KEY"))
print("CITY:", os.environ.get("WEATHER_CITY"))


def get_db() -> sqlite3.Connection:
    """Open one SQLite connection per request and return rows as dictionaries."""
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(_error: Exception | None = None) -> None:
    """Close the request database connection when Flask finishes the request."""
    database = g.pop("db", None)
    if database is not None:
        database.close()


def init_db() -> None:
    """Create application tables and safely migrate existing portal databases."""
    UPLOAD_FOLDER.mkdir(parents=True, exist_ok=True)
    db = get_db()
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            full_name TEXT NOT NULL,
            mobile TEXT NOT NULL,
            village TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS complaints (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            issue_type TEXT NOT NULL,
            location TEXT NOT NULL,
            village TEXT NOT NULL,
            description TEXT NOT NULL,
            image TEXT,
            status TEXT NOT NULL DEFAULT 'Pending',
            created_at TEXT NOT NULL,
            admin_remarks TEXT,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS complaint_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            complaint_id INTEGER NOT NULL,
            event_type TEXT NOT NULL,
            status TEXT,
            message TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (complaint_id) REFERENCES complaints (id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            complaint_id INTEGER,
            message TEXT NOT NULL,
            notification_type TEXT NOT NULL DEFAULT 'update',
            is_read INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
            FOREIGN KEY (complaint_id) REFERENCES complaints (id) ON DELETE SET NULL
        );
        CREATE INDEX IF NOT EXISTS idx_notifications_user_read ON notifications (user_id, is_read, id DESC);
        CREATE INDEX IF NOT EXISTS idx_complaint_events_complaint ON complaint_events (complaint_id, id);
        """
    )
    migrate_db(db)
    db.commit()


def timestamp_now() -> str:
    """Return the consistent, human-friendly timestamp used across portal records."""
    return datetime.now().strftime("%d %b %Y, %I:%M %p")


def add_column_if_missing(db: sqlite3.Connection, table: str, column: str, definition: str) -> None:
    """Apply one idempotent ALTER TABLE migration without affecting stored records."""
    existing_columns = {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}
    if column not in existing_columns:
        db.execute(f"ALTER TABLE {table} ADD COLUMN {definition}")


def migrate_db(db: sqlite3.Connection) -> None:
    """Add approved profile and complaint fields to databases created before this release."""
    add_column_if_missing(db, "users", "created_at", "created_at TEXT")
    add_column_if_missing(db, "complaints", "admin_remarks", "admin_remarks TEXT")
    add_column_if_missing(db, "complaints", "updated_at", "updated_at TEXT")

    # Existing records predate these fields, so retain them and seed a safe initial timeline value.
    now = timestamp_now()
    db.execute("UPDATE users SET created_at = ? WHERE created_at IS NULL OR created_at = ''", (now,))
    db.execute(
        "UPDATE complaints SET updated_at = created_at WHERE updated_at IS NULL OR updated_at = ''"
    )
    db.execute(
        """INSERT INTO complaint_events (complaint_id, event_type, status, message, created_at)
           SELECT c.id, 'submitted', 'Pending', 'Complaint submitted', c.created_at
           FROM complaints c
           WHERE NOT EXISTS (SELECT 1 FROM complaint_events e WHERE e.complaint_id = c.id)"""
    )


with app.app_context():
    # Run safe migrations for direct Flask starts and WSGI imports alike.
    init_db()


def allowed_file(filename: str) -> bool:
    """Return True only for the image formats accepted by the complaint form."""
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def image_is_valid(image) -> bool:
    """Verify file content with Pillow so renamed non-images cannot be stored as uploads."""
    if not image or not image.filename or not allowed_file(image.filename):
        return False
    try:
        image.stream.seek(0)
        with Image.open(image.stream) as uploaded_image:
            uploaded_image.verify()
            is_allowed_format = uploaded_image.format in ALLOWED_IMAGE_FORMATS
        image.stream.seek(0)
        return is_allowed_format
    except (UnidentifiedImageError, OSError, ValueError):
        image.stream.seek(0)
        return False


def clean_form_text(value: str | None, max_length: int) -> str:
    """Remove control-style whitespace and cap user-supplied form text before storage."""
    return " ".join((value or "").split())[:max_length]


def current_user() -> sqlite3.Row | None:
    """Fetch the signed-in resident for templates and protected pages."""
    user_id = session.get("user_id")
    if not user_id:
        return None
    user = get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if user is None:
        # Remove stale browser sessions when their resident record no longer exists.
        session.pop("user_id", None)
    return user


def create_notification(user_id: int, complaint_id: int | None, message: str, notification_type: str = "update") -> None:
    """Queue a resident notification in the same transaction as its triggering action."""
    get_db().execute(
        """INSERT INTO notifications (user_id, complaint_id, message, notification_type, created_at)
           VALUES (?, ?, ?, ?, ?)""",
        (user_id, complaint_id, message, notification_type, timestamp_now()),
    )


def add_complaint_event(complaint_id: int, event_type: str, status: str | None, message: str) -> None:
    """Record the auditable, resident-visible history for a complaint."""
    get_db().execute(
        """INSERT INTO complaint_events (complaint_id, event_type, status, message, created_at)
           VALUES (?, ?, ?, ?, ?)""",
        (complaint_id, event_type, status, message, timestamp_now()),
    )


@app.context_processor
def inject_global_data() -> dict:
    """Make the current resident and current year available to every template."""
    user = current_user()
    unread_notifications = 0
    if user:
        unread_notifications = get_db().execute(
            "SELECT COUNT(*) FROM notifications WHERE user_id = ? AND is_read = 0", (user["id"],)
        ).fetchone()[0]
    language = session.get("language", "en")
    return {
        "current_user": user,
        "current_year": datetime.now().year,
        "language": language,
        "t": lambda text: translate(text, language),
        "translation_map": TRANSLATIONS.get(language, {}),
        "unread_notifications": unread_notifications,
    }


@app.route("/language/<language>")
def set_language(language: str):
    """Remember a supported interface language without affecting authentication state."""
    if language in {"en", "te"}:
        session["language"] = language
    return redirect(request.referrer or url_for("index"))


def login_required(view):
    """Require a resident session for user-only features."""
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        # Validate the stored id, not just its presence, before opening a protected page.
        if current_user() is None:
            flash("Please log in to continue.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped_view


def admin_required(view):
    """Require the separate administrator session for the admin area."""
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if not session.get("is_admin"):
            flash("Please log in as an administrator to continue.", "error")
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)

    return wrapped_view


@app.errorhandler(413)
def upload_too_large(_error):
    flash("Photo is too large. Please choose an image smaller than 5 MB.", "error")
    return redirect(request.referrer or url_for("report_issue"))


@app.route("/")
def index():
    # The public homepage uses the configurable community city from .env.
    weather = weather_service.get_current_weather(app.config["WEATHER_CITY"])
    db = get_db()
    public_stats = db.execute(
        """SELECT COUNT(*) AS total,
                  SUM(CASE WHEN status = 'Resolved' THEN 1 ELSE 0 END) AS resolved,
                  SUM(CASE WHEN status = 'Pending' THEN 1 ELSE 0 END) AS pending
           FROM complaints"""
    ).fetchone()
    category_data = db.execute(
        "SELECT issue_type AS label, COUNT(*) AS value FROM complaints GROUP BY issue_type ORDER BY value DESC"
    ).fetchall()
    monthly_data = db.execute(
        """SELECT substr(created_at, 4, 8) AS label, COUNT(*) AS value
           FROM complaints GROUP BY substr(created_at, 4, 8) ORDER BY id"""
    ).fetchall()
    return render_template(
        "index.html", weather=weather, public_stats=public_stats,
        category_data=category_data, monthly_data=monthly_data,
    )


@app.route("/register", methods=["GET", "POST"])
def register():
    if current_user():
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        mobile = request.form.get("mobile", "").strip()
        village = request.form.get("village", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not all((full_name, mobile, village, email, password, confirm_password)):
            flash("Please fill in every field.", "error")
        elif "@" not in email or "." not in email.rsplit("@", 1)[-1]:
            flash("Please enter a valid email address.", "error")
        elif len(mobile) < 10 or not mobile.replace("+", "").replace(" ", "").replace("-", "").isdigit():
            flash("Please enter a valid mobile number.", "error")
        elif len(password) < 6:
            flash("Password must be at least 6 characters long.", "error")
        elif password != confirm_password:
            flash("The passwords do not match.", "error")
        elif get_db().execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone():
            flash("An account with this email already exists. Please log in.", "error")
        else:
            db = get_db()
            db.execute(
                """INSERT INTO users (full_name, mobile, village, email, password_hash, created_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (full_name, mobile, village, email, generate_password_hash(password), timestamp_now()),
            )
            db.commit()
            flash("Your account has been created. Please log in.", "success")
            return redirect(url_for("login"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user():
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user = get_db().execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()

        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            flash(f"Welcome back, {user['full_name'].split()[0]}!", "success")
            return redirect(url_for("dashboard"))
        flash("Email or password is not correct. Please try again.", "error")

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out safely.", "success")
    return redirect(url_for("index"))


@app.route("/dashboard")
@login_required
def dashboard():
    db = get_db()
    user_id = session["user_id"]
    user = current_user()
    stats = db.execute(
        """SELECT COUNT(*) AS total,
                  SUM(CASE WHEN status = 'Pending' THEN 1 ELSE 0 END) AS pending,
                  SUM(CASE WHEN status = 'Resolved' THEN 1 ELSE 0 END) AS resolved
           FROM complaints WHERE user_id = ?""",
        (user_id,),
    ).fetchone()
    # A resident's saved village provides the most relevant location for their dashboard.
    weather = weather_service.get_current_weather(user["village"])
    return render_template("dashboard.html", stats=stats, weather=weather)


@app.route("/report", methods=["GET", "POST"])
@login_required
def report_issue():
    user = current_user()
    if request.method == "POST":
        location = clean_form_text(request.form.get("location"), 140)
        issue_type = clean_form_text(request.form.get("issue_type"), 80)
        description = clean_form_text(request.form.get("description"), 1200)
        image = request.files.get("image")

        if not all((location, issue_type, description)):
            flash("Please complete the location, issue type, and description.", "error")
        elif issue_type not in ISSUE_TYPES:
            flash("Please choose an issue type from the list.", "error")
        elif image and image.filename and not image_is_valid(image):
            flash("Please upload a valid PNG, JPG, JPEG, or WEBP image only.", "error")
        else:
            db = get_db()
            duplicate = db.execute(
                """SELECT id FROM complaints
                   WHERE user_id = ? AND issue_type = ? AND location = ? AND description = ?
                         AND status = 'Pending'
                   LIMIT 1""",
                (user["id"], issue_type, location, description),
            ).fetchone()
            if duplicate:
                flash("An identical pending complaint already exists. Please check My Complaints.", "error")
                return redirect(url_for("my_complaints"))

            image_name = None
            if image and image.filename:
                safe_name = secure_filename(image.filename)
                extension = safe_name.rsplit(".", 1)[1].lower()
                image_name = f"{uuid.uuid4().hex}.{extension}"
                image.save(UPLOAD_FOLDER / image_name)

            created_at = timestamp_now()
            db.execute(
                """INSERT INTO complaints
                   (user_id, issue_type, location, village, description, image, status, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, 'Pending', ?, ?)""",
                (
                    user["id"], issue_type, location, user["village"], description, image_name,
                    created_at, created_at,
                ),
            )
            complaint_id = db.execute("SELECT last_insert_rowid()").fetchone()[0]
            add_complaint_event(complaint_id, "submitted", "Pending", "Complaint submitted")
            create_notification(user["id"], complaint_id, f"Complaint #{complaint_id} was submitted successfully.", "submitted")
            db.commit()
            flash("Your complaint has been submitted. Thank you for helping keep the village clean!", "success")
            return redirect(url_for("my_complaints"))

    return render_template("report_issue.html", issue_types=ISSUE_TYPES, user=user)


@app.route("/complaints")
@login_required
def my_complaints():
    complaints = get_db().execute(
        "SELECT * FROM complaints WHERE user_id = ? ORDER BY id DESC", (session["user_id"],)
    ).fetchall()
    return render_template("my_complaints.html", complaints=complaints)


@app.route("/notifications")
@login_required
def notifications():
    """Display the resident notification inbox and clear its unread badge."""
    db = get_db()
    user_id = session["user_id"]
    notices = db.execute(
        "SELECT * FROM notifications WHERE user_id = ? ORDER BY id DESC", (user_id,)
    ).fetchall()
    db.execute("UPDATE notifications SET is_read = 1 WHERE user_id = ? AND is_read = 0", (user_id,))
    db.commit()
    return render_template("notifications.html", notifications=notices)


@app.route("/notifications/<int:notification_id>/open")
@login_required
def open_notification(notification_id: int):
    """Open the related complaint after safely marking a single notice as read."""
    db = get_db()
    notification = db.execute(
        "SELECT * FROM notifications WHERE id = ? AND user_id = ?", (notification_id, session["user_id"])
    ).fetchone()
    if not notification:
        abort(404)
    db.execute("UPDATE notifications SET is_read = 1 WHERE id = ?", (notification_id,))
    db.commit()
    if notification["complaint_id"]:
        complaint = db.execute(
            "SELECT id FROM complaints WHERE id = ? AND user_id = ?",
            (notification["complaint_id"], session["user_id"]),
        ).fetchone()
        if complaint:
            return redirect(url_for("complaint_detail", complaint_id=complaint["id"]))
    flash("This complaint is no longer available.", "error")
    return redirect(url_for("my_complaints"))


@app.route("/complaints/<int:complaint_id>")
@login_required
def complaint_detail(complaint_id: int):
    """Show one resident-owned complaint with its current progress and remarks."""
    complaint = get_db().execute(
        "SELECT * FROM complaints WHERE id = ? AND user_id = ?", (complaint_id, session["user_id"])
    ).fetchone()
    if not complaint:
        abort(404)
    events = get_db().execute(
        "SELECT * FROM complaint_events WHERE complaint_id = ? ORDER BY id", (complaint_id,)
    ).fetchall()
    return render_template("complaint_detail.html", complaint=complaint, events=events)


@app.route("/complaints/<int:complaint_id>/edit", methods=["GET", "POST"])
@login_required
def edit_complaint(complaint_id: int):
    """Allow residents to correct their own reports while they are still pending."""
    db = get_db()
    complaint = db.execute(
        "SELECT * FROM complaints WHERE id = ? AND user_id = ?", (complaint_id, session["user_id"])
    ).fetchone()
    if not complaint:
        abort(404)
    if complaint["status"] != "Pending":
        flash("Only pending complaints can be edited.", "error")
        return redirect(url_for("complaint_detail", complaint_id=complaint_id))

    if request.method == "POST":
        location = clean_form_text(request.form.get("location"), 140)
        issue_type = clean_form_text(request.form.get("issue_type"), 80)
        description = clean_form_text(request.form.get("description"), 1200)
        if not all((location, issue_type, description)):
            flash("Please complete the location, issue type, and description.", "error")
        elif issue_type not in ISSUE_TYPES:
            flash("Please choose an issue type from the list.", "error")
        else:
            db.execute(
                """UPDATE complaints
                   SET issue_type = ?, location = ?, description = ?, updated_at = ?
                   WHERE id = ? AND user_id = ?""",
                (issue_type, location, description, timestamp_now(), complaint_id, session["user_id"]),
            )
            db.commit()
            flash("Your pending complaint has been updated.", "success")
            return redirect(url_for("complaint_detail", complaint_id=complaint_id))

    return render_template("complaint_edit.html", complaint=complaint, issue_types=ISSUE_TYPES)


@app.route("/complaints/<int:complaint_id>/delete", methods=["POST"])
@login_required
def delete_my_complaint(complaint_id: int):
    """Delete only the resident's own pending complaint and its attached file, if any."""
    db = get_db()
    complaint = db.execute(
        "SELECT image, status, issue_type FROM complaints WHERE id = ? AND user_id = ?",
        (complaint_id, session["user_id"]),
    ).fetchone()
    if not complaint:
        abort(404)
    if complaint["status"] != "Pending":
        flash("Only pending complaints can be deleted.", "error")
        return redirect(url_for("complaint_detail", complaint_id=complaint_id))

    if complaint["image"]:
        image_path = UPLOAD_FOLDER / complaint["image"]
        if image_path.is_file():
            image_path.unlink()
    create_notification(session["user_id"], None, f"Complaint #{complaint_id} was deleted.", "deleted")
    db.execute("DELETE FROM complaints WHERE id = ? AND user_id = ?", (complaint_id, session["user_id"]))
    db.commit()
    flash("Your pending complaint has been deleted.", "success")
    return redirect(url_for("my_complaints"))


@app.route("/awareness")
@login_required
def awareness():
    return render_template("awareness.html")


@app.route("/emergency")
@login_required
def emergency():
    return render_template("emergency.html")


@app.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    user = current_user()
    if request.method == "POST":
        full_name = clean_form_text(request.form.get("full_name"), 100)
        mobile = clean_form_text(request.form.get("mobile"), 25)
        village = clean_form_text(request.form.get("village"), 100)
        email = request.form.get("email", "").strip().lower()

        existing = get_db().execute(
            "SELECT id FROM users WHERE email = ? AND id != ?", (email, user["id"])
        ).fetchone()
        if not all((full_name, mobile, village, email)):
            flash("Please fill in every field.", "error")
        elif "@" not in email or "." not in email.rsplit("@", 1)[-1]:
            flash("Please enter a valid email address.", "error")
        elif len(mobile) < 10:
            flash("Please enter a valid mobile number.", "error")
        elif existing:
            flash("This email address is already used by another account.", "error")
        else:
            db = get_db()
            db.execute(
                "UPDATE users SET full_name = ?, mobile = ?, village = ?, email = ? WHERE id = ?",
                (full_name, mobile, village, email, user["id"]),
            )
            db.commit()
            flash("Your profile has been updated.", "success")
            return redirect(url_for("profile"))

    profile_stats = get_db().execute(
        """SELECT COUNT(*) AS total,
                  SUM(CASE WHEN status = 'Resolved' THEN 1 ELSE 0 END) AS resolved,
                  SUM(CASE WHEN status = 'Pending' THEN 1 ELSE 0 END) AS pending
           FROM complaints WHERE user_id = ?""", (user["id"],)
    ).fetchone()
    return render_template("profile.html", user=current_user(), profile_stats=profile_stats)


def admin_credentials_are_valid(email: str, password: str) -> bool:
    """Check environment-configurable credentials for the prototype admin account."""
    admin_email = os.environ.get("ADMIN_EMAIL", "admin@cleancommunity.local").lower()
    admin_password = os.environ.get("ADMIN_PASSWORD", "admin123")
    return email.lower() == admin_email and password == admin_password


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if session.get("is_admin"):
        return redirect(url_for("admin_dashboard"))
    if request.method == "POST":
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        if admin_credentials_are_valid(email, password):
            session.clear()
            session["is_admin"] = True
            flash("Administrator login successful.", "success")
            return redirect(url_for("admin_dashboard"))
        flash("Administrator email or password is not correct.", "error")
    return render_template("admin_login.html")


@app.route("/admin/logout")
def admin_logout():
    session.clear()
    flash("Administrator has been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/admin")
@admin_required
def admin_dashboard():
    db = get_db()
    stats = db.execute(
        """SELECT
             (SELECT COUNT(*) FROM users) AS users,
             (SELECT COUNT(*) FROM complaints) AS complaints,
             (SELECT COUNT(*) FROM complaints WHERE status = 'Pending') AS pending,
             (SELECT COUNT(*) FROM complaints WHERE status = 'Resolved') AS resolved"""
    ).fetchone()
    recent_complaints = db.execute(
        """SELECT complaints.*, users.full_name
           FROM complaints JOIN users ON complaints.user_id = users.id
           ORDER BY complaints.id DESC LIMIT 5"""
    ).fetchall()
    return render_template("admin_dashboard.html", stats=stats, recent_complaints=recent_complaints)


@app.route("/admin/complaints")
@admin_required
def admin_complaints():
    search = request.args.get("search", "").strip()
    status = request.args.get("status", "").strip()
    query = """SELECT complaints.*, users.full_name, users.mobile
               FROM complaints JOIN users ON complaints.user_id = users.id WHERE 1 = 1"""
    values: list[str] = []
    if search:
        query += " AND (complaints.id LIKE ? OR complaints.issue_type LIKE ? OR complaints.location LIKE ? OR users.full_name LIKE ?)"
        term = f"%{search}%"
        values.extend((term, term, term, term))
    if status in STATUSES:
        query += " AND complaints.status = ?"
        values.append(status)
    query += " ORDER BY complaints.id DESC"
    complaints = get_db().execute(query, values).fetchall()
    return render_template(
        "admin_complaints.html", complaints=complaints, statuses=STATUSES, search=search, selected_status=status
    )


@app.route("/admin/complaints/<int:complaint_id>/status", methods=["POST"])
@admin_required
def update_complaint_status(complaint_id: int):
    status = clean_form_text(request.form.get("status"), 30)
    admin_remarks = clean_form_text(request.form.get("admin_remarks"), 1000)
    if status not in STATUSES:
        flash("Please choose a valid complaint status.", "error")
    else:
        db = get_db()
        complaint = db.execute(
            "SELECT user_id, status FROM complaints WHERE id = ?", (complaint_id,)
        ).fetchone()
        if not complaint:
            abort(404)
        db.execute(
            """UPDATE complaints
               SET status = ?, admin_remarks = ?, updated_at = ?
               WHERE id = ?""",
            (status, admin_remarks, timestamp_now(), complaint_id),
        )
        if complaint["status"] != status:
            add_complaint_event(complaint_id, "status", status, f"Status changed to {status}")
            create_notification(
                complaint["user_id"], complaint_id, f"Complaint #{complaint_id} status changed to {status}.", "status"
            )
            if status == "Resolved":
                create_notification(
                    complaint["user_id"], complaint_id, f"Complaint #{complaint_id} has been resolved.", "resolved"
                )
        db.commit()
        flash(f"Complaint #{complaint_id} status updated to {status}.", "success")
    return redirect(url_for("admin_complaints", **request.args))


@app.route("/admin/complaints/<int:complaint_id>/delete", methods=["POST"])
@admin_required
def delete_complaint(complaint_id: int):
    db = get_db()
    complaint = db.execute("SELECT image, user_id FROM complaints WHERE id = ?", (complaint_id,)).fetchone()
    if not complaint:
        abort(404)
    # Remove the associated stored image too, when one was uploaded.
    if complaint["image"]:
        image_path = UPLOAD_FOLDER / complaint["image"]
        if image_path.is_file():
            image_path.unlink()
    create_notification(complaint["user_id"], None, f"Complaint #{complaint_id} was deleted by an administrator.", "deleted")
    db.execute("DELETE FROM complaints WHERE id = ?", (complaint_id,))
    db.commit()
    flash(f"Complaint #{complaint_id} has been deleted.", "success")
    return redirect(url_for("admin_complaints"))


if __name__ == "__main__":
    app.run(debug=True)
