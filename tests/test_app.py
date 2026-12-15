"""Route-level tests use a mocked chain so they run without a Ganache process."""
import os
import tempfile
import unittest
from io import BytesIO
from unittest.mock import patch

os.environ["ADMIN_USERNAME"] = "test-admin"
os.environ["ADMIN_PASSWORD"] = "test-password"
os.environ["FLASK_SECRET_KEY"] = "test-only-secret"

import app as application
from database import get_db, init_db
import qrcode


class DigitalIDAppTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "test.sqlite3")
        init_db(self.db_path)
        application.app.config.update(TESTING=True, DATABASE=self.db_path,
                                      QR_FOLDER=os.path.join(self.temp_dir.name, "qr"))
        os.makedirs(application.app.config["QR_FOLDER"])
        self.client = application.app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    def register(self, student_id="STU-001"):
        return self.client.post("/register", data={
            "full_name": "Sample Student", "student_id": student_id,
            "college_name": "Example College", "department": "Computer Science",
            "course": "B.Tech", "academic_year": "2024-2028",
        })

    def login(self):
        return self.client.post("/admin/login", data={
            "username": "test-admin", "password": "test-password",
        }, follow_redirects=True)

    def get_student(self, student_id="STU-001"):
        with get_db(self.db_path) as db:
            return db.execute("SELECT * FROM students WHERE student_id=?", (student_id,)).fetchone()

    def test_registration_hash_duplicate_validation_and_pending(self):
        response = self.register()
        self.assertEqual(response.status_code, 200)
        student = self.get_student()
        self.assertTrue(student["digital_id"].startswith("DID-"))
        self.assertEqual(len(student["identity_hash"]), 64)
        self.assertEqual(student["status"], "pending")
        self.assertIn(b"awaiting admin verification", response.data)
        self.assertIn(b"YOUR DIGITAL ID QR", response.data)
        self.assertIn(b"Download your QR code", response.data)
        qr = self.client.get(f"/qr/{student['digital_id']}.png")
        self.assertEqual(qr.status_code, 200)
        self.assertEqual(qr.mimetype, "image/png")
        qr.close()
        self.assertEqual(self.register().status_code, 409)
        self.assertEqual(self.client.post("/register", data={"full_name": ""}).status_code, 400)

    def test_public_verification_offers_qr_image_upload(self):
        response = self.client.get("/verify")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Upload QR image", response.data)
        self.assertIn(b'id="qr-upload"', response.data)
        self.assertIn(b'accept="image/*"', response.data)

    def test_uploaded_qr_decodes_for_firefox_and_returns_local_verification_path(self):
        digital_id = "DID-A1B2C3D4E5F6"
        image = BytesIO()
        qrcode.make(f"http://localhost:5000/verify/{digital_id}").save(image, format="PNG")
        response = self.client.post("/decode-qr", data={
            "qr_image": (BytesIO(image.getvalue()), "credential.png"),
        }, content_type="multipart/form-data")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["digital_id"], digital_id)
        self.assertEqual(response.json["verification_url"], f"/verify/{digital_id}")

    def test_uploaded_non_image_is_rejected(self):
        response = self.client.post("/decode-qr", data={
            "qr_image": (BytesIO(b"not an image"), "fake.png"),
        }, content_type="multipart/form-data")
        self.assertEqual(response.status_code, 400)

    def test_admin_authentication_and_only_admin_routes(self):
        self.register()
        student = self.get_student()
        self.assertEqual(self.client.post(f"/admin/{student['digital_id']}/reject").status_code, 302)
        bad_login = self.client.post("/admin/login", data={
            "username": "test-admin", "password": "wrong",
        })
        self.assertEqual(bad_login.status_code, 200)
        self.assertIn(b"Invalid admin credentials", bad_login.data)
        self.login()
        response = self.client.get("/admin")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Sample Student", response.data)
        self.assertNotIn(b"Download QR", response.data)

    @patch("app.blockchain.register_identity", return_value="0xabc123")
    @patch("app.blockchain.get_identity")
    def test_approval_transaction_qr_and_successful_verification(self, get_identity, register_identity):
        self.register()
        self.login()
        student = self.get_student()
        response = self.client.post(f"/admin/{student['digital_id']}/approve", follow_redirects=True)
        register_identity.assert_called_once_with(student["digital_id"], student["identity_hash"])
        self.assertIn(b"0xabc123", response.data)
        student = self.get_student()
        self.assertEqual(student["status"], "verified")
        get_identity.return_value = (student["identity_hash"], False)
        qr_page = self.client.get(f"/verify/{student['digital_id']}")
        self.assertIn(b"YOUR CREDENTIAL QR", qr_page.data)
        self.assertIn(b"Download your QR code", qr_page.data)
        self.assertIn(f"/static/qr_codes/{student['digital_id']}.png".encode(), qr_page.data)
        qr = self.client.get(f"/qr/{student['digital_id']}.png")
        self.assertEqual(qr.status_code, 200)
        self.assertEqual(qr.mimetype, "image/png")
        qr.close()
        verified = self.client.get(f"/verify/{student['digital_id']}")
        self.assertIn(b"VERIFIED", verified.data)
        self.assertIn(b"Example College", verified.data)
        self.assertNotIn(b"Sample Student", verified.data)
        self.assertNotIn(b"STU-001", verified.data)

    def test_qr_download_is_available_while_pending_and_denies_unknown_ids(self):
        self.register()
        student = self.get_student()
        pending_qr = self.client.get(f"/qr/{student['digital_id']}.png")
        self.assertEqual(pending_qr.status_code, 200)
        pending_qr.close()
        self.assertEqual(self.client.get("/qr/DID-000000000000.png").status_code, 404)

    @patch("app.blockchain.register_identity", return_value="0xf00")
    @patch("app.blockchain.get_identity")
    def test_tampered_record_detected_and_pending_and_unknown_results(self, get_identity, _):
        self.register()
        student = self.get_student()
        self.assertIn(b"PENDING", self.client.get(f"/verify/{student['digital_id']}").data)
        self.assertIn(b"INVALID", self.client.get("/verify/DID-DOES-NOT-EXIST").data)
        self.login()
        self.client.post(f"/admin/{student['digital_id']}/approve")
        with get_db(self.db_path) as db:
            db.execute("UPDATE students SET course='Altered course' WHERE digital_id=?", (student["digital_id"],))
        get_identity.return_value = (student["identity_hash"], False)
        response = self.client.get(f"/verify/{student['digital_id']}")
        self.assertIn(b"INVALID", response.data)
        self.assertNotIn(b"Altered course", response.data)

    @patch("app.blockchain.register_identity", return_value="0xabc")
    @patch("app.blockchain.revoke_identity", return_value="0xdef456")
    @patch("app.blockchain.get_identity")
    def test_reject_revoke_and_chain_revocation(self, get_identity, revoke_identity, _):
        self.register("STU-REJECT")
        rejected = self.get_student("STU-REJECT")
        self.login()
        self.client.post(f"/admin/{rejected['digital_id']}/reject")
        self.assertEqual(self.get_student("STU-REJECT")["status"], "rejected")
        self.register("STU-REVOKE")
        student = self.get_student("STU-REVOKE")
        self.client.post(f"/admin/{student['digital_id']}/approve")
        response = self.client.post(f"/admin/{student['digital_id']}/revoke", follow_redirects=True)
        revoke_identity.assert_called_once_with(student["digital_id"])
        self.assertIn(b"0xdef456", response.data)
        self.assertEqual(self.get_student("STU-REVOKE")["status"], "revoked")
        get_identity.return_value = (student["identity_hash"], True)
        self.assertIn(b"REVOKED", self.client.get(f"/verify/{student['digital_id']}").data)

    @patch("app.blockchain.register_identity", side_effect=RuntimeError("Ganache offline"))
    def test_failed_chain_transaction_does_not_approve(self, _):
        self.register()
        self.login()
        student = self.get_student()
        with self.assertLogs(application.app.logger, level="ERROR"):
            response = self.client.post(f"/admin/{student['digital_id']}/approve", follow_redirects=True)
        self.assertIn(b"Blockchain approval failed", response.data)
        self.assertEqual(self.get_student()["status"], "pending")


if __name__ == "__main__":
    unittest.main()
