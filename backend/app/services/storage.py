import os
from uuid import UUID

import httpx


ALLOWED_TYPES = {
    "image/png": b"\x89PNG\r\n\x1a\n",
    "image/jpeg": b"\xff\xd8\xff",
    "image/gif": b"GIF8",
    "image/webp": b"RIFF",
    "application/pdf": b"%PDF",
    "text/plain": None,
}


def storage_config() -> tuple[str, str, str]:
    url = os.getenv("SUPABASE_URL", "").rstrip("/")
    key = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
    bucket = os.getenv("SUPABASE_STORAGE_BUCKET", "ticket-attachments")

    if not url or not key:
        raise RuntimeError("Private attachment storage is not configured.")

    return url, key, bucket


def max_attachment_bytes() -> int:
    return int(os.getenv("ATTACHMENT_MAX_BYTES", str(10 * 1024 * 1024)))


def validate_content(content_type: str, data: bytes) -> None:
    signature = ALLOWED_TYPES.get(content_type)

    if content_type not in ALLOWED_TYPES:
        raise ValueError(
            "Only PNG, JPEG, GIF, WebP, PDF, and plain text files are allowed."
        )

    if signature is not None and not data.startswith(signature):
        raise ValueError("The uploaded file does not match its declared type.")

    if content_type == "text/plain" and b"\0" in data:
        raise ValueError("Text logs cannot contain binary data.")


def upload(path: str, content_type: str, data: bytes) -> None:
    url, key, bucket = storage_config()

    response = httpx.post(
        f"{url}/storage/v1/object/{bucket}/{path}",
        content=data,
        headers={
            "Authorization": f"Bearer {key}",
            "apikey": key,
            "Content-Type": content_type,
            "x-upsert": "false",
        },
        timeout=20,
    )
    response.raise_for_status()


def signed_url(path: str) -> str:
    url, key, bucket = storage_config()

    response = httpx.post(
        f"{url}/storage/v1/object/sign/{bucket}/{path}",
        json={"expiresIn": 300},
        headers={
            "Authorization": f"Bearer {key}",
            "apikey": key,
        },
        timeout=10,
    )
    response.raise_for_status()

    signed = response.json().get("signedURL")
    if not signed:
        raise RuntimeError("Storage did not return a signed URL.")

    return f"{url}/storage/v1{signed}" if signed.startswith("/") else signed


def attachment_path(ticket_id: int, attachment_id: UUID, filename: str) -> str:
    safe_name = "".join(
        char if char.isalnum() or char in ".-_"
        else "_"
        for char in filename
    )[:120]

    return f"tickets/{ticket_id}/{attachment_id}-{safe_name or 'attachment'}"