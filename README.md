# Quora Crawler via Model Context Protocol (`qcrawlmcp`)

A standalone set of Python tools to crawl Quora answers, rich-text answer bodies, and questions using active browser sessions.

Unlike traditional scraping, this tool uses the **Chrome DevTools MCP** to securely attach to your running Chrome window, clone your session cookies, and extract the user's numeric ID. Once captured, Python performs high-speed GraphQL API queries directly, bypassing the browser to run efficiently outside of any AI agent context.

---

## Prerequisites

1. **Google Chrome** running with the native remote debugging port enabled:
   * **macOS:** Close Chrome completely, then run from your terminal:
     ```bash
     /Applications/Google\ Chrome.app/Contents/MacOS/Google\ Chrome --remote-debugging-port=9222
     ```
   * **Verify:** Open `http://localhost:9222/json` in your browser. You should see a JSON block representing your open tabs.

2. **Active Session:** Make sure you are logged into Quora inside that Chrome session.

---

## Usage (Zero Setup via `uv`)

If you have `uv` installed, you do **not** need to create a virtual environment or run pip install. The capture script uses inline script metadata (PEP 723) to declare its `mcp` dependency, which `uv` will fetch and run automatically in a sandbox.

### Step 1: Capture Headers & User UID
Navigate to the target Quora profile answers or questions page (e.g., `https://www.quora.com/profile/Nick-Nicholas-5`) on Chrome, then run the capture tool using `uv run`:

```bash
uv run standalone_capture.py --slug Nick-Nicholas-5
```

This will automatically:
1. Attach to your Chrome window over port 9222.
2. Navigate the active tab to the profile page and scroll down once to trigger the Quora GraphQL queries.
3. Sniff the network logs to grab your active session credentials and the target user's numeric **UID**.
4. Save everything to a local `headers.json` file.

---

### Step 2: Run the Crawlers
Once `headers.json` is generated, you can run the crawlers. All files will be saved in the script's directory.

#### Sync Answers List (Title & URL only)
Downloads all answer titles and links into `<user_slug>_quora_answers.md`:
```bash
uv run crawl_quora.py --answers
```

#### Sync Answer Bodies (Rich text delta-sync)
Downloads the full rich-text bodies (headers, bold/italic, lists, and inline CDN image links) into `<user_slug>_quora_answer_bodies.md`:
```bash
uv run crawl_quora.py --bodies
```
*Note: This is a **delta-sync** crawler. It cross-references your existing markdown file and only downloads bodies for newly published answers.*

#### Sync Questions List
Downloads a list of all questions asked by the user into `<user_slug>_quora_questions.md`:
```bash
uv run crawl_quora.py --questions
```

---

## Advanced CLI Arguments

The crawlers automatically read `headers.json` for credentials, the target user slug, and the UID. You can override these via the command line:

* `--slug <slug>`: Override the Quora profile URL slug.
* `--uid <uid>`: Override the target profile's numeric UID.
* `--name <prefix>`: Override the output markdown prefix (e.g., `--name nick` outputting to `nick_quora_answers.md`).

Example:
```bash
uv run crawl_quora.py --answers --slug Nick-Nicholas-5 --name nick
```

---

## Local Semantic RAG Search (`rag_search.py`)

Create local vector search indexes using **Ollama** and **LanceDB** to search across different profiles semantically without blowing out your LLM context window.

### 1. Prerequisites & Embedding Engine

By default, the tools rely on a local **Ollama** instance to generate embeddings.

#### Option A: GPU-Accelerated Ollama (Default)
Ensure Ollama is running locally (`http://localhost:11434`) and pull the fast `nomic-embed-text` model:
```bash
ollama pull nomic-embed-text
```

#### Option B: Pure Python CPU-based Embeddings (Alternative)
If you wish to run without the Ollama service, you can modify the `get_embeddings_batch` function in `rag_search.py` and `match_questions.py` to use a CPU-native library:
* **Hugging Face / Sentence-Transformers**:
  Add `sentence-transformers` to your PEP 723 `dependencies` block, and load a model like `all-MiniLM-L6-v2` (dimensions = 384) directly:
  ```python
  from sentence_transformers import SentenceTransformer
  model = SentenceTransformer("all-MiniLM-L6-v2")
  # To generate:
  embeddings = model.encode(texts).tolist()
  ```
  *(Remember to change the `VECTOR_DIM` constant in the scripts to match your model's dimensions, e.g., `384` for `all-MiniLM-L6-v2`)*.

---

### 2. Index your answers into specific tables
You can index multiple users into separate database tables.
```bash
# Index Miguel Paraz (automatically creates a table named 'miguel_paraz'):
uv run rag_search.py index --file miguel_paraz_quora_answer_bodies.md

# Index Alan Kay (forces table name to 'alan_kay'):
uv run rag_search.py index --file alan_kay_quora_answer_bodies.md --table alan_kay
```

### 3. Query the index semantically
```bash
# If only one table exists, it queries it automatically:
uv run rag_search.py query "What is your stance on artificial intelligence?" --limit 2

# Specifying a table:
uv run rag_search.py query "Australian rules football" --table miguel_paraz --limit 3
```

---

## Cross-User Matchmaking (`match_questions.py`)

A standalone CLI tool to cross-reference a list of questions (e.g. Nick Nicholas's) against any indexed writer's answer table in your database to discover questions they are qualified to answer.

```bash
# Match Nick's questions against Miguel's answers (threshold >= 55% similarity):
uv run match_questions.py --questions nick_nicholas_quora_questions.md --table miguel_paraz --threshold 55

# Write matching report directly to a markdown file:
uv run match_questions.py --questions nick_nicholas_quora_questions.md --table miguel_paraz --threshold 55 --output nick_matches.md
```
*(This parses the questions list, embeds them via Ollama in fast GPU-powered batches, queries the vector database, filters out weak matches, and writes a clean, formatted `.md` report complete with URLs and answer excerpts!)*


