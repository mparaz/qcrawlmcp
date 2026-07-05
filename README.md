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

If you have downloaded a large answers body file (e.g. `miguel_paraz_quora_answer_bodies.md`) and it is too large or expensive to load into an LLM context, you can create a local vector search index using **Ollama** and **LanceDB**.

### 1. Prerequisite: Pull Ollama Embedding Model
Ensure you have the `nomic-embed-text` model installed and Ollama running:
```bash
ollama pull nomic-embed-text
```

### 2. Index your answers
Generate embeddings and build the vector database:
```bash
uv run rag_search.py index --file <your_profile>_quora_answer_bodies.md
```
*(This parses the markdown, extracts each answer block, calls Ollama's embeddings API, and writes them into a serverless database folder at `./.lancedb`)*.

### 3. Query the index semantically
Perform a natural language semantic search over your database:
```bash
uv run rag_search.py query "Explain how you solved the Quora GraphQL pagination" --limit 3
```
This will print out the top matching answers with their similarity scores, direct URLs, and text excerpts!

