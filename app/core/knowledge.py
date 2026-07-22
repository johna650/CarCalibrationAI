from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from .paths import PROJECT_ROOT


KNOWLEDGE_ROOT = PROJECT_ROOT / "knowledge"
KNOWLEDGE_FILES_ROOT = KNOWLEDGE_ROOT / "files"
KNOWLEDGE_DB_PATH = KNOWLEDGE_ROOT / "knowledge.db"

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}

AUTHORITY_LEVELS = {
    1: "OEM, Bosch, manufacturer or official technical documentation",
    2: "DAMOS, A2L, XDF or directly validated map-definition evidence",
    3: "Reputable technical guide, publication or specialist reference",
    4: "Forum post, community note or informal tuning reference",
    5: "Personal hypothesis, working note or unverified observation",
}


@dataclass(frozen=True)
class ExtractedSection:
    section_index: int
    page_number: int | None
    section_title: str | None
    text: str


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def ensure_knowledge_storage() -> None:
    KNOWLEDGE_FILES_ROOT.mkdir(parents=True, exist_ok=True)
    KNOWLEDGE_ROOT.mkdir(parents=True, exist_ok=True)

    with sqlite3.connect(KNOWLEDGE_DB_PATH) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS documents (
                document_id INTEGER PRIMARY KEY AUTOINCREMENT,
                filename TEXT NOT NULL,
                stored_filename TEXT NOT NULL,
                extension TEXT NOT NULL,
                sha256 TEXT NOT NULL UNIQUE,
                title TEXT,
                source_name TEXT,
                authority_level INTEGER NOT NULL,
                authority_description TEXT NOT NULL,
                notes TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                section_count INTEGER NOT NULL DEFAULT 0,
                character_count INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS sections (
                section_id INTEGER PRIMARY KEY AUTOINCREMENT,
                document_id INTEGER NOT NULL,
                section_index INTEGER NOT NULL,
                page_number INTEGER,
                section_title TEXT,
                text TEXT NOT NULL,
                FOREIGN KEY(document_id)
                    REFERENCES documents(document_id)
                    ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_sections_document
                ON sections(document_id);

            CREATE INDEX IF NOT EXISTS idx_documents_authority
                ON documents(authority_level);
            """
        )

        try:
            connection.execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS sections_fts
                USING fts5(
                    text,
                    section_title,
                    content='sections',
                    content_rowid='section_id'
                )
                """
            )
            connection.executescript(
                """
                CREATE TRIGGER IF NOT EXISTS sections_ai
                AFTER INSERT ON sections BEGIN
                    INSERT INTO sections_fts(
                        rowid, text, section_title
                    )
                    VALUES (
                        new.section_id,
                        new.text,
                        COALESCE(new.section_title, '')
                    );
                END;

                CREATE TRIGGER IF NOT EXISTS sections_ad
                AFTER DELETE ON sections BEGIN
                    INSERT INTO sections_fts(
                        sections_fts,
                        rowid,
                        text,
                        section_title
                    )
                    VALUES (
                        'delete',
                        old.section_id,
                        old.text,
                        COALESCE(old.section_title, '')
                    );
                END;

                CREATE TRIGGER IF NOT EXISTS sections_au
                AFTER UPDATE ON sections BEGIN
                    INSERT INTO sections_fts(
                        sections_fts,
                        rowid,
                        text,
                        section_title
                    )
                    VALUES (
                        'delete',
                        old.section_id,
                        old.text,
                        COALESCE(old.section_title, '')
                    );

                    INSERT INTO sections_fts(
                        rowid, text, section_title
                    )
                    VALUES (
                        new.section_id,
                        new.text,
                        COALESCE(new.section_title, '')
                    );
                END;
                """
            )
        except sqlite3.OperationalError as exc:
            raise RuntimeError(
                "SQLite FTS5 is not available in this Python build."
            ) from exc


def calculate_file_sha256(path: Path) -> str:
    digest = hashlib.sha256()

    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)

    return digest.hexdigest()


