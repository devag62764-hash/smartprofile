from flask import Flask, render_template, request, redirect, session, url_for, flash
import sqlite3
import os
import uuid
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename

app = Flask(__name__)

app.secret_key = os.environ.get(
    "SECRET_KEY",
    "change-this-secret-key-before-deployment"
)

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

DATABASE_DIR = os.path.join(BASE_DIR, "database")
DATABASE = os.path.join(DATABASE_DIR, "lost_found.db")

UPLOAD_FOLDER = os.path.join(BASE_DIR, "static", "uploads")

ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}

app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024

os.makedirs(DATABASE_DIR, exist_ok=True)
os.makedirs(UPLOAD_FOLDER, exist_ok=True)


def get_db_connection():
    conn = sqlite3.connect(DATABASE, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def create_database():

    print("Initializing Find It Database...")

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

        user_cols = {
            row["name"]
            for row in conn.execute(
                "PRAGMA table_info(users)"
            ).fetchall()
        }

        if "is_admin" not in user_cols:
            conn.execute("""
                ALTER TABLE users
                ADD COLUMN is_admin INTEGER NOT NULL DEFAULT 0
            """)

        if "created_at" not in user_cols:
            conn.execute("""
                ALTER TABLE users
                ADD COLUMN created_at TIMESTAMP
            """)

        item_cols = {
            row["name"]
            for row in conn.execute(
                "PRAGMA table_info(items)"
            ).fetchall()
        }

        for name, definition in [
            ("image", "TEXT"),
            ("contact", "TEXT"),
            ("created_at", "TIMESTAMP")
        ]:

            if name not in item_cols:
                conn.execute(
                    f"ALTER TABLE items ADD COLUMN {name} {definition}"
                )

    print("Database initialized successfully!")
    print("Database location:", DATABASE)


create_database()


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

    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS
    )


@app.route("/")
def home():

    with get_db_connection() as conn:
        items = conn.execute(
            "SELECT * FROM items ORDER BY id DESC LIMIT 6"
        ).fetchall()

    return render_template("index.html", items=items)


@app.route("/signup", methods=["GET", "POST"])
def signup():

    if request.method == "POST":

        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not username or not email or len(password) < 6:

            flash(
                "Enter all details. Password must be at least 6 characters.",
                "error"
            )

            return render_template("signup.html")

        try:

            with get_db_connection() as conn:

                conn.execute(
                    """
                    INSERT INTO users (username, email, password)
                    VALUES (?, ?, ?)
                    """,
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

            user = conn.execute(
                "SELECT * FROM users WHERE email = ?",
                (email,)
            ).fetchone()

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
            """
            SELECT * FROM items
            WHERE user_email = ?
            ORDER BY id DESC
            """,
            (session["email"],)
        ).fetchall()

    return render_template("dashboard.html", items=items)


def save_item(status):

    item_name = request.form.get("item_name", "").strip()
    description = request.form.get("description", "").strip()
    location = request.form.get("location", "").strip()
    date = request.form.get("date", "")
    contact = request.form.get("contact","").strip()
