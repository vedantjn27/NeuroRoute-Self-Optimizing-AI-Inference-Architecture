"""Lazy document parsing with signature checks; source bytes remain in MongoDB."""

import io
from zipfile import ZipFile

from app.rag.settings import RagSettings


def parse(data: bytes, media_type: str, settings: RagSettings) -> str:
    if not data or len(data) > settings.max_upload_bytes:
        raise ValueError("empty_or_oversized_upload")
    if media_type == "text/plain":
        if b"\x00" in data:
            raise ValueError("invalid_text")
        text = data.decode("utf-8-sig")
    elif media_type == "application/pdf":
        if not data.startswith(b"%PDF-"):
            raise ValueError("invalid_pdf_signature")
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data), strict=True)
        if reader.is_encrypted:
            raise ValueError("encrypted_pdf")
        if len(reader.pages) > settings.max_pdf_pages:
            raise ValueError("too_many_pdf_pages")
        parts = []
        extracted = 0
        for page in reader.pages:
            part = page.extract_text() or ""
            extracted += len(part)
            if extracted > settings.max_text_characters:
                raise ValueError("oversized_extracted_text")
            parts.append(part)
        text = "\n".join(parts)
    elif media_type == "application/vnd.openxmlformats-officedocument.wordprocessingml.document":
        if not data.startswith(b"PK"):
            raise ValueError("invalid_docx_signature")
        from docx import Document

        with ZipFile(io.BytesIO(data)) as archive:
            if (
                sum(item.file_size for item in archive.infolist())
                > settings.max_docx_uncompressed_bytes
            ):
                raise ValueError("oversized_docx_archive")
        document = Document(io.BytesIO(data))
        text = "\n".join(p.text for p in document.paragraphs)
    else:
        raise ValueError("unsupported_media_type")
    if not text.strip() or len(text) > settings.max_text_characters:
        raise ValueError("empty_or_oversized_extracted_text")
    return text
