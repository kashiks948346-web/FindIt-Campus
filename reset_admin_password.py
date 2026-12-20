
import getpass
import sqlite3

from auth import hash_password
from database import get_connection


def reset_admin_password():
    print("\n=== FINDIT CAMPUS ADMIN PASSWORD RESET ===")

    email = input("Enter your existing admin email: ").strip()

    if not email:
        print("Email cannot be empty.")
        return

    new_password = getpass.getpass("Enter new password: ")
    confirm_password = getpass.getpass("Confirm new password: ")

    if len(new_password) < 8:
        print("Password must contain at least 8 characters.")
        return

    if new_password != confirm_password:
        print("Passwords do not match.")
        return

    try:
        with get_connection() as conn:
            user = conn.execute(
                """
                SELECT id, name, role
                FROM users
                WHERE email = ? COLLATE NOCASE
                """,
                (email,)
            ).fetchone()

            if user is None:
                print("No account found with that email.")
                return

            if user["role"] != "admin":
                print("This account is not an administrator.")
                return

            password_hash = hash_password(new_password)

            conn.execute(
                """
                UPDATE users
                SET password_hash = ?
                WHERE id = ? AND role = 'admin'
                """,
                (password_hash, user["id"])
            )

            conn.commit()

            print("\nAdmin password reset successfully!")
            print("Admin account:", user["name"])
            print("You can now log in using your new password.")

    except sqlite3.Error as error:
        print("Database error:", error)


if __name__ == "__main__":
    reset_admin_password()
