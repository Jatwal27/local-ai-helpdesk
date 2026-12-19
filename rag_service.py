from pathlib import Path
from typing import Optional

import chromadb
from pypdf import PdfReader

CHROMA_DIR = "chroma_db"
COLLECTION_NAME = "helpdesk_kb"
KB_ROOT = Path("kb")
CHUNK_SIZE = 700
CHUNK_OVERLAP = 100

_client: Optional[chromadb.PersistentClient] = None


def _get_client() -> chromadb.PersistentClient:
    global _client
    if _client is None:
        _client = chromadb.PersistentClient(path=CHROMA_DIR)
    return _client


def _get_collection():
    # Uses Chroma's default built-in ONNX embedder (all-MiniLM-L6-v2 on CPU) so GPU VRAM stays free for LM Studio.
    return _get_client().get_or_create_collection(
        name=COLLECTION_NAME,
        metadata={"hnsw:space": "cosine"},
    )


def _is_restricted(path: Path) -> bool:
    # Security boundary: never index kb/restricted/ into the vector KB.
    return any(part.lower() == "restricted" for part in path.parts)


def _read_doc_text(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".md":
        return path.read_text(encoding="utf-8", errors="ignore")
    if suffix == ".pdf":
        reader = PdfReader(str(path))
        pages = [page.extract_text() or "" for page in reader.pages]
        return "\n".join(pages)
    return ""


def _chunk_text(text: str, chunk_size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[str]:
    cleaned = text.strip()
    if not cleaned:
        return []
    if len(cleaned) <= chunk_size:
        return [cleaned]

    step = max(1, chunk_size - overlap)
    chunks: list[str] = []
    for start in range(0, len(cleaned), step):
        piece = cleaned[start : start + chunk_size].strip()
        if piece:
            chunks.append(piece)
        if start + chunk_size >= len(cleaned):
            break
    return chunks


def rebuild_index() -> int:
    client = _get_client()
    try:
        client.delete_collection(name=COLLECTION_NAME)
    except Exception:
        pass

    col = _get_collection()
    if not KB_ROOT.exists():
        return 0

    ids: list[str] = []
    documents: list[str] = []
    metadatas: list[dict[str, str]] = []

    for path in sorted(KB_ROOT.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in {".md", ".pdf"}:
            continue
        if _is_restricted(path):
            continue

        text = _read_doc_text(path)
        rel_path = path.relative_to(KB_ROOT).as_posix()
        for idx, chunk in enumerate(_chunk_text(text)):
            ids.append(f"{rel_path}::chunk-{idx}")
            documents.append(chunk)
            metadatas.append({"source_doc": path.name, "rel_path": rel_path})

    if documents:
        col.add(ids=ids, documents=documents, metadatas=metadatas)

    return len(documents)


def retrieve_kb_context(
    query: str,
    top_k: int = 3,
    max_distance: float = 0.65,
) -> tuple[str, list[str]]:
    q = (query or "").strip()
    if not q:
        return "", []

    col = _get_collection()
    if col.count() == 0:
        rebuild_index()
        col = _get_collection()

    total = col.count()
    if total == 0:
        return "", []

    results = col.query(
        query_texts=[q],
        n_results=min(top_k, total),
        include=["documents", "metadatas", "distances"],
    )

    docs = (results.get("documents") or [[]])[0]
    metas = (results.get("metadatas") or [[]])[0]
    dists = (results.get("distances") or [[]])[0]

    excerpts: list[str] = []
    cited_docs: list[str] = []
    for doc, meta, dist in zip(docs, metas, dists):
        if dist is None or dist > max_distance:
            continue
        source = (meta or {}).get("source_doc") or "unknown"
        excerpts.append(f"[{source}]\n{doc}")
        if source not in cited_docs:
            cited_docs.append(source)

    return "\n\n".join(excerpts), cited_docs
