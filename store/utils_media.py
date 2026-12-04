from io import BytesIO
import uuid

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image, ImageOps, UnidentifiedImageError


ALLOWED_IMAGE_FORMATS = {
    "JPEG": ("jpg", "image/jpeg"),
    "PNG": ("png", "image/png"),
    "WEBP": ("webp", "image/webp"),
    "GIF": ("gif", "image/gif"),
}

MAX_IMAGE_DIMENSION = 8000
MAX_IMAGE_PIXELS = 36_000_000


def sanitize_uploaded_image(uploaded_file, *, max_bytes: int, field_label: str = "La imagen"):
    """Validate format/bounds and re-encode image to strip EXIF/metadata."""
    if not uploaded_file:
        return uploaded_file
    if uploaded_file.size > max_bytes:
        max_mb = max_bytes // (1024 * 1024)
        raise ValidationError(f"{field_label} debe pesar {max_mb} MB o menos.")

    try:
        uploaded_file.seek(0)
        with Image.open(uploaded_file) as verify_img:
            img_format = (verify_img.format or "").upper()
            width, height = verify_img.size
            verify_img.verify()
    except (UnidentifiedImageError, OSError, ValueError):
        raise ValidationError(f"{field_label} no es un archivo de imagen válido.")

    if img_format not in ALLOWED_IMAGE_FORMATS:
        raise ValidationError(
            f"{field_label} debe estar en formato JPG, PNG, WebP o GIF."
        )
    if (
        width <= 0
        or height <= 0
        or width > MAX_IMAGE_DIMENSION
        or height > MAX_IMAGE_DIMENSION
        or (width * height) > MAX_IMAGE_PIXELS
    ):
        raise ValidationError(
            f"{field_label} supera las dimensiones máximas permitidas ({MAX_IMAGE_DIMENSION}px)."
        )

    uploaded_file.seek(0)
    with Image.open(uploaded_file) as img:
        img = ImageOps.exif_transpose(img)
        ext, content_type = ALLOWED_IMAGE_FORMATS[img_format]
        output = BytesIO()
        if img_format == "JPEG":
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            img.save(output, format="JPEG", quality=88, optimize=True)
        elif img_format == "WEBP":
            if img.mode not in ("RGB", "RGBA", "L", "LA"):
                img = img.convert("RGBA" if "A" in img.getbands() else "RGB")
            img.save(output, format="WEBP", quality=88, method=4)
        elif img_format == "GIF":
            if img.mode not in ("P", "L", "RGB", "RGBA"):
                img = img.convert("P")
            img.save(output, format="GIF")
        else:
            if img.mode not in ("RGB", "RGBA", "L", "LA", "P"):
                img = img.convert("RGBA" if "A" in img.getbands() else "RGB")
            img.save(output, format="PNG", optimize=True)

    output.seek(0)
    safe_name = f"{uuid.uuid4().hex}.{ext}"
    return SimpleUploadedFile(safe_name, output.getvalue(), content_type=content_type)
