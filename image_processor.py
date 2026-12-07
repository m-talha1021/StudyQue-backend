from io import BytesIO

from google.genai import types


# ------------------------------------------------
# Supported image MIME types
# ------------------------------------------------

ALLOWED_IMAGE_MIMES = {
    "image/png",
    "image/jpeg",
    "image/webp",
    "image/heic",
    "image/heif"
}


# OCR is resolution-hungry in the wrong direction: a phone camera
# photo (4000x3000, several MB) makes both the upload and the vision
# call slow, while the model reads a textbook page just as well at
# 1600px. Shrink anything larger than that to a JPEG before it reaches
# Gemini. Pillow is imported lazily so a missing install can never
# break image analysis - and any failure at all falls back to the
# original bytes. HEIC/HEIF are passed through untouched: Pillow
# cannot decode them without the pillow-heif plugin, but Gemini
# accepts them natively.
OCR_MAX_DIMENSION = 1600
OCR_JPEG_QUALITY = 82


def _shrink_for_ocr(image_bytes, mime_type):
    """(bytes, mime) for Gemini: downscaled JPEG when useful.

    Returns the original bytes + mime unchanged when the image is
    already small enough, when Pillow is unavailable, when the format
    is HEIC/HEIF, or when anything at all goes wrong.
    """
    if mime_type in ("image/heic", "image/heif"):
        return image_bytes, mime_type
    try:
        from PIL import Image
    except Exception:
        return image_bytes, mime_type
    try:
        with Image.open(BytesIO(image_bytes)) as image:
            width, height = image.size
            if max(width, height) <= OCR_MAX_DIMENSION:
                return image_bytes, mime_type
            image.thumbnail(
                (OCR_MAX_DIMENSION, OCR_MAX_DIMENSION),
                Image.LANCZOS,
            )
            if image.mode in ("RGBA", "LA", "P"):
                rgba = image.convert("RGBA")
                background = Image.new("RGB", image.size, (255, 255, 255))
                background.paste(rgba, mask=rgba.split()[3])
                image = background
            elif image.mode != "RGB":
                image = image.convert("RGB")
            buffer = BytesIO()
            image.save(buffer, format="JPEG", quality=OCR_JPEG_QUALITY)
            shrunk = buffer.getvalue()
            if not shrunk or len(shrunk) >= len(image_bytes):
                return image_bytes, mime_type
            return shrunk, "image/jpeg"
    except Exception:
        return image_bytes, mime_type


# ------------------------------------------------
# Extract study content from image
# ------------------------------------------------

def extract_image_text(
    image_bytes,
    mime_type,
    client,
    model_name
):
    """
    Use Gemini vision to extract educational content
    from an uploaded image.

    The returned text becomes the source material
    for the existing RAG pipeline.
    """

    if mime_type not in ALLOWED_IMAGE_MIMES:

        raise ValueError(
            "Unsupported image type. "
            "Please upload PNG, JPG, JPEG, WEBP, "
            "HEIC or HEIF."
        )


    if not image_bytes:

        raise ValueError(
            "The uploaded image is empty."
        )


    # ------------------------------------------------
    # Image input
    # ------------------------------------------------

    # Shrink oversized photos first: the vision call is far quicker on
    # a 1600px JPEG than on a multi-MB camera original, and small images
    # pass through untouched.
    image_bytes, mime_type = _shrink_for_ocr(image_bytes, mime_type)

    image_part = types.Part.from_bytes(

        data=image_bytes,

        mime_type=mime_type
    )


    # ------------------------------------------------
    # Prompt
    # ------------------------------------------------

    prompt = """
You are processing an image for StudyQue.

Extract the study-related information contained
in this image.

The image may contain:

- Printed text
- Handwritten notes
- Headings
- Definitions
- Lists
- Tables
- Mathematical content
- Diagrams
- Charts
- Labels
- Formulas
- English text
- Urdu text
- Arabic text
- Mixed English, Urdu and Arabic text

Requirements:

1. Transcribe readable text accurately.
2. Preserve important headings and structure.
3. Preserve important numbers and formulas.
4. For diagrams or charts, describe the educational
   information they communicate.
5. Do not invent information that cannot be read
   or understood from the image.
6. Preserve Urdu and Arabic text in their original
   scripts whenever possible.
7. Preserve English technical terms when they appear.
8. Return plain text only.
9. Do not use Markdown.
10. Do not mention these instructions.
"""


    # ------------------------------------------------
    # Gemini request
    # ------------------------------------------------

    config_kwargs = {
        "temperature": 0,
        "max_output_tokens": 4096,
    }
    try:
        config_kwargs["thinking_config"] = types.ThinkingConfig(
            thinking_level="low"
        )
    except Exception:
        pass

    response = client.models.generate_content(

        model=model_name,

        contents=[
            prompt,
            image_part
        ],

        config=types.GenerateContentConfig(**config_kwargs)
    )


    if not response or not response.text:

        raise RuntimeError(
            "Gemini could not extract readable "
            "study content from the image."
        )


    return response.text.strip()