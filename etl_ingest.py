import argparse
import concurrent.futures
import logging
import os
import re
import time
from html.parser import HTMLParser
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urljoin, urlparse

import httpx
import psycopg
from dotenv import load_dotenv
from langchain_google_genai import GoogleGenerativeAIEmbeddings
from pgvector.psycopg import register_vector
from psycopg.types.json import Jsonb
from tenacity import retry, stop_after_attempt, wait_exponential

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("edgeline-etl")

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/edgeline2027")
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")
EMBEDDING_MODEL = "models/gemini-embedding-001"
EMBEDDING_DIMENSIONS = 768
EMBEDDING_BATCH_SIZE = 20
EMBEDDING_REQUESTS_PER_MINUTE = 80
OFFICIAL_HOSTS = {"edgelineexpo.com", "www.edgelineexpo.com"}
MAX_SOURCE_PAGE_CHARS = 40000
KNOWLEDGE_BASE_DIR = Path(__file__).parent / "data" / "knowledge_base"

PROVIDED_DOCUMENTS = (
    ("stall-packages.md", "Edgeline 2027 Stall Packages PDF", "Stall Packages"),
    ("expo-brochure.md", "Edgeline Engineering and Innovation Expo brochure PDF", "Expo Overview"),
    (
        "autonomous-exhibit.md",
        "AI-Powered Autonomous Exhibit at Edgeline Engineering and Innovation Exhibition 2027 PDF",
        "Autonomous Exhibit",
    ),
    ("booked-stall-layout.md", "Exhibition Layout / Booked Stalls PDF", "Exhibition Layout"),
)

SITE_SOURCES = [
    ("home", "https://edgelineexpo.com/"),
    ("about", "https://edgelineexpo.com/about/"),
    ("categories", "https://edgelineexpo.com/categories/"),
    ("automotive-electric-mobility", "https://edgelineexpo.com/engineering-category/automotive-and-electric-mobility/"),
    ("electronics-embedded-telecommunications", "https://edgelineexpo.com/engineering-category/electronics-embedded-systems-and-telecommunications/"),
    ("hydrogen-clean-energy", "https://edgelineexpo.com/engineering-category/hydrogen-and-clean-energy/"),
    ("mechanical-manufacturing", "https://edgelineexpo.com/engineering-category/mechanical-engineering-and-manufacturing/"),
    ("robotics-ai", "https://edgelineexpo.com/engineering-category/robotics-ai-and-intelligent-systems/"),
    ("motorsports-student-innovation", "https://edgelineexpo.com/engineering-category/motorsports-and-student-innovation/"),
    ("startups-corporate-technology", "https://edgelineexpo.com/engineering-category/startups-and-corporate-technology/"),
    ("directory", "https://edgelineexpo.com/directory/"),
    ("faqs", "https://edgelineexpo.com/faqs/"),
    ("visitor-information", "https://edgelineexpo.com/visitor-information/"),
    ("visitor-pricing", "https://edgelineexpo.com/visitor-pricing/"),
    ("ticket-delivery", "https://edgelineexpo.com/ticket-delivery/"),
    ("stall-options", "https://edgelineexpo.com/stall-options-booking/"),
    ("programme", "https://edgelineexpo.com/programme/"),
    ("go-kart", "https://edgelineexpo.com/go-kart/"),
    ("motorsports-arena", "https://edgelineexpo.com/motorsports-arena/"),
    ("college-groups", "https://edgelineexpo.com/college-group-registration/"),
    ("career-connect", "https://edgelineexpo.com/career-connect/"),
    ("sponsorship", "https://edgelineexpo.com/sponsorship/"),
    ("contact", "https://edgelineexpo.com/contact/"),
    ("why-exhibit", "https://edgelineexpo.com/why-exhibit/"),
    ("floor-plan", "https://edgelineexpo.com/floor-plan/"),
    ("covered-stalls", "https://edgelineexpo.com/covered-stalls/"),
    ("open-stalls", "https://edgelineexpo.com/open-stalls/"),
    ("news", "https://edgelineexpo.com/news-announcements/"),
    ("autonomous-exhibit", "https://edgelineexpo.com/autonomous-exhibit/"),
]

LEGACY_SAMPLE_EXHIBITORS = (
    "Tata Motors EV",
    "KPIT Technologies",
    "Praj Industries CleanTech",
    "Bharat Forge Robotics",
    "Sterlite IoT Systems",
    "COEP Octane Racing",
)
LEGACY_SAMPLE_SCHEDULE_CODES = (
    "DAY1-KEY-01",
    "DAY1-EV-02",
    "DAY2-HYD-01",
    "DAY3-ROB-01",
    "DAY4-IOT-01",
    "DAY5-KART-01",
    "DAY5-KART-02",
)
LEGACY_SAMPLE_PASS_CODES = (
    "EDGE27-VIP-8841",
    "EDGE27-DEL-4412",
    "EDGE27-STU-1099",
)

