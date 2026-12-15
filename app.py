"""Flask application for a small college digital identity demonstration."""
import os
import re
import secrets
from io import BytesIO
from functools import wraps
from urllib.parse import urlparse

import qrcode
import zxingcpp
from dotenv import load_dotenv
from flask import Flask, abort, flash, jsonify, redirect, render_template, request, send_from_directory, session, url_for
from PIL import Image, UnidentifiedImageError
from werkzeug.security import check_password_hash

import blockchain
from database import get_db, init_db
from identity import calculate_identity_hash, validate_student

load_dotenv()
app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET_KEY") or secrets.token_hex(32)
app.config["DATABASE"] = os.getenv("DATABASE_PATH", "students.db")
app.config["QR_FOLDER"] = os.path.join(app.root_path, "static", "qr_codes")
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024
os.makedirs(app.config["QR_FOLDER"], exist_ok=True)
init_db(app.config["DATABASE"])


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("admin_logged_in"):
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)
    return wrapped


def ensure_qr_code(digital_id):
    """Create the public verification QR when an approved student needs it."""
    path = os.path.join(app.config["QR_FOLDER"], f"{digital_id}.png")
    if not os.path.isfile(path):
        base_url = os.getenv("PUBLIC_BASE_URL", request.url_root.rstrip("/"))
        qrcode.make(f"{base_url}{url_for('verify', digital_id=digital_id)}").save(path)
    return path


@app.get("/")
def index():
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        values = {key: request.form.get(key, "").strip() for key in (
            "full_name", "student_id", "college_name", "department", "course", "academic_year"
        )}
        problem = validate_student(values)
        if problem:
            flash(problem, "error")
            return render_template("register.html", values=values), 400

        import secrets
        digital_id = "DID-" + secrets.token_hex(6).upper()
        identity_hash = calculate_identity_hash(digital_id, values)
        try:
            with get_db(app.config["DATABASE"]) as db:
                db.execute("""INSERT INTO students
                    (digital_id, full_name, student_id, college_name, department, course,
                     academic_year, identity_hash, status)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending')""",
                    (digital_id, values["full_name"], values["student_id"], values["college_name"],
                     values["department"], values["course"], values["academic_year"], identity_hash))
        except Exception as exc:
            if "UNIQUE constraint failed: students.student_id" in str(exc):
                flash("That student ID is already registered.", "error")
                return render_template("register.html", values=values), 409
            raise
        ensure_qr_code(digital_id)
        flash(f"Registration received. Your Digital ID is {digital_id}; it is awaiting admin verification.", "success")
        return render_template("register.html", values={}, digital_id=digital_id,
                               qr_image_url=url_for("static", filename=f"qr_codes/{digital_id}.png"),
                               qr_download_url=url_for("download_qr", digital_id=digital_id))
    return render_template("register.html", values={})


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = os.getenv("ADMIN_USERNAME", "admin")
        password = os.getenv("ADMIN_PASSWORD", "")
        supplied = request.form.get("password", "")
        valid = (request.form.get("username", "") == username and password
                 and (check_password_hash(password, supplied) if password.startswith(("scrypt:", "pbkdf2:")) else supplied == password))
        if valid:
            session["admin_logged_in"] = True
            return redirect(url_for("dashboard"))
        flash("Invalid admin credentials.", "error")
    return render_template("admin_login.html")


@app.post("/admin/logout")
@admin_required
def admin_logout():
    session.clear()
    return redirect(url_for("index"))


@app.get("/admin")
@admin_required
def dashboard():
    with get_db(app.config["DATABASE"]) as db:
        students = db.execute("SELECT * FROM students ORDER BY created_at DESC").fetchall()
    return render_template("dashboard.html", students=students)


@app.post("/admin/<digital_id>/approve")
@admin_required
def approve(digital_id):
    with get_db(app.config["DATABASE"]) as db:
        student = db.execute("SELECT * FROM students WHERE digital_id = ?", (digital_id,)).fetchone()
        if not student:
            flash("Student record not found.", "error")
            return redirect(url_for("dashboard"))
        if student["status"] != "pending":
            flash("Only pending identities can be approved.", "error")
            return redirect(url_for("dashboard"))
        try:
            tx_hash = blockchain.register_identity(digital_id, student["identity_hash"])
        except Exception as exc:
            app.logger.exception("Blockchain registration failed")
            flash(f"Blockchain approval failed: {exc}", "error")
            return redirect(url_for("dashboard"))
        db.execute("UPDATE students SET status='verified', transaction_hash=? WHERE digital_id=?",
                   (tx_hash, digital_id))
    ensure_qr_code(digital_id)
    flash(f"Identity verified. Blockchain transaction: {tx_hash}", "success")
    return redirect(url_for("dashboard"))


@app.post("/admin/<digital_id>/reject")
@admin_required
def reject(digital_id):
    with get_db(app.config["DATABASE"]) as db:
        db.execute("UPDATE students SET status='rejected' WHERE digital_id=? AND status='pending'", (digital_id,))
    flash("Pending identity rejected.", "success")
    return redirect(url_for("dashboard"))


