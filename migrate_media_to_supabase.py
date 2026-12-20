"""Non-destructive FindIt Campus local-media -> Supabase Storage migration.

Run from the cloud project folder:
  .\\.venv\\Scripts\\python.exe migrate_media_to_supabase.py --source "C:\\path\\to\\original\\FindIt-Campus" --dry-run
  .\\.venv\\Scripts\\python.exe migrate_media_to_supabase.py --source "C:\\path\\to\\original\\FindIt-Campus" --apply

Reads credentials from .streamlit/secrets.toml. Uploads all files before updating
PostgreSQL. Never modifies or deletes local originals.
"""
from __future__ import annotations
import argparse, hashlib, mimetypes, sys, tomllib
from pathlib import Path, PureWindowsPath
import psycopg
from psycopg import sql
from supabase import create_client

MEDIA_COLUMNS = (("users", "profile_image"), ("posts", "image_path"),
                 ("item_reports", "image_path"), ("stories", "media_path"))
EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".mp4", ".mov", ".webm", ".m4v"}

def load_secrets(root: Path) -> dict:
    p = root / ".streamlit" / "secrets.toml"
    if not p.is_file(): raise SystemExit(f"Secrets file not found: {p}")
    with p.open("rb") as f: return tomllib.load(f)

def db_url(value: str) -> str:
    return value.strip().replace("postgresql+psycopg://", "postgresql://", 1).replace("postgres+psycopg://", "postgresql://", 1)

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", required=True, help="Original FindIt-Campus folder containing assets and uploads")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    project = Path.cwd().resolve()
    source = Path(a.source).expanduser().resolve()
    if not source.is_dir(): raise SystemExit(f"Source folder not found: {source}")
    sec = load_secrets(project)
    required = ("DATABASE_URL", "SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY")
    missing = [k for k in required if not str(sec.get(k, "")).strip()]
    if missing: raise SystemExit("Missing secrets: " + ", ".join(missing))
    bucket = str(sec.get("SUPABASE_STORAGE_BUCKET", "findit-media")).strip()
    client = create_client(str(sec["SUPABASE_URL"]).strip(), str(sec["SUPABASE_SERVICE_ROLE_KEY"]).strip())
    index: dict[str, list[Path]] = {}
    for folder in (source / "assets", source / "uploads"):
        if folder.is_dir():
            for p in folder.rglob("*"):
                if p.is_file() and p.suffix.lower() in EXTENSIONS:
                    index.setdefault(p.name.lower(), []).append(p)
    refs: list[tuple[str, str, int, Path]] = []
    with psycopg.connect(db_url(str(sec["DATABASE_URL"])), sslmode="require") as conn:
        for table, col in MEDIA_COLUMNS:
            exists = conn.execute("SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name=%s AND column_name=%s", (table, col)).fetchone()
            if not exists:
                print(f"SKIP missing column {table}.{col}"); continue
            rows = conn.execute(sql.SQL("SELECT id, {} FROM {} WHERE {} IS NOT NULL AND BTRIM({}) <> ''").format(sql.Identifier(col), sql.Identifier(table), sql.Identifier(col), sql.Identifier(col))).fetchall()
            for row_id, raw_value in rows:
                raw = str(raw_value).strip()
                if raw.startswith(("https://", "http://")): continue
                # Keep existing Supabase object keys (for example legacy/abc_file.jpg).
                is_absolute_local = ("\\" in raw or raw.startswith("/") or (len(raw) > 2 and raw[1:3] == ":\\"))
                if not is_absolute_local and "/" not in raw and "\\" not in raw:
                    continue
                direct = (source / raw).resolve() if not is_absolute_local else None
                if direct and direct.is_file():
                    found = direct
                else:
                    name = PureWindowsPath(raw).name
                    matches = index.get(name.lower(), [])
                    if len(matches) != 1:
                        raise SystemExit(f"Cannot uniquely locate {table}.{col} id={row_id}: {raw} (matches: {len(matches)})")
                    found = matches[0]
                refs.append((table, col, int(row_id), found))
    unique = sorted({p for _, _, _, p in refs})
    print(f"Local database references: {len(refs)}; unique files: {len(unique)}")
    for p in unique: print(f"  {p}")
    if a.dry_run:
        print("DRY RUN: no uploads and no database changes."); return 0
    if not refs:
        print("No local media references found; nothing to do."); return 0
    keys: dict[Path, str] = {}
    for p in unique:
        data = p.read_bytes()
        digest = hashlib.sha256(data).hexdigest()[:20]
        key = f"legacy/{digest}_{p.name}"
        mime = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        try:
            client.storage.from_(bucket).upload(path=key, file=data,
                file_options={"content-type": mime, "upsert": "true"})
        except Exception as exc:
            raise SystemExit(f"Upload failed for {p.name}: {exc}") from exc
        keys[p] = key
        print(f"Uploaded {p.name} -> {key}")
    # All uploads completed; now update DB references in one transaction.
    updated = 0
    with psycopg.connect(db_url(str(sec["DATABASE_URL"])), sslmode="require") as conn:
        with conn.transaction():
            for table, col, row_id, p in refs:
                result = conn.execute(sql.SQL("UPDATE {} SET {}=%s WHERE id=%s").format(sql.Identifier(table), sql.Identifier(col)), (keys[p], row_id))
                updated += result.rowcount
    print(f"DONE: updated {updated} media references. Local originals were not changed or deleted.")
    return 0

if __name__ == "__main__":
    try: raise SystemExit(main())
    except KeyboardInterrupt: raise SystemExit("Cancelled; local originals remain untouched.")
