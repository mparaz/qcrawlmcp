import urllib.request
import json
import time
import sys
import os
import argparse
from datetime import date

LIST_HASH = "2856084682b6bab7753e60be997ecdc4eaa1b0cace332c89f9e09db2ccfdcafb"
BODY_HASH = "28e392de2fd885ba6962146a8bac8e6ec7c978af89c0d70e56695284efbe8a2b"
LIST_QUERY = 'UserProfileAnswersMostRecent_RecentAnswers_Query'
BODY_QUERY = 'AnswerComponentBaseQuery'

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
HEADERS_JSON_PATH = os.path.join(SCRIPT_DIR, 'headers.json')

def load_captured_data(slug_override=None):
    if not os.path.exists(HEADERS_JSON_PATH):
        return None, None, None
        
    try:
        with open(HEADERS_JSON_PATH, 'r') as f:
            data = json.load(f)
            
        if isinstance(data, dict) and "headers" in data:
            req_headers = data["headers"]
            captured_uid = data.get("uid")
            
            # Infer slug from referer if not overridden
            captured_slug = None
            referer = req_headers.get("referer", "")
            if "/profile/" in referer:
                try:
                    captured_slug = referer.split("/profile/")[1].split("/")[0]
                except Exception:
                    pass
            
            if slug_override:
                req_headers["referer"] = f"https://www.quora.com/profile/{slug_override}/answers"
                
            return req_headers, captured_uid, captured_slug
    except Exception as e:
        print(f"[!] Warning: Error reading headers.json: {e}", file=sys.stderr)
        
    return None, None, None

def parse_title(title_json):
    try:
        p = json.loads(title_json)
        return ' '.join(''.join(sp.get('text', '') for sp in s.get('spans', [])) for s in p.get('sections', [])).strip()
    except Exception:
        return str(title_json).strip()

def parse_rich(t):
    try:
        p = json.loads(t)
        lines = []
        for s in p.get('sections', []):
            stype = s.get('type')
            if stype == 'horizontal-rule':
                lines.append('---')
                continue
            if stype == 'image':
                spans = s.get('spans', [])
                if spans:
                    mods = spans[0].get('modifiers', {})
                    url = mods.get('image') or mods.get('master_url')
                    if url:
                        lines.append(f"![]({url})")
                continue
            if stype == 'hyperlink_embed':
                spans = s.get('spans', [])
                if spans:
                    mods = spans[0].get('modifiers', {})
                    embed = mods.get('embed', {})
                    url = embed.get('url')
                    if url:
                        title = embed.get('title') or url
                        lines.append(f"> [{title}]({url})")
                continue
            if stype == 'yt-embed':
                spans = s.get('spans', [])
                if spans:
                    mods = spans[0].get('modifiers', {})
                    yt = mods.get('yt', {})
                    url = yt.get('url') or mods.get('url') or mods.get('embed', {}).get('url') or ''
                    if url:
                        lines.append(f"> [YouTube video]({url})")
                continue
            
            spans_text = []
            for sp in s.get('spans', []):
                mods = sp.get('modifiers', {})
                text = sp.get('text', '')
                if mods.get('image'):
                    spans_text.append(f"![]({mods['image']})")
                    continue
                if mods.get('embed', {}).get('url'):
                    embed = mods['embed']
                    url = embed['url']
                    title = embed.get('title') or url
                    spans_text.append(f"[{title}]({url})")
                    continue
                if mods.get('link', {}).get('url'):
                    url = mods['link']['url']
                    text = f"[{text}]({url})"
                if mods.get('bold') and mods.get('italic'):
                    text = f"***{text}***"
                elif mods.get('bold'):
                    text = f"**{text}**"
                elif mods.get('italic'):
                    text = f"*{text}*"
                spans_text.append(text)
            
            line_text = ''.join(spans_text)
            if s.get('quoted'):
                line_text = '\n'.join(f"> {l}" for l in line_text.split('\n'))
            lines.append(line_text)
            
        return '\n\n'.join(lines).strip()
    except Exception:
        return str(t or '').strip()