@app.post("/admin/<digital_id>/revoke")
@admin_required
def revoke(digital_id):
    with get_db(app.config["DATABASE"]) as db:
        student = db.execute("SELECT status FROM students WHERE digital_id=?", (digital_id,)).fetchone()
        if not student or student["status"] != "verified":
            flash("Only verified identities can be revoked.", "error")
            return redirect(url_for("dashboard"))
        try:
            tx_hash = blockchain.revoke_identity(digital_id)
        except Exception as exc:
            app.logger.exception("Blockchain revocation failed")
            flash(f"Blockchain revocation failed: {exc}", "error")
            return redirect(url_for("dashboard"))
        db.execute("UPDATE students SET status='revoked', transaction_hash=? WHERE digital_id=?", (tx_hash, digital_id))
    flash(f"Identity revoked. Blockchain transaction: {tx_hash}", "success")
    return redirect(url_for("dashboard"))


@app.get("/verify")
def verify_form():
    digital_id = request.args.get("digital_id", "").strip()
    if digital_id:
        return redirect(url_for("verify", digital_id=digital_id))
    return render_template("verify.html")


@app.get("/verify/<digital_id>")
def verify(digital_id):
    with get_db(app.config["DATABASE"]) as db:
        student = db.execute("SELECT * FROM students WHERE digital_id=?", (digital_id,)).fetchone()
    result = "INVALID"
    public_student = None
    if student:
        if student["status"] == "pending":
            result = "PENDING"
        elif student["status"] == "revoked":
            try:
                on_chain_hash, on_chain_revoked = blockchain.get_identity(digital_id)
                if on_chain_revoked and on_chain_hash == student["identity_hash"]:
                    result = "REVOKED"
            except Exception:
                app.logger.exception("Blockchain revocation check unavailable")
        elif student["status"] == "verified":
            try:
                on_chain_hash, on_chain_revoked = blockchain.get_identity(digital_id)
                values = {key: student[key] for key in (
                    "full_name", "student_id", "college_name", "department", "course", "academic_year"
                )}
                current_hash = calculate_identity_hash(digital_id, values)
                if not on_chain_revoked and on_chain_hash == student["identity_hash"] == current_hash:
                    result = "VERIFIED"
                    # Only publish limited, non-identifying credential context.
                    public_student = {"college_name": student["college_name"], "course": student["course"],
                                      "department": student["department"], "academic_year": student["academic_year"]}
                elif on_chain_revoked:
                    result = "REVOKED"
            except Exception:
                app.logger.exception("Blockchain verification unavailable")
                result = "INVALID"
    qr_image_url = url_for("static", filename=f"qr_codes/{digital_id}.png") if result == "VERIFIED" else None
    qr_download_url = url_for("download_qr", digital_id=digital_id) if result == "VERIFIED" else None
    if result == "VERIFIED":
        ensure_qr_code(digital_id)
    return render_template("verify.html", digital_id=digital_id, result=result, student=public_student,
                           qr_image_url=qr_image_url, qr_download_url=qr_download_url)


@app.post("/decode-qr")
def decode_qr_upload():
    """Decode one uploaded QR image in memory; accept only CampusID links/IDs."""
    upload = request.files.get("qr_image")
    if not upload or not upload.filename:
        return jsonify(error="Choose an image containing a CampusID QR code."), 400
    raw_image = upload.stream.read(app.config["MAX_CONTENT_LENGTH"] + 1)
    if len(raw_image) > app.config["MAX_CONTENT_LENGTH"]:
        return jsonify(error="Image is too large. Choose an image under 5 MB."), 413
    try:
        image = Image.open(BytesIO(raw_image))
        if image.width * image.height > 20_000_000:
            return jsonify(error="Image dimensions are too large to scan."), 400
        image.load()
        barcodes = zxingcpp.read_barcodes(image, formats=zxingcpp.BarcodeFormat.QRCode)
    except (Image.DecompressionBombError, UnidentifiedImageError, OSError, ValueError):
        return jsonify(error="That file is not a readable image. Choose a PNG or JPEG QR image."), 400
    for barcode in barcodes:
        value = barcode.text.strip()
        direct_id = re.fullmatch(r"DID-[A-F0-9]{12}", value, re.IGNORECASE)
        if direct_id:
            digital_id = direct_id.group(0).upper()
            return jsonify(digital_id=digital_id, verification_url=url_for("verify", digital_id=digital_id))
        path_match = re.fullmatch(r"/verify/(DID-[A-F0-9]{12})/?", urlparse(value).path, re.IGNORECASE)
        if path_match:
            digital_id = path_match.group(1).upper()
            return jsonify(digital_id=digital_id, verification_url=url_for("verify", digital_id=digital_id))
    return jsonify(error="No CampusID QR code was found in that image."), 400


@app.get("/qr/<digital_id>.png")
def download_qr(digital_id):
    with get_db(app.config["DATABASE"]) as db:
        student = db.execute("SELECT status FROM students WHERE digital_id=?", (digital_id,)).fetchone()
    if not student or student["status"] not in ("pending", "verified"):
        abort(404)
    ensure_qr_code(digital_id)
    return send_from_directory(app.config["QR_FOLDER"], f"{digital_id}.png", as_attachment=True)


if __name__ == "__main__":
    app.run(debug=os.getenv("FLASK_DEBUG", "false").lower() == "true")
