import uuid
from pathlib import PurePosixPath


ALLOWED_ASSET_EXTENSIONS = {
    ".pdf", ".zip", ".7z",
    ".png", ".jpg", ".jpeg", ".webp",
    ".mp3", ".wav", ".mp4", ".mov",
    ".txt", ".md", ".csv", ".json",
    ".docx", ".xlsx", ".pptx",
}
MAX_ASSET_BYTES = 50 * 1024 * 1024
MAX_ASSETS_PER_LISTING = 10
MAX_DOWNLOADS_PER_ORDER_ASSET = 10


def private_asset_upload_path(instance, filename):
    suffix = PurePosixPath(filename.replace("\\", "/")).suffix.lower()
    return f"listing-assets/{instance.listing_id}/{uuid.uuid4().hex}{suffix}"


def safe_original_filename(filename):
    name = PurePosixPath((filename or "").replace("\\", "/")).name
    cleaned = "".join(
        char for char in name if char.isprintable() and char not in {"/", "\\"}
    ).strip()
    return cleaned[:180] or "digital-download"