def fetch_answer_list(uid, slug, req_headers):
    print(f"[+] Fetching list of answers for profile: {slug} (UID: {uid})...", flush=True)
    answers = []
    cursor = None
    has_next = True
    page = 0
    
    while has_next:
        payload = {
            'queryName': LIST_QUERY,
            'variables': {'uid': uid, 'first': 100, 'after': cursor, 'answerFilterTid': None},
            'extensions': {'hash': LIST_HASH}
        }
        
        req = urllib.request.Request(
            f"https://www.quora.com/graphql/gql_para_POST?q={LIST_QUERY}",
            data=json.dumps(payload).encode('utf-8'),
            headers=req_headers,
            method='POST'
        )
        
        success = False
        retries = 3
        for attempt in range(retries):
            try:
                # Use a larger timeout (30 seconds) for deep database queries
                with urllib.request.urlopen(req, timeout=30) as response:
                    data = json.loads(response.read().decode('utf-8'))
                    conn = data.get('data', {}).get('user', {}).get('recentPublicAndPinnedAnswersConnection', {})
                    edges = conn.get('edges', [])
                    if not edges:
                        has_next = False
                        success = True
                        break
                    
                    for edge in edges:
                        node = edge.get('node', {})
                        log_url = node.get('logUrl', '')
                        url = 'https://www.quora.com' + log_url.replace('/log', '')
                        title = parse_title(node.get('question', {}).get('title'))
                        aid = node.get('aid')
                        answers.append((url, title, aid))
                    
                    has_next = conn.get('pageInfo', {}).get('hasNextPage', False)
                    cursor = conn.get('pageInfo', {}).get('endCursor')
                    page += 1
                    
                    if page % 5 == 0 or not has_next:
                        print(f"    Page {page}: Crawled {len(answers)} answers so far...", flush=True)
                    
                    success = True
                    time.sleep(0.1)
                    break
            except Exception as e:
                wait_time = (attempt + 1) * 3
                print(f"    [!] Warning: Error fetching list page {page} (attempt {attempt+1}/{retries}): {e}. Waiting {wait_time}s...", flush=True)
                time.sleep(wait_time)
        
        if not success:
            print(f"[!] Critical: Failed to fetch list page {page} after {retries} attempts. Stopping crawl to preserve progress.", flush=True)
            break
            
    print(f"[+] Total answers found in active list: {len(answers)}", flush=True)
    return answers

def fetch_question_list(uid, slug, req_headers):
    print(f"[+] Fetching list of questions for profile: {slug} (UID: {uid})...", flush=True)
    questions = []
    cursor = None
    has_next = True
    page = 0
    
    QUESTIONS_HASH = "3af90ad8f3a28fee7837565ab4e334ad41ab03b1ae32c773cc233d7e4099d7aa"
    QUERY = "UserProfileQuestionsList_Questions_Query"
    
    while has_next:
        payload = {
            'queryName': QUERY,
            'variables': {'uid': uid, 'first': 100, 'after': cursor},
            'extensions': {'hash': QUESTIONS_HASH}
        }
        
        req = urllib.request.Request(
            f"https://www.quora.com/graphql/gql_para_POST?q={QUERY}",
            data=json.dumps(payload).encode('utf-8'),
            headers=req_headers,
            method='POST'
        )
        
        success = False
        retries = 3
        for attempt in range(retries):
            try:
                with urllib.request.urlopen(req, timeout=30) as response:
                    data = json.loads(response.read().decode('utf-8'))
                    conn = data.get('data', {}).get('user', {}).get('recentPublicQuestionsConnection', {})
                    edges = conn.get('edges', [])
                    if not edges:
                        has_next = False
                        success = True
                        break
                    
                    for edge in edges:
                        node = edge.get('node', {})
                        log_url = node.get('url', '')
                        url = 'https://www.quora.com' + log_url if log_url.startswith('/') else log_url
                        title = parse_title(node.get('title'))
                        questions.append((url, title))
                    
                    has_next = conn.get('pageInfo', {}).get('hasNextPage', False)
                    cursor = conn.get('pageInfo', {}).get('endCursor')
                    page += 1
                    
                    if page % 5 == 0 or not has_next:
                        print(f"    Page {page}: Crawled {len(questions)} questions so far...", flush=True)
                    
                    success = True
                    time.sleep(0.1)
                    break
            except Exception as e:
                wait_time = (attempt + 1) * 3
                print(f"    [!] Warning: Error fetching questions page {page} (attempt {attempt+1}/{retries}): {e}. Waiting {wait_time}s...", flush=True)
                time.sleep(wait_time)
        
        if not success:
            print(f"[!] Critical: Failed to fetch questions page {page} after {retries} attempts. Stopping crawl to preserve progress.", flush=True)
            break
            
    print(f"[+] Total questions found in active list: {len(questions)}", flush=True)
    return questions

