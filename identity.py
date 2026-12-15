"""Validation and canonical SHA-256 hashing for identity records."""
import hashlib
import json

FIELDS = ("full_name", "student_id", "college_name", "department", "course", "academic_year")


def validate_student(values):
    if any(not values.get(field, "").strip() for field in FIELDS):
        return "Please complete every field."
    if len(values["full_name"]) > 100 or len(values["student_id"]) > 50:
        return "Name or student ID is too long."
    if any(len(values[field]) > 120 for field in FIELDS[2:]):
        return "College, department, course, and year must be 120 characters or fewer."
    return None


def calculate_identity_hash(digital_id, values):
    payload = {"digital_id": digital_id, **{field: values[field].strip() for field in FIELDS}}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
