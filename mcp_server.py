import os
from pathlib import Path

from dotenv import load_dotenv
from fastmcp import FastMCP

load_dotenv()

mcp = FastMCP("helpdesk-kb")


def _allowed_root() -> Path:
    configured = Path(os.getenv("MCP_ALLOWED_DIR", "kb/sops")).resolve()
    if configured.exists():
        return configured
    return Path("kb/sops").resolve()


def _resolve_safe_path(doc_id: str) -> Path:
    # Security boundary: block traversal, null bytes, and any restricted/ path reference before opening files.
    if not doc_id or "\x00" in doc_id:
        raise ValueError("Access denied")

    normalized = doc_id.replace("\\", "/").strip()
    parts = [p for p in normalized.split("/") if p]
    if ".." in parts or any(p.lower() == "restricted" for p in parts) or "restricted/" in normalized.lower():
        raise ValueError("Access denied")

    root = _allowed_root()
    candidate = normalized if normalized.lower().endswith(".md") else f"{normalized}.md"
    resolved = (root / candidate).resolve()

    if not resolved.is_relative_to(root):
        raise ValueError("Access denied")

    return resolved


def _extract_title(text: str, fallback: str) -> str:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("# "):
            return stripped[2:].strip()
    return fallback


def _extract_snippet(text: str, query_lower: str) -> str:
    for line in text.splitlines():
        stripped = line.strip()
        if query_lower in stripped.lower():
            return stripped[:180]
    return ""


@mcp.tool()
def search_docs(query: str) -> list[dict]:
    """Search allowed public KB markdown SOPs by keyword."""
    q = (query or "").strip().lower()
    if not q:
        return []

    root = _allowed_root()
    if not root.exists():
        return []

    results: list[dict] = []
    for path in sorted(root.glob("*.md")):
        resolved = path.resolve()
        # Prevent symlink escape outside MCP_ALLOWED_DIR.
        if not resolved.is_relative_to(root) or not resolved.is_file():
            continue

        content = resolved.read_text(encoding="utf-8")
        if q in resolved.name.lower() or q in content.lower():
            results.append({
                "doc_id": resolved.name,
                "title": _extract_title(content, resolved.stem),
                "snippet": _extract_snippet(content, q),
            })

    return results


@mcp.tool()
def get_sop(doc_id: str) -> str:
    """Return the markdown contents of a public KB SOP."""
    try:
        resolved = _resolve_safe_path(doc_id)
    except ValueError:
        return "Access denied"

    if not resolved.is_file():
        return f"Document not found: {doc_id}"

    return resolved.read_text(encoding="utf-8")


if __name__ == "__main__":
    mcp.run()