def run_answers_sync(uid, slug, display, answers_file, req_headers):
    answers_list = fetch_answer_list(uid, slug, req_headers)
    if not answers_list:
        print("[!] Failed to fetch answers list.", flush=True)
        return
        
    today = date.today().strftime('%Y-%m-%d')
    header = (
        f"# {display} - Quora Answers\n\n"
        f"Collected {today} via Quora GraphQL API (`UserProfileAnswersMostRecent_RecentAnswers_Query`).\n"
        f"Total: {len(answers_list)} answers\n\n---\n\n"
    )
    lines = '\n'.join(f'- [{title}]({url})' for url, title, _ in answers_list)
    with open(answers_file, 'w') as f:
        f.write(header + lines + '\n')
    print(f"[+] Output saved to {answers_file} ({len(answers_list)} answers).", flush=True)

def run_questions_sync(uid, slug, display, questions_file, req_headers):
    questions_list = fetch_question_list(uid, slug, req_headers)
    if not questions_list:
        print("[!] Failed to fetch questions list.", flush=True)
        return
        
    today = date.today().strftime('%Y-%m-%d')
    header = (
        f"# {display} - Quora Questions\n\n"
        f"Collected {today} via Quora GraphQL API (`UserProfileQuestionsList_Questions_Query`).\n"
        f"Total: {len(questions_list)} questions\n\n---\n\n"
    )
    lines = '\n'.join(f'- [{title}]({url})' for url, title in questions_list)
    with open(questions_file, 'w') as f:
        f.write(header + lines + '\n')
    print(f"[+] Output saved to {questions_file} ({len(questions_list)} questions).", flush=True)

def run_bodies_sync(uid, slug, display, bodies_file, req_headers):
    existing_urls = set()
    existing_bodies = ""
    
    if os.path.exists(bodies_file):
        print(f"[+] Loading existing answers from: {os.path.basename(bodies_file)}...", flush=True)
        with open(bodies_file, 'r') as f:
            content = f.read()
            
        for line in content.splitlines():
            if line.startswith("## ["):
                try:
                    url = line.rsplit('](', 1)[1].rstrip(')')
                    existing_urls.add(url)
                except Exception:
                    pass
        print(f"    Found {len(existing_urls)} existing answer URLs in file.", flush=True)
        parts = content.split('\n---\n', 1)
        existing_bodies = parts[1].strip() if len(parts) > 1 else ""

    answers_list = fetch_answer_list(uid, slug, req_headers)
    if not answers_list:
        print("[!] Failed to fetch answers list.", flush=True)
        return
        
    new_answers = [a for a in answers_list if a[0] not in existing_urls]
    if not new_answers:
        print("[+] All answer bodies are already up to date!", flush=True)
        save_bodies(new_answers, existing_bodies, len(answers_list), display, bodies_file)
        return
        
    print(f"[+] Found {len(new_answers)} new answers to crawl.", flush=True)
    new_bodies = []
    
    for i, (url, title, aid) in enumerate(new_answers):
        print(f"    [{i+1}/{len(new_answers)}] Fetching: {title[:60]}...", flush=True)
        payload = {
            'queryName': BODY_QUERY,
            'variables': {
                'aid': aid,
                'showActionBarForLoggedOut': False,
                'skipFooter': False,
                'skipMetabar': False
            },
            'extensions': {
                'hash': BODY_HASH
            }
        }
        
        req = urllib.request.Request(
            f"https://www.quora.com/graphql/gql_para_POST?q={BODY_QUERY}",
            data=json.dumps(payload).encode('utf-8'),
            headers=req_headers,
            method='POST'
        )
        
        try:
            with urllib.request.urlopen(req, timeout=10) as response:
                data = json.loads(response.read().decode('utf-8'))
                answer = data.get('data', {}).get('answer', {})
                body_text = parse_rich(answer.get('content', ''))
                new_bodies.append((title, url, body_text))
                time.sleep(0.3)
        except Exception as e:
            print(f"    [!] Error fetching aid {aid}: {e}. Retrying...", flush=True)
            time.sleep(1.5)
            try:
                with urllib.request.urlopen(req, timeout=15) as response:
                    data = json.loads(response.read().decode('utf-8'))
                    answer = data.get('data', {}).get('answer', {})
                    body_text = parse_rich(answer.get('content', ''))
                    new_bodies.append((title, url, body_text))
            except Exception as e2:
                print(f"    [!] Retry failed: {e2}. Stopping crawl to preserve progress.", flush=True)
                break
                
    save_bodies(new_bodies, existing_bodies, len(answers_list), display, bodies_file)

