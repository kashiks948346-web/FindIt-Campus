"""Durable media storage for FindIt Campus using a private Supabase bucket.

Required Streamlit secrets:
SUPABASE_URL = "https://YOUR_PROJECT.supabase.co"
SUPABASE_SERVICE_ROLE_KEY = "YOUR_SERVICE_ROLE_KEY"
SUPABASE_STORAGE_BUCKET = "findit-media"
"""
from __future__ import annotations

import io
import re
import secrets
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import streamlit as st
from PIL import Image, UnidentifiedImageError
from supabase import create_client

ALLOWED_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
ALLOWED_FORMATS = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP"}
VIDEO_EXTENSIONS = {".mp4", ".mov", ".webm", ".m4v"}
MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_IMAGE_PIXELS = 20_000_000
MAX_IMAGE_DIMENSION = 10_000
MAX_VIDEO_BYTES = 200 * 1024 * 1024


def _secret(name: str, default: str | None = None) -> str | None:
    value = st.secrets.get(name, default)
    return str(value).strip() if value else default


@st.cache_resource
def _storage_client():
    url = _secret("SUPABASE_URL")
    key = _secret("SUPABASE_SERVICE_ROLE_KEY")
    if not url or not key:
        raise RuntimeError("Supabase Storage secrets are missing. Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY.")
    return create_client(url, key)


def _bucket() -> str:
    return _secret("SUPABASE_STORAGE_BUCKET", "findit-media") or "findit-media"


def _validate_subfolder(folder: str) -> str:
    if not isinstance(folder, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,60}", folder.strip()):
        raise ValueError("Invalid upload folder.")
    return folder.strip()


def _validate_image(data: bytes, extension: str) -> None:
    if not data:
        raise ValueError("Uploaded file is empty.")
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.format != ALLOWED_FORMATS[extension]:
                raise ValueError("Image content does not match its file extension.")
            width, height = image.size
            if width <= 0 or height <= 0 or width > MAX_IMAGE_DIMENSION or height > MAX_IMAGE_DIMENSION or width * height > MAX_IMAGE_PIXELS:
                raise ValueError("Image dimensions are too large or contain too many pixels.")
            image.verify()
        with Image.open(io.BytesIO(data)) as image:
            image.load()
    except ValueError:
        raise
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ValueError("Uploaded file is not a valid or safe image.") from exc


def _upload(data: bytes, folder: str, extension: str, content_type: str) -> str:
    safe_folder = _validate_subfolder(folder)
    key = f"{safe_folder}/{secrets.token_hex(16)}{extension}"
    try:
        _storage_client().storage.from_(_bucket()).upload(
            path=key,
            file=data,
            file_options={"content-type": content_type, "upsert": "false"},
        )
    except Exception as exc:
        raise RuntimeError(f"Supabase Storage upload failed: {exc}") from exc
    return key


def save_uploaded_image(uploaded_file: Any, subfolder: str = "items", upload_root=None) -> str:
    """Validate and upload an image; return its durable bucket object key."""
    if uploaded_file is None:
        raise ValueError("No file provided.")
    extension = Path(str(getattr(uploaded_file, "name", "upload.png"))).suffix.lower()
    if extension not in ALLOWED_EXTENSIONS:
        raise ValueError("Unsupported image format. Upload PNG, JPG, JPEG, or WEBP.")
    try:
        data = uploaded_file.getvalue() if hasattr(uploaded_file, "getvalue") else uploaded_file.read()
    except Exception as exc:
        raise ValueError("Could not read the uploaded image.") from exc
    if not isinstance(data, bytes) or len(data) > MAX_FILE_BYTES:
        raise ValueError("Image is invalid or exceeds the 5 MB size limit.")
    _validate_image(data, extension)
    mime = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}[extension]
    return _upload(data, subfolder, extension, mime)


def save_community_video(uploaded_file, subfolder: str = "community", max_bytes: int = MAX_VIDEO_BYTES, max_seconds: int = 60) -> str:
    """Validate video extension/size and duration, then upload it to Supabase."""
    if uploaded_file is None:
        raise ValueError("No video provided.")
    extension = Path(str(getattr(uploaded_file, "name", ""))).suffix.lower()
    if extension not in VIDEO_EXTENSIONS:
        raise ValueError("Supported video formats: MP4, MOV, WEBM and M4V.")
    data = uploaded_file.getvalue() if hasattr(uploaded_file, "getvalue") else uploaded_file.read()
    if not isinstance(data, bytes) or not data or len(data) > max_bytes:
        raise ValueError("Video is empty or exceeds the 200 MB upload limit.")
    try:
        import imageio_ffmpeg
        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
        with tempfile.NamedTemporaryFile(suffix=extension) as temp:
            temp.write(data)
            temp.flush()
            result = subprocess.run([ffmpeg, "-i", temp.name, "-f", "null", "-"], capture_output=True, text=True, timeout=90)
            output = (result.stderr or "") + "\n" + (result.stdout or "")
            durations = re.findall(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", output)
            if not durations:
                raise ValueError("Could not verify video duration. Please upload a valid video.")
            hours, minutes, seconds = durations[0]
            duration = int(hours) * 3600 + int(minutes) * 60 + float(seconds)
            if duration <= 0 or duration > max_seconds:
                raise ValueError(f"Videos must be longer than 0 seconds and no longer than {max_seconds} seconds.")
    except ImportError as exc:
        raise RuntimeError("Video validation dependency is missing. Install imageio-ffmpeg.") from exc
    except subprocess.TimeoutExpired as exc:
        raise ValueError("Video validation timed out. Try a shorter video.") from exc
    mime = {".mp4": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm", ".m4v": "video/x-m4v"}[extension]
    return _upload(data, subfolder, extension, mime)


@st.cache_data(ttl=1800, show_spinner=False)
def get_media_url(object_key: str | None) -> str | None:
    """Return a time-limited URL for a private bucket object key."""
    if not object_key:
        return None
    value = str(object_key).strip()
    if value.startswith(("https://", "http://")):
        return value
    # Old machine-local paths cannot be opened by Streamlit Cloud.
    if "\\" in value or value.startswith("/") or re.match(r"^[A-Za-z]:", value):
        return None
    try:
        result = _storage_client().storage.from_(_bucket()).create_signed_url(value, 3600)
        return result.get("signedURL") or result.get("signedUrl")
    except Exception:
        return None
