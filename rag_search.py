# /// script
# dependencies = [
#   "lancedb",
#   "pydantic",
# ]
# ///

import os
import re
import sys
import json
import urllib.request
import urllib.error
import argparse
import warnings
warnings.filterwarnings("ignore", category=DeprecationWarning)
from pydantic import BaseModel, Field
from typing import List

# Ensure lancedb is available
try:
    import lancedb
    from lancedb.pydantic import LanceModel, Vector
except ImportError:
    print("[!] lancedb package is missing. Please run with: uv run rag_search.py", file=sys.stderr)
    sys.exit(1)

# Configuration Constants
OLLAMA_HOST = "http://localhost:11434"
EMBED_MODEL = "nomic-embed-text"
VECTOR_DIM = 768  # nomic-embed-text generates 768-dimensional vectors

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DB_URI = os.path.join(SCRIPT_DIR, ".lancedb")

# --- Schema Definition ---
class AnswerModel(LanceModel):
    """
    Schema for storing Quora answers in LanceDB.
    Inherits from LanceModel which supports vector field definitions.
    """
    title: str
    url: str
    text: str
    vector: Vector(VECTOR_DIM)

# --- Ollama API Helper ---
def check_ollama():
    """Verify that Ollama is running and accessible."""
    try:
        with urllib.request.urlopen(f"{OLLAMA_HOST}/api/tags", timeout=3) as response:
            return True
    except Exception:
        return False