def save_bodies(new_bodies, existing_bodies, total_count, display, bodies_file):
    today = date.today().strftime('%Y-%m-%d')
    header = (
        f"# {display} — Quora Answer Bodies\n\n"
        f"{total_count} answers collected {today} via Quora GraphQL API (`AnswerComponentBaseQuery`).\n"
        f"Includes inline images as CDN URLs.\n\n---\n\n"
    )
    
    new_blocks = []
    for title, url, body_text in new_bodies:
        block = f"## [{title}]({url})\n\n{body_text}"
        new_blocks.append(block)
        
    new_content_block = '\n\n---\n\n'.join(new_blocks)
    
    if new_content_block and existing_bodies:
        final_content = header + new_content_block + '\n\n---\n\n' + existing_bodies + '\n'
    elif new_content_block:
        final_content = header + new_content_block + '\n'
    else:
        final_content = header + existing_bodies + '\n'
        
    with open(bodies_file, 'w') as f:
        f.write(final_content)
    print(f"[+] Successfully saved total of {total_count} answer bodies to {bodies_file}.", flush=True)

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description="Synchronize Quora Answers, Bodies, and Questions.")
    parser.add_argument('--uid', type=int, help="Override numeric Quora UID")
    parser.add_argument('--slug', type=str, help="Override Quora profile URL slug")
    parser.add_argument('--name', type=str, help="Override output filename prefix")
    
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--answers', action='store_true', help="Sync answers list only (links and titles)")
    group.add_argument('--bodies', action='store_true', help="Sync full rich answer bodies (delta sync)")
    group.add_argument('--questions', action='store_true', help="Sync list of all questions asked by the user")
    
    args = parser.parse_args()
    
    # Load dynamically captured headers and metadata
    req_headers, captured_uid, captured_slug = load_captured_data(args.slug)
    
    # Resolve target slug (CLI override > captured headers > Error)
    slug = args.slug if args.slug is not None else captured_slug
    if slug is None:
        print("[!] Error: No target user slug specified.", file=sys.stderr)
        print("    Please run standalone_capture.py --slug <slug> first, or specify --slug <slug> via CLI.", file=sys.stderr)
        sys.exit(1)
        
    # Resolve target UID (CLI override > captured headers > Error)
    uid = args.uid if args.uid is not None else captured_uid
    if uid is None:
        print(f"[!] Error: No target UID specified for slug '{slug}'.", file=sys.stderr)
        print("    Please run standalone_capture.py first to capture it, or specify --uid <uid> via CLI.", file=sys.stderr)
        sys.exit(1)
        
    # Resolve name prefix and display title
    name = args.name if args.name is not None else slug.lower().replace("-", "_")
    display = name.replace("_", " ").title()
    
    # Generate dynamic file paths based on target name
    answers_file = os.path.join(SCRIPT_DIR, f"{name}_quora_answers.md")
    bodies_file = os.path.join(SCRIPT_DIR, f"{name}_quora_answer_bodies.md")
    questions_file = os.path.join(SCRIPT_DIR, f"{name}_quora_questions.md")
    
    if args.answers:
        run_answers_sync(uid, slug, display, answers_file, req_headers)
    elif args.bodies:
        run_bodies_sync(uid, slug, display, bodies_file, req_headers)
    elif args.questions:
        run_questions_sync(uid, slug, display, questions_file, req_headers)