embedder = GoogleGenerativeAIEmbeddings(
    model=EMBEDDING_MODEL,
    google_api_key=GOOGLE_API_KEY,
)


class WebsiteDocument(NamedTuple):
    source_doc: str
    source_ref: str
    topic: str
    text: str


def load_provided_documents() -> list[WebsiteDocument]:
    documents: list[WebsiteDocument] = []
    for filename, title, topic in PROVIDED_DOCUMENTS:
        path = KNOWLEDGE_BASE_DIR / filename
        if not path.is_file():
            raise FileNotFoundError(f"Required organizer-provided knowledge file is missing: {path}")
        text = path.read_text(encoding="utf-8").strip()
        if not text:
            raise ValueError(f"Organizer-provided knowledge file is empty: {path}")
        documents.append(
            WebsiteDocument(
                source_doc=f"organizer-provided/{path.stem}",
                source_ref=f"Organizer-provided PDF: {title}",
                topic=f"Organizer-provided: {topic}",
                text=f"Source document: {title}\n{text}",
            )
        )
    return documents


class VisibleTextParser(HTMLParser):
    _ignored_tags = {"script", "style", "noscript", "svg", "form", "button", "nav", "footer", "iframe"}
    _void_tags = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
    _block_tags = {
        "article", "blockquote", "br", "dd", "div", "dl", "dt", "h1", "h2", "h3", "h4", "h5", "h6",
        "li", "main", "ol", "p", "section", "table", "td", "th", "tr", "ul",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._ignored_stack: list[str] = []
        self._link_stack: list[str] = []
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._ignored_stack:
            if tag not in self._void_tags:
                self._ignored_stack.append(tag)
            return
        if tag in self._ignored_tags:
            self._ignored_stack.append(tag)
            return
        if tag in self._block_tags:
            self._parts.append("\n")
        if tag == "a":
            self._link_stack.append(dict(attrs).get("href") or "")

    def handle_endtag(self, tag: str) -> None:
        if self._ignored_stack:
            if tag in self._ignored_stack:
                index = len(self._ignored_stack) - 1 - self._ignored_stack[::-1].index(tag)
                del self._ignored_stack[index:]
            return
        if tag == "a" and self._link_stack:
            href = self._link_stack.pop()
            absolute_url = urljoin("https://edgelineexpo.com/", href)
            if urlparse(absolute_url).hostname in OFFICIAL_HOSTS:
                self._parts.append(f" ({absolute_url})")
        if tag in self._block_tags:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._ignored_stack and data.strip():
            self._parts.append(data)

    def text(self) -> str:
        lines = [
            re.sub(r"\s+", " ", line).strip()
            for line in "".join(self._parts).splitlines()
        ]
        return "\n".join(line for line in lines if line)


def parse_official_page(html: str) -> str:
    parser = VisibleTextParser()
    parser.feed(html)
    parser.close()
    return parser.text()


def fetch_official_site_documents() -> list[WebsiteDocument]:
    documents: list[WebsiteDocument] = []
    with httpx.Client(
        timeout=30.0,
        follow_redirects=True,
        headers={"User-Agent": "EdgelineConciergeKnowledgeSync/1.0"},
    ) as client:
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
            requests = {
                executor.submit(client.get, url): (key, url)
                for key, url in SITE_SOURCES
            }
            for future in concurrent.futures.as_completed(requests):
                key, requested_url = requests[future]
                try:
                    response = future.result()
                    response.raise_for_status()
                    if urlparse(str(response.url)).hostname not in OFFICIAL_HOSTS:
                        raise ValueError(f"redirected outside the official website: {response.url}")
                    if response.headers.get("content-type", "").split(";")[0].strip() != "text/html":
                        raise ValueError("response was not an HTML page")
                    text = parse_official_page(response.text)[:MAX_SOURCE_PAGE_CHARS]
                    if not text:
                        raise ValueError("page contained no visible text")
                except Exception as exc:
                    raise RuntimeError(f"Could not ingest official source {requested_url}: {exc}") from exc

                documents.append(
                    WebsiteDocument(
                        source_doc=f"edgelineexpo.com/{key}",
                        source_ref=str(response.url),
                        topic=key.replace("-", " ").title(),
                        text=f"Official source: {response.url}\n{text}",
                    )
                )

    return sorted(documents, key=lambda document: document.source_doc)


def chunk_text(text: str, chunk_size: int = 750, overlap: int = 120) -> list[str]:
    chunks: list[str] = []
    current = ""

    for paragraph in text.splitlines():
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        if len(paragraph) > chunk_size:
            if current:
                chunks.append(current)
                current = ""
            start = 0
            while start < len(paragraph):
                end = start + chunk_size
                chunks.append(paragraph[start:end].strip())
                start = end - overlap
        elif not current:
            current = paragraph
        elif len(current) + len(paragraph) + 1 <= chunk_size:
            current = f"{current}\n{paragraph}"
        else:
            chunks.append(current)
            current = paragraph

    if current:
        chunks.append(current)
    return chunks


@retry(stop=stop_after_attempt(5), wait=wait_exponential(multiplier=2, min=5, max=60))
def get_embeddings_batch(texts: list[str]) -> list[list[float]]:
    return embedder.embed_documents(
        texts,
        output_dimensionality=EMBEDDING_DIMENSIONS,
    )


def ingest_knowledge_sources(
    conn: psycopg.Connection,
    include_official_pages: bool = True,
) -> None:
    provided_documents = load_provided_documents()
    documents = (
        fetch_official_site_documents() if include_official_pages else []
    ) + provided_documents
    records: list[tuple[str, str, str, str]] = []
    for document in documents:
        records.extend(
            (document.source_doc, document.source_ref, document.topic, chunk)
            for chunk in chunk_text(document.text)
        )

    if not records:
        raise RuntimeError("No searchable Edgeline Expo knowledge sources were loaded.")

    embedded_records: list[tuple[str, str, str, str, list[float]]] = []
    window_started_at = time.monotonic()
    requests_in_window = 0
    for start in range(0, len(records), EMBEDDING_BATCH_SIZE):
        batch = records[start : start + EMBEDDING_BATCH_SIZE]
        if requests_in_window + len(batch) > EMBEDDING_REQUESTS_PER_MINUTE:
            wait_seconds = max(0, 60 - (time.monotonic() - window_started_at))
            if wait_seconds:
                logger.info(
                    "Pausing %.0f seconds to stay within the Gemini embedding free-tier rate limit.",
                    wait_seconds,
                )
                time.sleep(wait_seconds)
            window_started_at = time.monotonic()
            requests_in_window = 0
        embeddings = get_embeddings_batch([record[3] for record in batch])
        if len(embeddings) != len(batch):
            raise RuntimeError("The embedding service returned an unexpected number of vectors.")
        requests_in_window += len(batch)
        embedded_records.extend(
            (source_doc, source_ref, topic, chunk, embedding)
            for (source_doc, source_ref, topic, chunk), embedding in zip(batch, embeddings)
        )

    with conn.cursor() as cur:
        if include_official_pages:
            cur.execute("DELETE FROM faqs_embeddings;")
        else:
            cur.execute(
                "DELETE FROM faqs_embeddings WHERE source_doc = ANY(%s);",
                ([document.source_doc for document in provided_documents],),
            )
        for source_doc, source_ref, topic, chunk, embedding in embedded_records:
            cur.execute(
                """
                INSERT INTO faqs_embeddings (
                    source_doc, topic_category, chunk_text, embedding, metadata, updated_at
                )
                VALUES (%s, %s, %s, %s, %s, NOW());
                """,
                (
                    source_doc,
                    topic,
                    chunk,
                    embedding,
                    Jsonb({"source_ref": source_ref}),
                ),
            )
    conn.commit()
    logger.info(
        "Indexed %s chunks from %s official pages and %s organizer-provided documents.",
        len(embedded_records),
        len(documents) - len(provided_documents),
        len(provided_documents),
    )


def remove_legacy_demo_rows(conn: psycopg.Connection) -> None:
    with conn.cursor() as cur:
        cur.execute(
            "DELETE FROM exhibitors WHERE company_name = ANY(%s);",
            (list(LEGACY_SAMPLE_EXHIBITORS),),
        )
        exhibitors_removed = cur.rowcount
        cur.execute(
            "DELETE FROM schedules WHERE event_code = ANY(%s);",
            (list(LEGACY_SAMPLE_SCHEDULE_CODES),),
        )
        schedules_removed = cur.rowcount
        cur.execute(
            "DELETE FROM visitors WHERE pass_code = ANY(%s);",
            (list(LEGACY_SAMPLE_PASS_CODES),),
        )
        passes_removed = cur.rowcount
    conn.commit()
    logger.info(
        "Removed legacy sample rows: %s exhibitors, %s schedule entries, %s visitor passes.",
        exhibitors_removed,
        schedules_removed,
        passes_removed,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--provided-documents-only",
        action="store_true",
        help="Index organizer-provided documents without refreshing official website pages.",
    )
    args = parser.parse_args()
    with psycopg.connect(DATABASE_URL) as connection:
        register_vector(connection)
        ingest_knowledge_sources(
            connection,
            include_official_pages=not args.provided_documents_only,
        )
        if not args.provided_documents_only:
            remove_legacy_demo_rows(connection)
