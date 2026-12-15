"""Run an end-to-end demonstration against the configured local Ganache chain.

This intentionally creates real local transactions. Run it only with Ganache
Quickstart and a local test account configured in .env.
"""
import os
import sys
import tempfile
import uuid
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv
from web3 import Web3

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
load_dotenv()
rpc_url = os.getenv("GANACHE_URL", "http://127.0.0.1:7545")
if urlparse(rpc_url).hostname not in {"localhost", "127.0.0.1", "::1"}:
    raise SystemExit("Refusing a live test against a non-local GANACHE_URL")
web3 = Web3(Web3.HTTPProvider(rpc_url, request_kwargs={"timeout": 5}))
if not web3.is_connected():
    raise SystemExit("Ganache is not reachable. Start its Quickstart workspace and retry.")
contract_address = os.getenv("CONTRACT_ADDRESS", "")
if not contract_address:
    raise SystemExit("Set CONTRACT_ADDRESS in .env after running python deploy.py")

import app as application
from database import get_db, init_db

artifact = ROOT / "artifacts" / "DigitalID.json"
if not artifact.exists():
    raise SystemExit("The contract ABI artifact is missing. Run python deploy.py")
import json
from io import BytesIO

contract_data = json.loads(artifact.read_text(encoding="utf-8"))
checksum_address = Web3.to_checksum_address(contract_address)
if Web3.to_checksum_address(contract_data["address"]) != checksum_address:
    raise SystemExit("CONTRACT_ADDRESS and the latest deployment artifact differ; run python deploy.py")
if not web3.eth.get_code(checksum_address):
    raise SystemExit("No contract code at CONTRACT_ADDRESS; run python deploy.py")
