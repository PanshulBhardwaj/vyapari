"""Upload validation: real file signatures, size limits and a malware-scan boundary."""
import hashlib
import io
import re
import socket
import struct

from app.config import get_settings

SIGNATURES = {
    "application/pdf": [b"%PDF-"],
    "image/png": [b"\x89PNG\r\n\x1a\n"],
    "image/jpeg": [b"\xff\xd8\xff"],
}
EXTENSIONS = {"pdf": "application/pdf", "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg"}
# Active PDF content that has no business in an invoice.
PDF_DANGEROUS = [rb"/JavaScript", rb"/JS\s", rb"/Launch", rb"/EmbeddedFile", rb"/RichMedia", rb"/XFA", rb"/OpenAction\s*<<[^>]*?/JS"]


class UploadRejected(ValueError):
    pass


def sniff_mime(data: bytes) -> str | None:
    for mime, sigs in SIGNATURES.items():
        if any(data.startswith(s) for s in sigs):
            return mime
    return None


def safe_filename(name: str) -> str:
    name = name.replace("\\", "/").split("/")[-1]
    name = re.sub(r"[^A-Za-z0-9._ -]", "_", name).strip(" .")
    return (name or "invoice")[:200]


def validate_upload(filename: str, declared_mime: str | None, data: bytes) -> tuple[str, str]:
    """Return (mime, sha256). Raise UploadRejected with a user-safe reason."""
    s = get_settings()
    if not data:
        raise UploadRejected("The file is empty.")
    if len(data) > s.max_upload_bytes:
        raise UploadRejected(f"File is larger than the {s.max_upload_bytes // (1024 * 1024)} MB limit.")
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in EXTENSIONS:
        raise UploadRejected("Only PDF, JPG, JPEG and PNG files are supported.")
    actual = sniff_mime(data)
    if actual is None:
        raise UploadRejected("The file content is not a valid PDF, JPEG or PNG.")
    if actual != EXTENSIONS[ext]:
        raise UploadRejected("The file extension does not match its actual content.")
    if declared_mime and declared_mime not in ("application/octet-stream", actual) and not (declared_mime == "image/jpg" and actual == "image/jpeg"):
        raise UploadRejected("The declared file type does not match its actual content.")
    if actual == "application/pdf":
        for pat in PDF_DANGEROUS:
            if re.search(pat, data):
                raise UploadRejected("PDF contains active content (scripts, launch actions or embedded files) and was blocked.")
    if actual.startswith("image/"):
        try:
            from PIL import Image

            Image.MAX_IMAGE_PIXELS = 60_000_000  # decompression-bomb guard
            with Image.open(io.BytesIO(data)) as im:
                im.verify()
        except Exception:
            raise UploadRejected("The image file is corrupt or unsafe.")
    scan_for_malware(data)
    return actual, hashlib.sha256(data).hexdigest()


def scan_for_malware(data: bytes) -> None:
    """ClamAV INSTREAM scan when CLAMAV_HOST is configured. Without it, only the structural
    checks above run; production deployments should configure ClamAV."""
    s = get_settings()
    if not s.clamav_host:
        return
    try:
        with socket.create_connection((s.clamav_host, s.clamav_port), timeout=10) as sock:
            sock.sendall(b"zINSTREAM\0")
            for i in range(0, len(data), 8192):
                chunk = data[i:i + 8192]
                sock.sendall(struct.pack("!L", len(chunk)) + chunk)
            sock.sendall(struct.pack("!L", 0))
            reply = sock.recv(4096)
    except OSError:
        raise UploadRejected("The virus scanner is unavailable; please try again shortly.")
    if b"FOUND" in reply:
        raise UploadRejected("The file was flagged by the virus scanner.")
