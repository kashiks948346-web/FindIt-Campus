
import math
from pathlib import Path
from typing import Any, Optional

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from database import (
    create_notification,
    list_item_reports,
    upsert_match_result,
    get_connection,
)


def _clean_text(value: Any) -> str:
    """Convert a report field into clean searchable text."""
    if value is None:
        return ""

    return str(value).strip().lower()


def _report_to_text(report: dict[str, Any]) -> str:
    """Convert report details into searchable text."""

    fields = [
        "item_name",
        "category",
        "brand",
        "color",
        "location",
        "description",
    ]

    parts = [
        _clean_text(report.get(field))
        for field in fields
    ]

    return " ".join(part for part in parts if part)


def _build_match_details(
    lost: dict[str, Any],
    found: dict[str, Any],
    score: float,
) -> str:
    """Explain why two reports were considered a possible match."""

    reasons = [f"Weighted text similarity {score:.0%}"]

    for field, label in [
        ("category", "Same category"),
        ("color", "Matching color"),
        ("brand", "Matching brand"),
        ("location", "Same location"),
    ]:
        lost_value = _clean_text(lost.get(field))
        found_value = _clean_text(found.get(field))

        if lost_value and found_value and lost_value == found_value:
            reasons.append(
                f"{label} ({lost.get(field)})"
            )

    return " · ".join(reasons)


def _notification_exists(
    user_id: int,
    title: str,
    message: str,
    db_path: Optional[Path] = None,
) -> bool:
    """Check whether this exact notification already exists."""

    with get_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT 1
            FROM notifications
            WHERE user_id = ?
              AND title = ?
              AND message = ?
            LIMIT 1
            """,
            (user_id, title, message),
        ).fetchone()

    return row is not None


def _notify_once(
    user_id: int,
    title: str,
    message: str,
    db_path: Optional[Path] = None,
) -> None:
    """Create a notification only if the same one does not exist."""

    if _notification_exists(
        user_id,
        title,
        message,
        db_path,
    ):
        return

    create_notification(
        user_id=user_id,
        title=title,
        message=message,
        notification_type="match",
        db_path=db_path,
    )


def compute_matches(
    min_score: float = 0.20,
    notify_users: bool = True,
    db_path: Optional[Path] = None,
) -> list[dict[str, Any]]:
    """
    Compare open lost and found reports using TF-IDF and cosine similarity.

    Both the lost-item reporter and found-item reporter receive notifications
    when a sufficiently strong possible match is identified.
    """

    if not isinstance(min_score, (int, float)):
        raise ValueError("Minimum similarity score must be a number.")

    if not math.isfinite(min_score) or not 0 <= min_score <= 1:
        raise ValueError("Minimum similarity score must be between 0 and 1.")

    lost_reports = list_item_reports(
        report_type="lost",
        status="open",
        limit=500,
        db_path=db_path,
    )

    found_reports = list_item_reports(
        report_type="found",
        status="open",
        limit=500,
        db_path=db_path,
    )

    if not lost_reports or not found_reports:
        return []

    lost_texts = [
        _report_to_text(report)
        for report in lost_reports
    ]

    found_texts = [
        _report_to_text(report)
        for report in found_reports
    ]

    try:
        vectorizer = TfidfVectorizer(
            stop_words="english",
            ngram_range=(1, 2),
        )

        matrix = vectorizer.fit_transform(
            lost_texts + found_texts
        )

    except ValueError:
        return []

    lost_vecs = matrix[:len(lost_reports)]
    found_vecs = matrix[len(lost_reports):]

    sim_matrix = cosine_similarity(
        lost_vecs,
        found_vecs,
    )

    created_matches = []

    for i, lost in enumerate(lost_reports):

        for j, found in enumerate(found_reports):

            # Base text similarity
            base_score = float(sim_matrix[i][j])

            # Additional matching-field bonuses
            bonus = 0.0

            for field, weight in [
                ("category", 0.08),
                ("color", 0.07),
                ("brand", 0.07),
            ]:
                lost_value = _clean_text(lost.get(field))
                found_value = _clean_text(found.get(field))

                if (
                    lost_value
                    and found_value
                    and lost_value == found_value
                ):
                    bonus += weight

            final_score = min(
                1.0,
                round(base_score + bonus, 4),
            )

            if final_score < min_score:
                continue

            details = _build_match_details(
                lost,
                found,
                final_score,
            )

            # Save or update the match in the database
            match_id = upsert_match_result(
                lost_report_id=lost["id"],
                found_report_id=found["id"],
                similarity_score=final_score,
                matching_details=details,
                db_path=db_path,
            )

            created_matches.append({
                "match_id": match_id,
                "lost_report_id": lost["id"],
                "found_report_id": found["id"],
                "similarity_score": final_score,
                "details": details,
            })

            # Notify both reporters for sufficiently strong matches
            if notify_users and final_score >= 0.35:

                title = "Possible Match Found"

                lost_user_id = lost["user_id"]
                found_user_id = found["user_id"]

                lost_item_name = lost.get("item_name") or "item"
                found_item_name = found.get("item_name") or "item"

                # Lost-item reporter notification
                lost_message = (
                    f"Your lost '{lost_item_name}' may match "
                    f"found '{found_item_name}'. "
                    f"Reference: Lost report #{lost['id']}, "
                    f"Found report #{found['id']}."
                )

                _notify_once(
                    user_id=lost_user_id,
                    title=title,
                    message=lost_message,
                    db_path=db_path,
                )

                # Found-item reporter notification
                # Avoid sending two notifications to the same user.
                if found_user_id != lost_user_id:

                    found_message = (
                        f"Your found '{found_item_name}' may match "
                        f"lost '{lost_item_name}'. "
                        f"Reference: Lost report #{lost['id']}, "
                        f"Found report #{found['id']}."
                    )

                    _notify_once(
                        user_id=found_user_id,
                        title=title,
                        message=found_message,
                        db_path=db_path,
                    )

    return created_matches