contract = web3.eth.contract(address=checksum_address, abi=contract_data["abi"])
with tempfile.TemporaryDirectory(prefix="campusid-e2e-") as temp:
    db_path = str(Path(temp) / "e2e.sqlite3")
    qr_path = str(Path(temp) / "qr")
    Path(qr_path).mkdir()
    init_db(db_path)
    application.app.config.update(TESTING=True, DATABASE=db_path, QR_FOLDER=qr_path)
    client = application.app.test_client()
    suffix = uuid.uuid4().hex[:8].upper()
    student_id = f"E2E-{suffix}"
    form = {
        "full_name": "Test Student", "student_id": student_id,
        "college_name": "Demo College", "department": "Computer Science",
        "course": "B.Tech", "academic_year": "2024-2028",
    }

    # Session protection, registration, duplicate handling, and pending status.
    unauthorized = client.post("/admin/DID-NOT-EXIST/approve")
    assert unauthorized.status_code == 302 and "/admin/login" in unauthorized.headers["Location"]
    response = client.post("/register", data=form)
    assert response.status_code == 200 and b"awaiting admin verification" in response.data
    duplicate = client.post("/register", data=form)
    assert duplicate.status_code == 409
    with get_db(db_path) as db:
        student = db.execute("SELECT * FROM students WHERE student_id=?", (student_id,)).fetchone()
    digital_id = student["digital_id"]
    assert student["status"] == "pending" and len(student["identity_hash"]) == 64
    assert b"PENDING" in client.get(f"/verify/{digital_id}").data

    # Sign in and mine a real contract registration transaction.
    login = client.post("/admin/login", data={
        "username": os.getenv("ADMIN_USERNAME", "admin"),
        "password": os.getenv("ADMIN_PASSWORD", ""),
    })
    assert login.status_code == 302, "Admin login failed; check ADMIN_USERNAME/ADMIN_PASSWORD in .env"
    approved = client.post(f"/admin/{digital_id}/approve", follow_redirects=True)
    assert b"Identity verified" in approved.data
    with get_db(db_path) as db:
        student = db.execute("SELECT * FROM students WHERE digital_id=?", (digital_id,)).fetchone()
    approval_tx = student["transaction_hash"]
    assert student["status"] == "verified" and approval_tx
    assert web3.eth.get_transaction_receipt(approval_tx).status == 1
    exists, on_chain_hash, revoked = contract.functions.getIdentity(digital_id).call()
    assert exists and not revoked and on_chain_hash.hex().removeprefix("0x") == student["identity_hash"]
    approval_receipt = web3.eth.get_transaction_receipt(approval_tx)
    registered_events = contract.events.IdentityRegistered().process_receipt(approval_receipt)
    assert len(registered_events) == 1
    assert registered_events[0]["args"]["digitalId"] == Web3.keccak(text=digital_id)
    assert contract.functions.identityExists(digital_id).call()

    # Contract-level duplicate and admin-wallet restrictions.
    admin_address = Web3.to_checksum_address(os.getenv("ADMIN_WALLET", ""))
    other_accounts = [a for a in web3.eth.accounts if a.lower() != admin_address.lower()]
    assert other_accounts, "Ganache did not expose a second account for access-control testing"
    other_address = other_accounts[0]
    try:
        contract.functions.registerIdentity(digital_id, bytes.fromhex(student["identity_hash"])).call(
            {"from": admin_address}
        )
    except Exception as exc:
        assert "already registered" in str(exc).lower()
    else:
        raise AssertionError("The contract allowed a duplicate Digital ID")
    try:
        contract.functions.registerIdentity(f"DID-UNAUTHORIZED-{suffix}", bytes(32)).call(
            {"from": other_address}
        )
    except Exception as exc:
        assert "only admin" in str(exc).lower()
    else:
        raise AssertionError("The contract allowed a non-admin registration")
    try:
        contract.functions.revokeIdentity(digital_id).call({"from": other_address})
    except Exception as exc:
        assert "only admin" in str(exc).lower()
    else:
        raise AssertionError("The contract allowed a non-admin revocation")
    qr = client.get(f"/qr/{digital_id}.png")
    assert qr.status_code == 200 and qr.data.startswith(b"\x89PNG\r\n\x1a\n")
    uploaded_qr = client.post("/decode-qr", data={
        "qr_image": (BytesIO(qr.data), "credential.png"),
    }, content_type="multipart/form-data")
    assert uploaded_qr.status_code == 200 and uploaded_qr.json["digital_id"] == digital_id
    assert uploaded_qr.json["verification_url"] == f"/verify/{digital_id}"
    qr.close()
    verified = client.get(f"/verify/{digital_id}")
    assert b"VERIFIED" in verified.data and b"Test Student" not in verified.data
    assert student_id.encode() not in verified.data

    # A changed database record must not verify against the original chain hash.
    with get_db(db_path) as db:
        db.execute("UPDATE students SET course='Changed course' WHERE digital_id=?", (digital_id,))
    assert b"INVALID" in client.get(f"/verify/{digital_id}").data
    with get_db(db_path) as db:
        db.execute("UPDATE students SET course=? WHERE digital_id=?", (form["course"], digital_id))

    # Revoke on-chain and check both mined receipt and public result.
    revoked_response = client.post(f"/admin/{digital_id}/revoke", follow_redirects=True)
    assert b"Identity revoked" in revoked_response.data
    with get_db(db_path) as db:
        student = db.execute("SELECT * FROM students WHERE digital_id=?", (digital_id,)).fetchone()
    revoke_tx = student["transaction_hash"]
    assert student["status"] == "revoked" and revoke_tx and revoke_tx != approval_tx
    assert web3.eth.get_transaction_receipt(revoke_tx).status == 1
    exists, _, revoked = contract.functions.getIdentity(digital_id).call()
    assert exists and revoked
    revoked_events = contract.events.IdentityRevoked().process_receipt(web3.eth.get_transaction_receipt(revoke_tx))
    assert len(revoked_events) == 1 and revoked_events[0]["args"]["digitalId"] == Web3.keccak(text=digital_id)
    assert b"REVOKED" in client.get(f"/verify/{digital_id}").data

    rejected_form = dict(form, student_id=f"REJ-{suffix}")
    rejected_response = client.post("/register", data=rejected_form)
    assert rejected_response.status_code == 200
    with get_db(db_path) as db:
        rejected_student = db.execute(
            "SELECT * FROM students WHERE student_id=?", (rejected_form["student_id"],)
        ).fetchone()
    reject_result = client.post(f"/admin/{rejected_student['digital_id']}/reject", follow_redirects=True)
    assert b"rejected" in reject_result.data.lower()
    assert b"INVALID" in client.get(f"/verify/{rejected_student['digital_id']}").data

    print("PASS: registration, duplicate handling, admin session, pending status")
    print("PASS: mined blockchain approval and stored SHA-256 hash")
    print("PASS: contract duplicate prevention, admin restriction, and registration/revocation events")
    print("PASS: QR download and privacy-preserving public verification")
    print("PASS: altered database record rejected")
    print("PASS: app rejection plus mined blockchain revocation and public REVOKED status")
    print(f"Approval transaction: {approval_tx}")
    print(f"Revocation transaction: {revoke_tx}")
