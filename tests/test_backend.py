import io
import sqlite3
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from auth import authenticate_user, hash_password, register_user
from database import (
    add_comment,
    create_claim,
    create_item_report,
    create_post,
    create_user,
    get_database_stats,
    get_item_report,
    initialize_database,
    list_admin_logs,
    list_claims,
    list_comments,
    list_item_reports,
    list_match_results,
    list_notifications,
    list_posts,
    mark_notifications_read,
    review_claim,
    toggle_like,
    update_match_status,
    update_post_status,
    update_user_status,
)
from matching import compute_matches
from storage import save_uploaded_image


class _FakeUpload:
    def __init__(self, name: str, data: bytes):
        self.name = name
        self._data = data

    def getvalue(self) -> bytes:
        return self._data


class FindItBackendTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "test_findit.db"
        initialize_database(self.db_path)

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_legacy_users_table_migration(self):
        legacy_db = Path(self.tmp_dir.name) / "legacy.db"
        conn = sqlite3.connect(legacy_db)
        try:
            with conn:
                conn.execute("""
                    CREATE TABLE users (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        name TEXT NOT NULL,
                        email TEXT UNIQUE NOT NULL COLLATE NOCASE,
                        password_hash TEXT NOT NULL,
                        role TEXT NOT NULL DEFAULT 'student',
                        department TEXT,
                        profile_image TEXT,
                        is_active INTEGER NOT NULL DEFAULT 1,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                """)
        finally:
            conn.close()
        initialize_database(legacy_db)
        conn = sqlite3.connect(legacy_db)
        try:
            cols = {row[1] for row in conn.execute("PRAGMA table_info(users)").fetchall()}
        finally:
            conn.close()
        self.assertIn("account_status", cols)

    def test_registration_approval_and_auth_flow(self):
        ok, _, uid = register_user(
            name="Alice Student",
            email="alice@campus.edu",
            password="password123",
            role="student",
            department="CSE",
            db_path=self.db_path,
        )
        self.assertTrue(ok)
        self.assertIsNotNone(uid)

        # Duplicate email rejected
        ok_dup, _, _ = register_user(
            name="Alice 2",
            email="ALICE@campus.edu",
            password="password123",
            role="student",
            department="CSE",
            db_path=self.db_path,
        )
        self.assertFalse(ok_dup)

        # Pending user cannot log in
        ok_login, msg_pending, _ = authenticate_user("alice@campus.edu", "password123", db_path=self.db_path)
        self.assertFalse(ok_login)
        self.assertIn("approval", msg_pending.lower())

        # Create admin and approve Alice
        admin_id = create_user(
            name="Admin",
            email="admin@campus.edu",
            password_hash=hash_password("adminpass123"),
            role="admin",
            department="Administration",
            account_status="approved",
            db_path=self.db_path,
        )
        self.assertTrue(update_user_status(uid, "approved", is_active=1, admin_id=admin_id, db_path=self.db_path))

        # Approved user can log in with matching role
        ok_login, _, user = authenticate_user("alice@campus.edu", "password123", expected_role="Student", db_path=self.db_path)
        self.assertTrue(ok_login)
        self.assertEqual(user["email"], "alice@campus.edu")
        self.assertNotIn("password_hash", user)

        # Wrong role fails
        ok_wrong_role, _, _ = authenticate_user("alice@campus.edu", "password123", expected_role="Faculty", db_path=self.db_path)
        self.assertFalse(ok_wrong_role)

        # Admin log recorded
        logs = list_admin_logs(db_path=self.db_path)
        self.assertEqual(len(logs), 1)
        self.assertEqual(logs[0]["action"], "user_approved")

    def test_lost_found_ai_matching_and_claims(self):
        u1 = create_user("Student One", "s1@campus.edu", hash_password("pass12345"), "student", "CSE", "approved", db_path=self.db_path)
        u2 = create_user("Student Two", "s2@campus.edu", hash_password("pass12345"), "student", "ECE", "approved", db_path=self.db_path)

        lost_id = create_item_report(
            user_id=u1,
            report_type="lost",
            item_name="Black Dell Laptop Charger",
            description="65W USB-C Dell laptop charger lost near library second floor",
            location="Main Library",
            category="Electronics",
            color="Black",
            brand="Dell",
            db_path=self.db_path,
        )
        found_id = create_item_report(
            user_id=u2,
            report_type="found",
            item_name="Dell USB-C Laptop Charger",
            description="Found a black 65W Dell charger on a desk at Main Library",
            location="Main Library",
            category="Electronics",
            color="Black",
            brand="Dell",
            db_path=self.db_path,
        )

        matches = compute_matches(min_score=0.20, notify_users=True, db_path=self.db_path)
        self.assertEqual(len(matches), 1)
        self.assertGreaterEqual(matches[0]["similarity_score"], 0.40)

        stored_matches = list_match_results(user_id=u1, db_path=self.db_path)
        self.assertEqual(len(stored_matches), 1)
        self.assertTrue(update_match_status(stored_matches[0]["id"], "accepted", db_path=self.db_path))

        # Notification sent to u1
        notifs = list_notifications(u1, unread_only=True, db_path=self.db_path)
        self.assertGreaterEqual(len(notifs), 1)
        mark_notifications_read(u1, db_path=self.db_path)
        self.assertEqual(len(list_notifications(u1, unread_only=True, db_path=self.db_path)), 0)

        # Claim workflow
        claim_id = create_claim(found_id, u1, "Has a small scratch near the USB-C plug", db_path=self.db_path)
        claims_for_u2 = list_claims(owner_id=u2, db_path=self.db_path)
        self.assertEqual(len(claims_for_u2), 1)

        self.assertTrue(review_claim(claim_id, "approved", reviewer_id=u2, db_path=self.db_path))
        found_report = get_item_report(found_id, db_path=self.db_path)
        self.assertEqual(found_report["status"], "claimed")

        # Search filter works
        filtered = list_item_reports(search="Dell", db_path=self.db_path)
        self.assertEqual(len(filtered), 2)
        self.assertEqual({r["id"] for r in filtered}, {lost_id, found_id})

    def test_community_posts_likes_comments_and_storage(self):
        u1 = create_user("Faculty", "fac@campus.edu", hash_password("pass12345"), "faculty", "CSE", "approved", db_path=self.db_path)
        post_id = create_post(u1, "internship", "Summer AI Internship", "Open to 3rd year students.", category="AI", db_path=self.db_path)

        self.assertTrue(toggle_like(post_id, u1, db_path=self.db_path))
        add_comment(post_id, u1, "Apply before Friday!", db_path=self.db_path)

        posts = list_posts(post_type="internship", db_path=self.db_path)
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0]["like_count"], 1)
        self.assertEqual(posts[0]["comment_count"], 1)
        self.assertEqual(len(list_comments(post_id, db_path=self.db_path)), 1)

        # Unlike
        self.assertFalse(toggle_like(post_id, u1, db_path=self.db_path))

        # Moderate post
        self.assertTrue(update_post_status(post_id, "hidden", admin_id=u1, db_path=self.db_path))
        self.assertEqual(len(list_posts(post_type="internship", db_path=self.db_path)), 0)

        # Image upload validation
        buf = io.BytesIO()
        Image.new("RGB", (32, 32), color="blue").save(buf, format="PNG")
        saved_path = save_uploaded_image(_FakeUpload("item.png", buf.getvalue()), upload_root=Path(self.tmp_dir.name) / "uploads")
        self.assertTrue(Path(saved_path).exists())

        with self.assertRaises(ValueError):
            save_uploaded_image(_FakeUpload("bad.exe", b"not-an-image"), upload_root=Path(self.tmp_dir.name) / "uploads")

        stats = get_database_stats(db_path=self.db_path)
        self.assertEqual(stats["posts"], 1)


if __name__ == "__main__":
    unittest.main()
