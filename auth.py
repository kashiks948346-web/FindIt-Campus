
import hashlib
import hmac
import secrets
from pathlib import Path
from typing import Any, Optional

from database import create_user, get_user_by_email

_ITERATIONS = 310_000

_PUBLIC_ROLES = {"student", "faculty"}
_ALL_ROLES = {"student", "faculty", "admin"}


# --------------------------------------------------
# PASSWORD VALIDATION
# --------------------------------------------------

def validate_password(password: str) -> tuple[bool, str]:
    """Validate password requirements."""

    if len(password) < 8:
        return False, "Password must contain at least 8 characters."

    if not any(char.isupper() for char in password):
        return False, "Password must contain at least one capital letter."

    if not any(char.isdigit() for char in password):
        return False, "Password must contain at least one number."

    if not any(
        not char.isalnum() and not char.isspace()
        for char in password
    ):
        return False, "Password must contain at least one special character."

    return True, "Password is valid."


# --------------------------------------------------
# PASSWORD HASHING
# --------------------------------------------------

def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)

    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        _ITERATIONS
    )

    return (
        f"pbkdf2_sha256${_ITERATIONS}"
        f"${salt.hex()}${digest.hex()}"
    )


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        algorithm, iterations_text, salt_hex, digest_hex = stored_hash.split("$")

        if algorithm != "pbkdf2_sha256":
            return False

        iterations = int(iterations_text)

        if iterations < 1 or iterations > 2_000_000:
            return False

        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)

        actual = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt,
            iterations
        )

        return hmac.compare_digest(actual, expected)

    except (ValueError, TypeError, AttributeError):
        return False


# --------------------------------------------------
# USER REGISTRATION
# --------------------------------------------------

def register_user(
    name: str,
    email: str,
    password: str,
    role: str = "student",
    department: Optional[str] = None,
    db_path: Optional[Path] = None,
) -> tuple[bool, str, Optional[int]]:
    """Register a new student or faculty account as pending."""

    clean_name = name.strip()
    clean_email = email.strip().lower()
    clean_role = role.strip().lower()
    clean_dept = (department or "").strip()

    if not clean_name or not clean_email or not clean_dept:
        return False, "Please complete all required fields.", None

    if (
        "@" not in clean_email
        or "." not in clean_email.rsplit("@", 1)[-1]
    ):
        return False, "Please enter a valid email address.", None

    password_valid, password_message = validate_password(password)

    if not password_valid:
        return False, password_message, None

    if clean_role not in _PUBLIC_ROLES:
        return (
            False,
            "Public registration is only available for students and faculty.",
            None
        )

    if get_user_by_email(clean_email, db_path=db_path):
        return False, "An account with this email already exists.", None

    user_id = create_user(
        name=clean_name,
        email=clean_email,
        password_hash=hash_password(password),
        role=clean_role,
        department=clean_dept,
        account_status="pending",
        is_active=1,
        db_path=db_path,
    )

    return (
        True,
        "Registration submitted successfully. An administrator must approve your account before you can sign in.",
        user_id,
    )


# --------------------------------------------------
# USER LOGIN / AUTHENTICATION
# --------------------------------------------------

def authenticate_user(
    email: str,
    password: str,
    expected_role: Optional[str] = None,
    db_path: Optional[Path] = None,
) -> tuple[bool, str, Optional[dict[str, Any]]]:
    """Verify credentials, account status, active flag, and role."""

    clean_email = email.strip().lower()

    if not clean_email or not password:
        return False, "Please enter your email and password.", None

    user = get_user_by_email(clean_email, db_path=db_path)

    if not user or not verify_password(password, user["password_hash"]):
        return False, "Invalid email or password.", None

    # Check whether the account is active
    if not user["is_active"]:
        return (
            False,
            "This account has been deactivated. Please contact an administrator.",
            None
        )

    # Check account approval status
    account_status = str(
        user["account_status"] or ""
    ).strip().lower()

    if account_status == "pending":
        return (
            False,
            "Your account is awaiting administrator approval.",
            None
        )

    if account_status == "rejected":
        return (
            False,
            "Your registration request was not approved.",
            None
        )

    if account_status != "approved":
        return (
            False,
            "Your account is not approved. Please contact an administrator.",
            None
        )

    # Check expected login role
    if expected_role:
        normalized_role = expected_role.strip().lower()

        if normalized_role == "administrator":
            normalized_role = "admin"

        if normalized_role not in _ALL_ROLES:
            return False, "Invalid login role.", None

        if user["role"] != normalized_role:
            return (
                False,
                f"This account is registered as '{user['role']}', not '{normalized_role}'.",
                None
            )

    # Never return the password hash to the application
    safe_user = {
        key: value
        for key, value in user.items()
        if key != "password_hash"
    }

    return True, "Signed in successfully.", safe_user
