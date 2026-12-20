
import hashlib
import hmac
import re
import secrets
from pathlib import Path
from typing import Optional

from database import create_user, get_user_by_email

_ITERATIONS = 310_000

_PUBLIC_ROLES = {"student", "faculty"}


def validate_email(email: str) -> bool:
    """Allow lowercase Gmail addresses with letters and numbers only."""
    pattern = r"^[a-z0-9]+@gmail\.com$"
    return bool(re.fullmatch(pattern, email.strip()))


def _hash_password(password: str) -> str:
    """Generate a salted PBKDF2 password hash."""
    salt = secrets.token_bytes(16)

    password_hash = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        _ITERATIONS
    )

    # Store salt and hash together in the database.
    return f"{salt.hex()}:{password_hash.hex()}"


def _verify_password(password: str, stored_hash: str) -> bool:
    """Verify password using the stored salt and hash."""
    try:
        salt_hex, hash_hex = stored_hash.split(":", 1)

        salt = bytes.fromhex(salt_hex)
        expected_hash = bytes.fromhex(hash_hex)

        actual_hash = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt,
            _ITERATIONS
        )

        return hmac.compare_digest(actual_hash, expected_hash)

    except (ValueError, TypeError, AttributeError):
        return False


def register_user(
    name: str,
    email: str,
    password: str,
    role: str,
    department: str,
    db_path: Optional[Path] = None
):
    clean_name = name.strip()
    clean_email = email.strip()
    clean_role = role.strip().lower()
    clean_dept = (department or "").strip()

    if not clean_name or not clean_email or not clean_dept:
        return False, "Please complete all required fields.", None

    if not validate_email(clean_email):
        return (
            False,
            "Only lowercase Gmail addresses are allowed. Example: sachin123@gmail.com",
            None
        )

    if len(password) < 8:
        return False, "Password must contain at least 8 characters.", None

    if not re.search(r"[A-Z]", password):
        return False, "Password must contain at least one uppercase letter.", None

    if not re.search(r"[0-9]", password):
        return False, "Password must contain at least one number.", None

    if not re.search(r"[^A-Za-z0-9]", password):
        return False, "Password must contain at least one special character.", None

    if clean_role not in _PUBLIC_ROLES:
        return False, "Invalid registration role.", None

    try:
        existing_user = get_user_by_email(clean_email, db_path=db_path)

        if existing_user:
            return False, "An account with this email already exists.", None

        stored_hash = _hash_password(password)

        user_id = create_user(
            name=clean_name,
            email=clean_email,
            password_hash=stored_hash,
            role=clean_role,
            department=clean_dept,
            account_status="pending",
            is_active=1,
            db_path=db_path
        )

        return True, "Registration submitted successfully. Waiting for admin approval.", user_id

    except Exception as e:
        return False, f"Registration failed: {str(e)}", None


def authenticate_user(
    email: str,
    password: str,
    expected_role: Optional[str] = None,
    db_path: Optional[Path] = None
):
    clean_email = email.strip()

    if not clean_email or not password:
        return False, "Please enter your email and password.", None

    if not validate_email(clean_email):
        return False, "Enter your registered lowercase Gmail address.", None

    try:
        user = get_user_by_email(clean_email, db_path=db_path)

        if not user:
            return False, "Invalid email or password.", None

        stored_hash = user.get("password_hash")

        if not stored_hash or not _verify_password(password, stored_hash):
            return False, "Invalid email or password.", None

        if not user.get("is_active", 1):
            return False, "Your account is inactive. Contact administrator.", None

        account_status = str(user.get("account_status", "")).lower()

        if account_status != "approved":
            return False, "Your account is waiting for administrator approval.", None

        if expected_role and user.get("role") != expected_role:
            return False, "You are not authorized for this login.", None

        safe_user = {
            "id": user.get("id"),
            "name": user.get("name"),
            "email": user.get("email"),
            "role": user.get("role"),
            "department": user.get("department"),
            "is_active": user.get("is_active"),
            "account_status": account_status
        }

        return True, "Login successful.", safe_user

    except Exception as e:
        return False, f"Login failed: {str(e)}", None
