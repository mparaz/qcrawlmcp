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
from datetime import date
from typing import List, Tuple

# Ensure lancedb is available
try:
    import lancedb
except ImportError:
    print("[!] lancedb package is missing. Please run with: uv run match_questions.py", file=sys.stderr)
    sys.exit(1)

# Configuration Constants
OLLAMA_HOST = "http://localhost:11434"
EMBED_MODEL = "nomic-embed-text"

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DB_URI = os.path.join(SCRIPT_DIR, ".lancedb")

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
    Fetch embeddings in batch from Ollama using the /api/embed endpoint.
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
    except Exception as e:
        print(f"\n[!] Error generating embeddings from Ollama: {e}", file=sys.stderr)
        sys.exit(1)

# --- Parsers ---
def parse_questions_file(filepath: str) -> List[Tuple[str, str]]:
    """
    Parse a Quora questions markdown file.
    Extracts question titles and URLs from list items.
    Returns: a list of tuples (question_title, question_url)
    """
    if not os.path.exists(filepath):
        print(f"[!] Error: Questions file not found: {filepath}", file=sys.stderr)
        sys.exit(1)

    print(f"[+] Reading questions from {filepath}...")
    questions = []
    
    # Regex to capture Markdown list items: - [Title](URL)
    pattern = re.compile(r'^-\s+\[(.*?)\]\((.*?)\)', re.MULTILINE)
    
    with open(filepath, 'r', encoding='utf-8') as f:
        content = f.read()
        
    for match in pattern.finditer(content):
        title = match.group(1).strip()
        url = match.group(2).strip()
        questions.append((title, url))
        
    print(f"[+] Loaded {len(questions)} questions.")
    return questions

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

# --- Matchmaking Core ---
def match_questions(questions_path: str, table_name: str, threshold: float, limit: int, output_path: str):
    """
    Cross-reference a questions list against a specific indexed answers table in LanceDB.
    Prints the top semantic matches and optionally saves a report to a markdown file.
    """
    if not check_ollama():
        print(f"[!] Error: Ollama is not running on {OLLAMA_HOST}.", file=sys.stderr)
        sys.exit(1)

    db = lancedb.connect(DB_URI)
    available_tables = get_available_tables(db)

    # Resolve table name if not provided
    if not table_name:
        if len(available_tables) == 1:
            table_name = available_tables[0]
            print(f"[+] Defaulting to database table: '{table_name}'")
        elif len(available_tables) == 0:
            print("[!] Error: No tables exist in the database. Please run rag_search.py first.", file=sys.stderr)
            sys.exit(1)
        else:
            print("[!] Error: Multiple tables exist. Please specify --table.", file=sys.stderr)
            print(f"    Available tables: {available_tables}", file=sys.stderr)
            sys.exit(1)

    if table_name not in available_tables:
        print(f"[!] Error: Table '{table_name}' does not exist.", file=sys.stderr)
        print(f"    Available tables: {available_tables}", file=sys.stderr)
        sys.exit(1)

    # Parse target questions
    questions = parse_questions_file(questions_path)
    if not questions:
        print("[!] No questions found to match.", file=sys.stderr)
        return

    table = db.open_table(table_name)
    
    print(f"[+] Comparing questions against table '{table_name}' using semantic similarity...")
    batch_size = 16
    matches = []
    total = len(questions)

    for idx in range(0, total, batch_size):
        batch = questions[idx : idx + batch_size]
        titles = [q[0] for q in batch]
        
        # Display progress
        sys.stdout.write(f"\r    Processing: {min(idx + batch_size, total)}/{total} questions matched...")
        sys.stdout.flush()

        # Generate vectors in batch
        embeddings = get_embeddings_batch(titles)
        
        # Perform similarity lookup
        for (q_title, q_url), emb in zip(batch, embeddings):
            # Query LanceDB table for closest matching answer vector
            search_results = table.search(emb).metric("cosine").limit(limit).to_list()
            
            for rank, res in enumerate(search_results, 1):
                distance = res.get("_distance", 1.0)
                similarity = (1.0 - distance) * 100
                
                # We save all matches for filtering/sorting later
                matches.append({
                    "similarity": similarity,
                    "rank": rank,
                    "question_title": q_title,
                    "question_url": q_url,
                    "answer_title": res["title"],
                    "answer_url": res["url"],
                    "answer_snippet": res["text"]
                })
    print("\n[+] Done matching.")

    # Sort matches by similarity score descending
    matches.sort(key=lambda x: x["similarity"], reverse=True)

    # Filter out matches below threshold
    filtered_matches = [m for m in matches if m["similarity"] >= threshold]

    # Display matches in terminal
    print(f"\n=== TOP SEMANTIC MATCHES (Threshold: {threshold}%) ===")
    if not filtered_matches:
        print("    No matches found above the specified similarity threshold.")
    else:
        for idx, match in enumerate(filtered_matches, 1):
            print(f"\n{idx}. [Score: {match['similarity']:.2f}%]")
            print(f"   Question: {match['question_title']}")
            print(f"   URL:      {match['question_url']}")
            print(f"   Answer:   {match['answer_title']}")
            print(f"   URL:      {match['answer_url']}")

    # Write report if requested
    if output_path and filtered_matches:
        print(f"\n[+] Saving report to {output_path}...")
        today = date.today().strftime('%Y-%m-%d')
        
        # Determine display names
        q_name = os.path.basename(questions_path).replace("_quora_questions.md", "").replace("_", " ").title()
        ans_name = table_name.replace("_", " ").title()
        
        lines = [
            f"# Semantic Matches: {q_name} Questions vs {ans_name} Answers\n",
            f"Generated on {today} using LanceDB vector search and Ollama `nomic-embed-text`.\n",
            f"Total matches above threshold ({threshold}%): **{len(filtered_matches)}**\n",
            "\n---\n"
        ]
        
        for idx, m in enumerate(filtered_matches, 1):
            snippet = m["answer_snippet"].replace("\n", " ").strip()
            if len(snippet) > 280:
                snippet = snippet[:280] + "..."
                
            lines.append(
                f"### {idx}. [Score: {m['similarity']:.2f}%] {m['question_title']}\n"
                f"*   **Question Link:** [{m['question_title']}]({m['question_url']})\n"
                f"*   **Your Closest Answer:** [{m['answer_title']}]({m['answer_url']})\n"
                f"*   **Excerpt:** *\"{snippet}\"*\n"
                "\n---\n"
            )
            
        with open(output_path, 'w', encoding='utf-8') as f:
            f.writelines(lines)
        print(f"[+] Output saved successfully.")

# --- Main Entry ---
def main():
    parser = argparse.ArgumentParser(description="Cross-reference a Quora questions list against an indexed answers database.")
    parser.add_argument("--questions", type=str, required=True, help="Path to your questions markdown file")
    parser.add_argument("--table", type=str, help="Specific LanceDB table to compare against (defaults to the only table)")
    parser.add_argument("--threshold", type=float, default=50.0, help="Similarity percentage threshold (default: 50.0)")
    parser.add_argument("--limit", type=int, default=1, help="Max answers to return per question (default: 1)")
    parser.add_argument("--output", type=str, help="Path to save markdown matches report (optional)")

    args = parser.parse_args()

    match_questions(args.questions, args.table, args.threshold, args.limit, args.output)

if __name__ == "__main__":
    main()
