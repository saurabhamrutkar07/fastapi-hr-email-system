"""
Turns what the user gives (screenshots, pasted text, a PDF) into one Source.

Text is always preferred: ~200 tokens and ~30 s, against ~2,000 tokens and
~3.5 minutes for each screenshot on the laptop (7b model). A PDF is read as text first; only a
scanned PDF (pictures of pages, no text inside) is sent as images.
"""
import base64
import io
from dataclasses import dataclass, field

import pypdfium2 as pdfium
from PIL import Image, UnidentifiedImageError

MAX_IMAGES = 4              # screenshots of one post
MAX_PDF_PAGES = 2           # scanned pages sent as images; each costs ~1 minute
MIN_PDF_TEXT = 50           # less text than this = a scanned PDF
MAX_TEXT = 20_000           # same limit as a job description
MAX_PIXELS = 1_500_000      # bigger images are shrunk: fewer tokens, same text
IMAGE_TYPES = (".png", ".jpg", ".jpeg", ".webp")


@dataclass
class Source:
    kind: str                                         # "text", "images", "pdf-text" or "pdf-scan"
    text: str = ""                                    # the words, if we have them (for the grounding check)
    images: list[str] = field(default_factory=list)   # base64 PNGs for the model


def from_text(text: str) -> Source:
    text = text.strip()
    if not text:
        raise ValueError("The text is empty")
    return Source("text", text=text[:MAX_TEXT])


def small_png(image: Image.Image) -> str:
    """Shrink a big image (a tall phone screenshot) and return it as base64 PNG."""
    pixels = image.width * image.height
    if pixels > MAX_PIXELS:
        scale = (MAX_PIXELS / pixels) ** 0.5
        image = image.resize((int(image.width * scale), int(image.height * scale)))
    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode()


def from_images(files: list[tuple[str, bytes]]) -> Source:
    if not 1 <= len(files) <= MAX_IMAGES:
        raise ValueError(f"Send 1 to {MAX_IMAGES} screenshots")
    images = []
    for name, data in files:
        try:
            images.append(small_png(Image.open(io.BytesIO(data))))
        except (UnidentifiedImageError, OSError):
            raise ValueError(f"{name} is not an image we can read")
    return Source("images", images=images)


def from_pdf(name: str, data: bytes) -> Source:
    try:
        pdf = pdfium.PdfDocument(data)
    except pdfium.PdfiumError:
        raise ValueError(f"{name} is not a PDF we can open (damaged or password-protected)")
    try:
        text = "\n".join(page.get_textpage().get_text_range() for page in pdf).strip()
        if len(text) >= MIN_PDF_TEXT:
            return Source("pdf-text", text=text[:MAX_TEXT])
        # Almost no text inside: the pages are pictures, so send them as images
        pages = [pdf[i].render(scale=2).to_pil() for i in range(min(len(pdf), MAX_PDF_PAGES))]
        if not pages:
            raise ValueError(f"{name} has no pages")
        return Source("pdf-scan", images=[small_png(page) for page in pages])
    finally:
        pdf.close()


def from_files(files: list[tuple[str, bytes]]) -> Source:
    """One PDF, or one to four screenshots of the same post."""
    names = [name.lower() for name, _ in files]
    if any(name.endswith(".pdf") for name in names):
        if len(files) != 1:
            raise ValueError("Send one PDF on its own")
        return from_pdf(*files[0])
    bad = [name for name, _ in files if not name.lower().endswith(IMAGE_TYPES)]
    if bad:
        raise ValueError(f"{bad[0]} is not a PDF or an image (png, jpg, webp)")
    return from_images(files)
