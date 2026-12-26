from flask import Flask, render_template, request, redirect, session, url_for, flash
import sqlite3
import os
import uuid
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-secret-key-before-deployment")

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE = os.path.join(BASE_DIR, "database", "lost_found.db")
UPLOAD_FOLDER = os.path.join(BASE_DIR, "static", "uploads")
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024  # 5 MB

def get_db_connection():
    os.makedirs(os.path.dirname(DATABASE), exist_ok=True)
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn

def create_database():
    with get_db_connection() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL,
                email TEXT UNIQUE NOT NULL,
                password TEXT NOT NULL,
                is_admin INTEGER NOT NULL DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                item_name TEXT NOT NULL,
                description TEXT,
                location TEXT,
                status TEXT NOT NULL CHECK(status IN ('Lost', 'Found')),
                date TEXT,
                user_email TEXT NOT NULL,
                image TEXT,
                contact TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(user_email) REFERENCES users(email)
            )
        """)
        # Safe migrations for databases created by earlier project versions.
        user_cols = {row["name"] for row in conn.execute("PRAGMA table_info(users)").fetchall()}
        if "is_admin" not in user_cols:
            conn.execute("ALTER TABLE users ADD COLUMN is_admin INTEGER NOT NULL DEFAULT 0")
            user_cols = {row["name"] for row in conn.execute("PRAGMA table_info(users)")}

        if "created_at" not in user_cols:
            conn.execute("ALTER TABLE users ADD COLUMN created_at TIMESTAMP")
        item_cols = {row["name"] for row in conn.execute("PRAGMA table_info(items)").fetchall()}
        for name, definition in [
            ("image", "TEXT"),
            ("contact", "TEXT"),
            ("created_at", "TIMESTAMP"),
        ]:
            if name not in item_cols:
                conn.execute(f"ALTER TABLE items ADD COLUMN {name} {definition}")

def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "email" not in session:
            flash("Please log in to continue.", "warning")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped

def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "email" not in session:
            return redirect(url_for("login"))
        if not session.get("is_admin"):
            flash("Admin access is required.", "error")
            return redirect(url_for("dashboard"))
        return view(*args, **kwargs)
    return wrapped

def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS

@app.route("/")
def home():
    with get_db_connection() as conn:
        items = conn.execute("SELECT * FROM items ORDER BY id DESC LIMIT 6").fetchall()
    return render_template("index.html", items=items)

@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        if not username or not email or len(password) < 6:
            flash("Enter all details. Password must be at least 6 characters.", "error")
            return render_template("signup.html")
        try:
            with get_db_connection() as conn:
                conn.execute(
                    "INSERT INTO users (username, email, password) VALUES (?, ?, ?)",
                    (username, email, generate_password_hash(password))
                )
            flash("Account created. Please log in.", "success")
            return redirect(url_for("login"))
        except sqlite3.IntegrityError:
            flash("Email already registered. Please log in.", "warning")
    return render_template("signup.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        with get_db_connection() as conn:
            user = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if user and check_password_hash(user["password"], password):
            session.clear()
            session["username"] = user["username"]
            session["email"] = user["email"]
            session["is_admin"] = bool(user["is_admin"])
            flash("Welcome back!", "success")
            return redirect(url_for("dashboard"))
        flash("Invalid email or password.", "error")
    return render_template("login.html")

@app.route("/dashboard")
@login_required
def dashboard():
    with get_db_connection() as conn:
        items = conn.execute(
            "SELECT * FROM items WHERE user_email = ? ORDER BY id DESC",
            (session["email"],)
        ).fetchall()
    return render_template("dashboard.html", items=items)

def save_item(status):
    item_name = request.form.get("item_name", "").strip()
    description = request.form.get("description", "").strip()
    location = request.form.get("location", "").strip()
    date = request.form.get("date", "")
    contact = request.form.get("contact", "").strip()
    image_name = None
    image = request.files.get("image")
    if image and image.filename:
        if not allowed_file(image.filename):
            flash("Please upload a JPG, JPEG, PNG or WEBP image.", "error")
            return None
        ext = secure_filename(image.filename).rsplit(".", 1)[1].lower()
        image_name = f"{uuid.uuid4().hex}.{ext}"
        image.save(os.path.join(app.config["UPLOAD_FOLDER"], image_name))
    if not item_name or not location or not date:
        flash("Please fill in item name, location and date.", "error")
        return None
    with get_db_connection() as conn:
        conn.execute("""
            INSERT INTO items (item_name, description, location, status, date, user_email, image, contact)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (item_name, description, location, status, date, session["email"], image_name, contact))
    return True

@app.route("/report-lost", methods=["GET", "POST"])
@login_required
def report_lost():
    if request.method == "POST":
        if save_item("Lost"):
            flash("Your lost item report has been submitted.", "success")
            return redirect(url_for("dashboard"))
    return render_template("report_item.html", status="Lost")

@app.route("/report-found", methods=["GET", "POST"])
@login_required
def report_found():
    if request.method == "POST":
        if save_item("Found"):
            flash("Your found item report has been submitted.", "success")
            return redirect(url_for("dashboard"))
    return render_template("report_item.html", status="Found")

@app.route("/search")
def search():
    query = request.args.get("item", "").strip()
    status = request.args.get("status", "").strip()
    sql = "SELECT * FROM items WHERE (item_name LIKE ? OR description LIKE ? OR location LIKE ?)"
    params = [f"%{query}%", f"%{query}%", f"%{query}%"]
    if status in ("Lost", "Found"):
        sql += " AND status = ?"
        params.append(status)
    sql += " ORDER BY id DESC"
    with get_db_connection() as conn:
        items = conn.execute(sql, params).fetchall()
    return render_template("search.html", items=items, query=query, status=status)

@app.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        if username:
            with get_db_connection() as conn:
                conn.execute("UPDATE users SET username = ? WHERE email = ?", (username, session["email"]))
            session["username"] = username
            flash("Profile updated.", "success")
            return redirect(url_for("profile"))
    with get_db_connection() as conn:
        user = conn.execute("SELECT username, email, created_at FROM users WHERE email = ?", (session["email"],)).fetchone()
    return render_template("profile.html", user=user)

@app.route("/admin")
@admin_required
def admin():
    with get_db_connection() as conn:
        users = conn.execute("SELECT id, username, email, is_admin, created_at FROM users ORDER BY id DESC").fetchall()
        items = conn.execute("SELECT * FROM items ORDER BY id DESC").fetchall()
    return render_template("admin.html", users=users, items=items)

@app.route("/admin/make-admin", methods=["POST"])
@admin_required
def make_admin():
    email = request.form.get("email", "").strip().lower()
    with get_db_connection() as conn:
        conn.execute("UPDATE users SET is_admin = 1 WHERE email = ?", (email,))
    flash("Admin role updated for that account.", "success")
    return redirect(url_for("admin"))

@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("login"))

@app.errorhandler(413)
def too_large(_error):
    flash("Image is too large. Maximum size is 5 MB.", "error")
    return redirect(request.referrer or url_for("home"))

if __name__ == "__main__":
    os.makedirs(UPLOAD_FOLDER, exist_ok=True)
    create_database()
    app.run(debug=True)