def get_embeddings_batch(texts: List[str]) -> List[List[float]]:
    """
    Fetch embeddings in batch from Ollama using /api/embed.
    """
    url = f"{OLLAMA_HOST}/api/embed"
    payload = {
        "model": EMBED_MODEL,
        "input": texts
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            data = json.loads(response.read().decode("utf-8"))
            return data.get("embeddings", [])
    except urllib.error.URLError as e:
        print(f"\n[!] Connection to Ollama failed: {e.reason}", file=sys.stderr)
        print("    Please ensure Ollama is running and model 'nomic-embed-text' is pulled.", file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(f"\n[!] Error generating embeddings: {e}", file=sys.stderr)
        sys.exit(1)

# --- Parser ---
def parse_markdown(filepath: str):
    """
    Parse Quora answers from markdown files.
    Splits by standard markdown separators '---' and extracts titles, URLs, and bodies.
    """
    if not os.path.exists(filepath):
        print(f"[!] Error: File not found: {filepath}", file=sys.stderr)
        sys.exit(1)

    print(f"[+] Reading {filepath}...")
    with open(filepath, 'r', encoding='utf-8') as f:
        content = f.read()

    # Split contents by markdown horizontal rules: \n\n---\n\n
    blocks = re.split(r'\n+---\n+', content)
    
    # We skip the first block if it is just the markdown header/metadata
    start_index = 0
    if len(blocks) > 0 and not blocks[0].strip().startswith("## "):
        start_index = 1

    parsed_items = []
    # Regex to capture Markdown headers: ## [Title Text](URL)
    header_pattern = re.compile(r'^##\s+\[(.*?)\]\((.*?)\)', re.MULTILINE)

    for i in range(start_index, len(blocks)):
        block = blocks[i].strip()
        if not block:
            continue

        match = header_pattern.match(block)
        if match:
            title = match.group(1).strip()
            url = match.group(2).strip()
            # The body is everything after the header line
            body = block[match.end():].strip()
            if body:
                parsed_items.append({
                    "title": title,
                    "url": url,
                    "text": body
                })
                
    print(f"[+] Successfully parsed {len(parsed_items)} answers.")
    return parsed_items

def get_available_tables(db) -> List[str]:
    """Retrieve available table names in the database robustly."""
    tables = []
    if hasattr(db, "table_names"):
        try:
            tables = db.table_names()
        except Exception:
            pass
    if not tables:
        try:
            res = db.list_tables()
            if hasattr(res, "tables"):
                tables = res.tables
            elif isinstance(res, list):
                tables = res
        except Exception:
            pass
    return [t for t in tables if isinstance(t, str)]

# --- CLI Actions ---
def index_file(filepath: str, table_name: str = None):
    """
    Parse markdown file, generate embeddings via Ollama, and write to LanceDB.
    """
    if not check_ollama():
        print(f"[!] Error: Ollama is not running on {OLLAMA_HOST}.", file=sys.stderr)
        print(f"    Please run 'ollama pull {EMBED_MODEL}' and ensure the service is running.", file=sys.stderr)
        sys.exit(1)

    # Infer table name from filename if not specified
    if not table_name:
        base = os.path.basename(filepath)
        # Strip suffix to get name prefix
        prefix = base.replace("_quora_answer_bodies.md", "").replace("_quora_answers.md", "")
        table_name = prefix.lower().replace("-", "_")

    parsed_data = parse_markdown(filepath)
    if not parsed_data:
        print("[!] No valid answers found to index.", file=sys.stderr)
        return

    # Connect to local database
    db = lancedb.connect(DB_URI)
    
    print(f"[+] Generating embeddings for table '{table_name}'...")
    batch_size = 16
    records = []
    total = len(parsed_data)

    for idx in range(0, total, batch_size):
        batch = parsed_data[idx:idx+batch_size]
        texts = [item["text"] for item in batch]
        
        # Print progress
        sys.stdout.write(f"\r    Progress: {min(idx + batch_size, total)}/{total} answers embedded...")
        sys.stdout.flush()

        embeddings = get_embeddings_batch(texts)
        
        for item, emb in zip(batch, embeddings):
            records.append({
                "title": item["title"],
                "url": item["url"],
                "text": item["text"],
                "vector": emb
            })
    print("\n[+] Embedding generation complete.")

    # Create/overwrite the LanceDB table
    print(f"[+] Saving to LanceDB table '{table_name}'...")
    db.create_table(table_name, schema=AnswerModel, data=records, mode="overwrite")
    print(f"[+] Indexing finished! Local database saved to {DB_URI} (table: '{table_name}')")

def query_database(query_text: str, table_name: str, limit: int):
    """
    Perform semantic vector search on indexed answers using the query string.
    """
    if not check_ollama():
        print(f"[!] Error: Ollama is not running on {OLLAMA_HOST}.", file=sys.stderr)
        sys.exit(1)

    db = lancedb.connect(DB_URI)
    available_tables = get_available_tables(db)

    # Resolve table name
    if not table_name:
        if len(available_tables) == 1:
            table_name = available_tables[0]
            print(f"[+] Defaulting to the only available table: '{table_name}'")
        elif len(available_tables) == 0:
            print("[!] Error: No tables found in the database. Please run 'index' first.", file=sys.stderr)
            sys.exit(1)
        else:
            print("[!] Error: Multiple tables found in the database. Please specify --table.", file=sys.stderr)
            print(f"    Available tables: {available_tables}", file=sys.stderr)
            sys.exit(1)

    if table_name not in available_tables:
        print(f"[!] Error: Table '{table_name}' does not exist in the database.", file=sys.stderr)
        print(f"    Available tables: {available_tables}", file=sys.stderr)
        sys.exit(1)

    # Embed the search query
    query_vector = get_embeddings_batch([query_text])[0]

    # Open table and run similarity query
    table = db.open_table(table_name)
    results = table.search(query_vector).metric("cosine").limit(limit).to_list()

    print(f"\n[+] Top {len(results)} matches in table '{table_name}' for: '{query_text}':\n")
    for i, res in enumerate(results, 1):
        # Cosine distance to similarity percentage
        similarity = (1.0 - res.get("_distance", 1.0)) * 100
        title = res["title"]
        url = res["url"]
        text = res["text"]
        
        # Display first 240 chars of text snippet
        snippet = text.replace("\n", " ").strip()
        if len(snippet) > 240:
            snippet = snippet[:240] + "..."

        print(f"{i}. [Match Score: {similarity:.2f}%] {title}")
        print(f"   URL: {url}")
        print(f"   Excerpt: \"{snippet}\"\n")

# --- Main Entry ---
def main():
    parser = argparse.ArgumentParser(description="Generalized Local CLI RAG Search Tool using Ollama and LanceDB.")
    subparsers = parser.add_subparsers(dest="command", help="Sub-commands")

    # 'index' command
    index_parser = subparsers.add_parser("index", help="Parse and index markdown answer bodies")
    index_parser.add_argument("--file", type=str, required=True, help="Path to your answer bodies markdown file")
    index_parser.add_argument("--table", type=str, help="Specific table name to write to (defaults to filename prefix)")

    # 'query' command
    query_parser = subparsers.add_parser("query", help="Query the semantic search index")
    query_parser.add_argument("text", type=str, help="Search query string")
    query_parser.add_argument("--table", type=str, help="Specific table name to query (required if multiple tables exist)")
    query_parser.add_argument("--limit", type=int, default=3, help="Max matches to return")

    args = parser.parse_args()

    if args.command == "index":
        index_file(args.file, args.table)
    elif args.command == "query":
        query_database(args.text, args.table, args.limit)
    else:
        parser.print_help()

if __name__ == "__main__":
    main()