def _clean_text(text: str) -> str:
    text = text.replace("\x00", " ")
    text = re.sub(r"\r\n?", "\n", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _chunk_text(
    text: str,
    *,
    page_number: int | None = None,
    section_title: str | None = None,
    target_characters: int = 2200,
    overlap_characters: int = 300,
) -> list[ExtractedSection]:
    clean = _clean_text(text)

    if not clean:
        return []

    paragraphs = [
        paragraph.strip()
        for paragraph in clean.split("\n\n")
        if paragraph.strip()
    ]

    chunks: list[str] = []
    current = ""

    for paragraph in paragraphs:
        candidate = (
            paragraph
            if not current
            else f"{current}\n\n{paragraph}"
        )

        if len(candidate) <= target_characters:
            current = candidate
            continue

        if current:
            chunks.append(current)

        if len(paragraph) <= target_characters:
            current = paragraph
        else:
            start = 0

            while start < len(paragraph):
                end = start + target_characters
                chunks.append(paragraph[start:end])
                start = max(end - overlap_characters, start + 1)

            current = ""

    if current:
        chunks.append(current)

    sections = []

    for index, chunk in enumerate(chunks):
        sections.append(
            ExtractedSection(
                section_index=index,
                page_number=page_number,
                section_title=section_title,
                text=chunk,
            )
        )

    return sections


def _extract_pdf(path: Path) -> list[ExtractedSection]:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError(
            "PDF support requires pypdf. "
            "Install it in the project virtual environment."
        ) from exc

    reader = PdfReader(str(path))
    sections: list[ExtractedSection] = []
    section_index = 0

    for page_index, page in enumerate(reader.pages, start=1):
        page_text = page.extract_text() or ""

        for section in _chunk_text(
            page_text,
            page_number=page_index,
            section_title=f"Page {page_index}",
        ):
            sections.append(
                ExtractedSection(
                    section_index=section_index,
                    page_number=section.page_number,
                    section_title=section.section_title,
                    text=section.text,
                )
            )
            section_index += 1

    return sections


def _extract_docx(path: Path) -> list[ExtractedSection]:
    try:
        from docx import Document
    except ImportError as exc:
        raise RuntimeError(
            "DOCX support requires python-docx. "
            "Install it in the project virtual environment."
        ) from exc

    document = Document(str(path))
    blocks: list[tuple[str | None, str]] = []
    current_title: str | None = None
    current_text: list[str] = []

    for paragraph in document.paragraphs:
        text = paragraph.text.strip()

        if not text:
            continue

        style_name = (
            paragraph.style.name.lower()
            if paragraph.style and paragraph.style.name
            else ""
        )

        if style_name.startswith("heading"):
            if current_text:
                blocks.append(
                    (current_title, "\n\n".join(current_text))
                )
                current_text = []

            current_title = text
        else:
            current_text.append(text)

    if current_text:
        blocks.append((current_title, "\n\n".join(current_text)))

    sections: list[ExtractedSection] = []
    section_index = 0

    for title, text in blocks:
        for section in _chunk_text(
            text,
            section_title=title,
        ):
            sections.append(
                ExtractedSection(
                    section_index=section_index,
                    page_number=None,
                    section_title=title,
                    text=section.text,
                )
            )
            section_index += 1

    return sections


def _extract_text_file(path: Path) -> list[ExtractedSection]:
    text = path.read_text(encoding="utf-8", errors="replace")
    return _chunk_text(text)


def extract_document_sections(path: Path) -> list[ExtractedSection]:
    extension = path.suffix.lower()

    if extension not in SUPPORTED_EXTENSIONS:
        raise ValueError(
            f"Unsupported document extension: {extension}"
        )

    if extension == ".pdf":
        sections = _extract_pdf(path)
    elif extension == ".docx":
        sections = _extract_docx(path)
    else:
        sections = _extract_text_file(path)

    if not sections:
        raise ValueError(
            "No searchable text could be extracted from the document."
        )

    return sections


def ingest_knowledge_document_core(
    source_path: str,
    *,
    title: str | None = None,
    source_name: str | None = None,
    authority_level: int = 3,
    notes: str | None = None,
) -> dict[str, Any]:
    ensure_knowledge_storage()

    path = Path(source_path).expanduser().resolve()

    if not path.is_file():
        raise FileNotFoundError(f"Document not found: {source_path}")

    extension = path.suffix.lower()

    if extension not in SUPPORTED_EXTENSIONS:
        raise ValueError(
            "Supported document types are PDF, DOCX, TXT and Markdown."
        )

    if authority_level not in AUTHORITY_LEVELS:
        raise ValueError("authority_level must be between 1 and 5.")

    sha256 = calculate_file_sha256(path)
    stored_filename = f"{sha256}{extension}"
    stored_path = KNOWLEDGE_FILES_ROOT / stored_filename

    sections = extract_document_sections(path)
    character_count = sum(len(section.text) for section in sections)
    timestamp = utc_now_iso()

    with sqlite3.connect(KNOWLEDGE_DB_PATH) as connection:
        connection.row_factory = sqlite3.Row
        existing = connection.execute(
            """
            SELECT *
            FROM documents
            WHERE sha256 = ?
            """,
            (sha256,),
        ).fetchone()

        if existing is not None:
            return {
                "status": "already_indexed",
                "document": dict(existing),
                "read_only_source": True,
            }

        if not stored_path.exists():
            stored_path.write_bytes(path.read_bytes())

        cursor = connection.execute(
            """
            INSERT INTO documents (
                filename,
                stored_filename,
                extension,
                sha256,
                title,
                source_name,
                authority_level,
                authority_description,
                notes,
                created_at,
                updated_at,
                section_count,
                character_count
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                path.name,
                stored_filename,
                extension,
                sha256,
                title or path.stem,
                source_name,
                authority_level,
                AUTHORITY_LEVELS[authority_level],
                notes,
                timestamp,
                timestamp,
                len(sections),
                character_count,
            ),
        )
        document_id = int(cursor.lastrowid)

        connection.executemany(
            """
            INSERT INTO sections (
                document_id,
                section_index,
                page_number,
                section_title,
                text
            )
            VALUES (?, ?, ?, ?, ?)
            """,
            [
                (
                    document_id,
                    section.section_index,
                    section.page_number,
                    section.section_title,
                    section.text,
                )
                for section in sections
            ],
        )

        connection.commit()

        document = connection.execute(
            """
            SELECT *
            FROM documents
            WHERE document_id = ?
            """,
            (document_id,),
        ).fetchone()

    return {
        "status": "indexed",
        "document": dict(document),
        "stored_path": str(stored_path),
        "read_only_source": True,
    }


def list_knowledge_documents_core() -> dict[str, Any]:
    ensure_knowledge_storage()

    with sqlite3.connect(KNOWLEDGE_DB_PATH) as connection:
        connection.row_factory = sqlite3.Row
        documents = connection.execute(
            """
            SELECT *
            FROM documents
            ORDER BY authority_level ASC, updated_at DESC
            """
        ).fetchall()

    return {
        "document_count": len(documents),
        "documents": [dict(document) for document in documents],
    }


def read_knowledge_document_core(
    document_id: int,
    *,
    include_sections: bool = False,
) -> dict[str, Any]:
    ensure_knowledge_storage()

    with sqlite3.connect(KNOWLEDGE_DB_PATH) as connection:
        connection.row_factory = sqlite3.Row
        document = connection.execute(
            """
            SELECT *
            FROM documents
            WHERE document_id = ?
            """,
            (document_id,),
        ).fetchone()

        if document is None:
            raise KeyError(f"Knowledge document not found: {document_id}")

        result = {"document": dict(document)}

        if include_sections:
            sections = connection.execute(
                """
                SELECT
                    section_id,
                    section_index,
                    page_number,
                    section_title,
                    text
                FROM sections
                WHERE document_id = ?
                ORDER BY section_index ASC
                """,
                (document_id,),
            ).fetchall()
            result["sections"] = [dict(section) for section in sections]

    return result


def _fts_query(user_query: str) -> str:
    tokens = re.findall(r"[A-Za-z0-9_]+", user_query)

    if not tokens:
        raise ValueError("Search query contains no searchable terms.")

    return " OR ".join(f'"{token}"' for token in tokens)


def search_knowledge_core(
    query: str,
    *,
    maximum_results: int = 10,
    maximum_authority_level: int = 5,
) -> dict[str, Any]:
    ensure_knowledge_storage()

    if not query or not query.strip():
        raise ValueError("query must be a non-empty string.")

    if not 1 <= maximum_results <= 50:
        raise ValueError("maximum_results must be between 1 and 50.")

    if maximum_authority_level not in AUTHORITY_LEVELS:
        raise ValueError(
            "maximum_authority_level must be between 1 and 5."
        )

    search_expression = _fts_query(query)

    with sqlite3.connect(KNOWLEDGE_DB_PATH) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            """
            SELECT
                s.section_id,
                s.document_id,
                s.section_index,
                s.page_number,
                s.section_title,
                snippet(
                    sections_fts,
                    0,
                    '[[',
                    ']]',
                    ' … ',
                    28
                ) AS snippet,
                bm25(sections_fts) AS text_score,
                d.filename,
                d.title,
                d.source_name,
                d.authority_level,
                d.authority_description,
                d.sha256
            FROM sections_fts
            JOIN sections AS s
                ON s.section_id = sections_fts.rowid
            JOIN documents AS d
                ON d.document_id = s.document_id
            WHERE
                sections_fts MATCH ?
                AND d.authority_level <= ?
            ORDER BY
                d.authority_level ASC,
                text_score ASC
            LIMIT ?
            """,
            (
                search_expression,
                maximum_authority_level,
                maximum_results,
            ),
        ).fetchall()

    results = []

    for row in rows:
        item = dict(row)
        item["citation"] = {
            "document_id": item["document_id"],
            "filename": item["filename"],
            "page_number": item["page_number"],
            "section_title": item["section_title"],
            "section_index": item["section_index"],
            "sha256": item["sha256"],
        }
        results.append(item)

    return {
        "query": query,
        "maximum_authority_level": maximum_authority_level,
        "result_count": len(results),
        "results": results,
        "persistent_index": str(KNOWLEDGE_DB_PATH),
    }


def read_knowledge_section_core(
    section_id: int,
) -> dict[str, Any]:
    ensure_knowledge_storage()

    with sqlite3.connect(KNOWLEDGE_DB_PATH) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            """
            SELECT
                s.section_id,
                s.document_id,
                s.section_index,
                s.page_number,
                s.section_title,
                s.text,
                d.filename,
                d.title,
                d.source_name,
                d.authority_level,
                d.authority_description,
                d.sha256
            FROM sections AS s
            JOIN documents AS d
                ON d.document_id = s.document_id
            WHERE s.section_id = ?
            """,
            (section_id,),
        ).fetchone()

    if row is None:
        raise KeyError(f"Knowledge section not found: {section_id}")

    result = dict(row)
    result["citation"] = {
        "document_id": result["document_id"],
        "filename": result["filename"],
        "page_number": result["page_number"],
        "section_title": result["section_title"],
        "section_index": result["section_index"],
        "sha256": result["sha256"],
    }
    return result
