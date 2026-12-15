"""CVP research module — HoardCore patterns, reimplemented fresh (no dependency).

Per-topic SQLite vault (FTS5), DISCOVER -> INGEST -> RECALL -> EMIT loop with
depth presets, memory-first gate, and [V#N] provenance audit for scripts.
Stdlib only. See spec/spec.md §2.5-2.7, §3.1-3.2 (decisions D16, D29-D33, D49-D50).
"""
import hashlib
import html as html_lib
import re
import sqlite3
import time
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

PRESETS = {
    # runtime class -> (max passes, min distinct sources total, min sources/front)
    "short": (3, 5, 2),
    "standard": (6, 8, 2),
    "deep": (10, 15, 2),
}
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/139 Safari/537.36"


def preset_for_runtime(runtime_seconds, deep=False):
    if deep or runtime_seconds > 360:
        return "deep"
    if runtime_seconds >= 120:
        return "standard"
    return "short"


# ---------------------------------------------------------------- vault
class Vault:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.path))
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS sources(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                url TEXT UNIQUE NOT NULL, title TEXT DEFAULT '', fetched_at REAL);
            CREATE TABLE IF NOT EXISTS chunks(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_id INTEGER NOT NULL REFERENCES sources(id), text TEXT NOT NULL);
            CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(text, content='chunks', content_rowid='id');
            CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN
                INSERT INTO chunks_fts(rowid, text) VALUES (new.id, new.text);
            END;
        """)
        self.db.commit()

    def close(self):
        self.db.close()

    def add_source(self, url, title, texts):
        row = self.db.execute("SELECT id FROM sources WHERE url=?", (url,)).fetchone()
        if row:
            sid = row["id"]
            self.db.execute("UPDATE sources SET fetched_at=?, title=? WHERE id=?",
                            (time.time(), title or "", sid))
            self.db.execute("DELETE FROM chunks WHERE source_id=?", (sid,))
        else:
            cur = self.db.execute("INSERT INTO sources(url,title,fetched_at) VALUES(?,?,?)",
                                  (url, title or "", time.time()))
            sid = cur.lastrowid
        for t in texts:
            if t.strip():
                self.db.execute("INSERT INTO chunks(source_id,text) VALUES(?,?)", (sid, t.strip()))
        self.db.commit()
        return sid

    def sources(self):
        return self.db.execute("SELECT id,url,title,fetched_at FROM sources ORDER BY id").fetchall()

    def source_chunks(self, sid):
        return [r["text"] for r in self.db.execute(
            "SELECT text FROM chunks WHERE source_id=? ORDER BY id", (sid,))]

    def search(self, query, limit=10):
        """FTS5 AND search with whole-word term matching (A10 fix).
        Returns hits with and_hit per hit; confidence is set-relative:
        high only for AND hits in the returned set."""
        terms = re.findall(r"[A-Za-z0-9']+", query)
        if not terms:
            return []
        match = " AND ".join(f'"{t}"' for t in terms)
        try:
            rows = self.db.execute(
                "SELECT c.id, c.source_id, c.text, s.url, bm25(chunks_fts) AS score "
                "FROM chunks_fts JOIN chunks c ON c.id=chunks_fts.rowid "
                "JOIN sources s ON s.id=c.source_id WHERE chunks_fts MATCH ? "
                "ORDER BY score LIMIT ?", (match, max(limit * 3, limit))).fetchall()
        except sqlite3.Error:
            rows = []
        hits = []
        for r in rows:
            and_hit = all(re.search(r"\b" + re.escape(t) + r"\b", r["text"], re.I) for t in terms)
            hits.append({"chunk_id": r["id"], "source_id": r["source_id"], "url": r["url"],
                         "text": r["text"], "score": r["score"], "and_hit": and_hit,
                         "confidence": "low"})
        top_and = [h for h in hits if h["and_hit"]]
        if top_and:
            # set-relative: best AND hit(s) get high, other AND hits medium
            for h in top_and:
                h["confidence"] = "high" if h is top_and[0] else "medium"
        return hits[:limit]

    def memory_saturated(self, query, min_sources):
        """HoardCore memory-first gate (A10/A11 fix): AND hits in at least
        min_sources distinct, non-stale sources. Stale = fetched >90 days ago
        (local:// sources exempt)."""
        import time as _t
        fresh = {r["id"] for r in self.sources()
                 if r["url"].startswith("local://") or (_t.time() - (r["fetched_at"] or 0)) <= 90 * 86400}
        hits = self.search(query, limit=20)
        strong = {h["source_id"] for h in hits if h["and_hit"] and h["source_id"] in fresh}
        return len(strong) >= min_sources

    def stats(self):
        ns = self.db.execute("SELECT COUNT(*) FROM sources").fetchone()[0]
        nc = self.db.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
        return {"sources": ns, "chunks": nc}


# ---------------------------------------------------------------- fetch/parse
class _TextExtractor(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "header", "form", "button"}
    BLOCK = {"p", "div", "section", "article", "li", "h1", "h2", "h3", "h4", "tr", "blockquote"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self._skip = 0
        self._cur = []

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skip += 1
        if tag in self.BLOCK and self._cur:
            self.parts.append(" ".join(self._cur))
            self._cur = []

    def handle_endtag(self, tag):
        if tag in self.SKIP and self._skip:
            self._skip -= 1
        if tag in self.BLOCK and self._cur:
            self.parts.append(" ".join(self._cur))
            self._cur = []

    def handle_data(self, data):
        if not self._skip and data.strip():
            self._cur.append(data.strip())


def html_to_paragraphs(raw_html):
    p = _TextExtractor()
    try:
        p.feed(raw_html)
    except Exception:
        pass
    if p._cur:
        p.parts.append(" ".join(p._cur))
    out = []
    for part in p.parts:
        t = re.sub(r"\s+", " ", html_lib.unescape(part)).strip()
        if len(t) >= 40:
            out.append(t)
    return out


def fetch_url(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 (operator URLs)
        data = r.read(2_000_000)
        ctype = r.headers.get_content_type()
    text = data.decode("utf-8", errors="replace")
    if "html" in ctype or text.lstrip().lower().startswith(("<!doctype", "<html")):
        return html_to_paragraphs(text)
    return [re.sub(r"\s+", " ", text)] if text.strip() else []


def discover(query, limit=5, timeout=20):
    """DuckDuckGo HTML search, Bing fallback. Returns candidate URLs."""
    urls = []
    try:
        q = urllib.parse.quote_plus(query)
        req = urllib.request.Request(f"https://html.duckduckgo.com/html/?q={q}",
                                     headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(1_000_000).decode("utf-8", errors="replace")
        for href in re.findall(r'class="result__a"[^>]*href="([^"]+)"', body):
            u = urllib.parse.urlparse(href)
            qs = urllib.parse.parse_qs(u.query)
            real = qs.get("uddg", [href])[0]
            if real.startswith("http") and real not in urls:
                urls.append(real)
            if len(urls) >= limit:
                return urls
    except Exception:
        pass
    if urls:
        return urls
    try:
        q = urllib.parse.quote_plus(query)
        req = urllib.request.Request(f"https://www.bing.com/search?q={q}",
                                     headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(1_000_000).decode("utf-8", errors="replace")
        for href in re.findall(r'<h2[^>]*><a[^>]*href="(https?://[^"]+)"', body):
            if href not in urls:
                urls.append(href)
            if len(urls) >= limit:
                break
    except Exception:
        pass
    return urls


def ingest_url(vault, url, timeout=20):
    paras = fetch_url(url, timeout=timeout)
    if not paras:
        raise ValueError(f"no readable text extracted from {url}")
    title = url
    return vault.add_source(url, title, paras)


def ingest_path(vault, path):
    p = Path(path)
    text = p.read_text(errors="replace")
    paras = [re.sub(r"\s+", " ", x).strip() for x in re.split(r"\n\s*\n", text)]
    paras = [x for x in paras if len(x) >= 40]
    if not paras:
        raise ValueError(f"no readable paragraphs in {path}")
    return vault.add_source(f"local://{p.name}", p.stem, paras)


# ---------------------------------------------------------------- provenance
def normalize(s):
    s = s or ""
    for a, b in [("—", "-"), ("–", "-"), ("‘", "'"), ("’", "'"), ("“", '"'), ("”", '"')]:
        s = s.replace(a, b)
    return re.sub(r"\s+", " ", s).strip().casefold()


def _fold_quotes(s):
    return (s.replace("“", '"').replace("”", '"').replace("‘", "'").replace("’", "'")
             .replace("—", "-").replace("–", "-"))


def audit_script(script_text, vault, expected_urls=None):
    """Check every [V#N] tag (A5/A6/A8 fix): the normalized quote must appear
    verbatim (substring, whole quote) in the CITED source's chunks. Smart
    quotes and multi-line quotes are folded/handled. Tags in table rows or on
    lines already carrying [E]/[H] fail. expected_urls (spec Source Links,
    in # order) must match the vault's source numbering for cited tags."""
    folded = _fold_quotes(script_text)
    failures = []
    checked = 0
    ordered = [r["id"] for r in vault.sources()]
    num_to_sid = {i + 1: sid for i, sid in enumerate(ordered)}
    urls_by_num = {i + 1: r["url"] for i, r in enumerate(vault.sources())}
    # map match offset to its line for table-row / [E]-[H]-line detection
    def line_of(pos):
        ls = folded.rfind("\n", 0, pos)
        le = folded.find("\n", pos)
        return folded[ls+1: le if le >= 0 else len(folded)]
    for m in re.finditer(r'"([^"]{24,}?)"\s*\[V#(\d+)\]', folded, re.S):
        # reject quotes spanning a blank line (paragraph boundary)
        if "\n\n" in m.group(1):
            continue
        checked += 1
        quote, num = m.group(1), int(m.group(2))
        line = line_of(m.start())
        tag = f"[V#{num}]"
        if line.lstrip().startswith("|"):
            failures.append({"quote": quote[:60], "tag": num, "reason": "tag in table row"})
            continue
        pre = line[:line.rfind(tag)] if tag in line else ""
        if "[E]" in pre or "[H]" in pre:
            failures.append({"quote": quote[:60], "tag": num, "reason": "tag on [E]/[H] line"})
            continue
        sid = num_to_sid.get(num)
        if sid is None:
            failures.append({"quote": quote[:60], "tag": num, "reason": "unmapped source number"})
            continue
        if expected_urls:
            exp = dict(expected_urls).get(num)
            if exp and urls_by_num.get(num) != exp:
                failures.append({"quote": quote[:60], "tag": num,
                                 "reason": f"source mismatch: vault[{num}]={urls_by_num.get(num)} spec={exp}"})
                continue
        qn = normalize(quote)
        if len(qn) < 24:
            failures.append({"quote": quote[:60], "tag": num, "reason": "quote too short after normalization"})
            continue
        if not any(qn in normalize(c) for c in vault.source_chunks(sid)):
            failures.append({"quote": quote[:60], "tag": num, "reason": "quote not in cited source"})
    return {"ok": not failures, "checked": checked, "failures": failures}


# ---------------------------------------------------------------- research loop
def research_loop(vault, fronts, preset="standard", per_pass_timeout=120, discover_limit=5):
    """fronts: {name: query}. Returns grounding dict. Memory-first per front."""
    max_passes, min_total, min_per_front = PRESETS[preset]
    status = {}
    spent_passes = 0
    for name, query in fronts.items():
        status[name] = {"query": query, "saturated": vault.memory_saturated(query, min_per_front),
                        "sources": []}
    for p in range(max_passes):
        spent_passes = p + 1
        pending = [n for n, st in status.items() if not st["saturated"]]
        if not pending:
            break
        t0 = time.time()
        for name in pending:
            if time.time() - t0 > per_pass_timeout:
                break
            q = status[name]["query"]
            for url in discover(q, limit=discover_limit):
                if time.time() - t0 > per_pass_timeout:
                    break
                try:
                    ingest_url(vault, url, timeout=max(5, min(20, int(per_pass_timeout - (time.time() - t0)))))
                except Exception:
                    continue
            hits = vault.search(q, limit=10)
            srcs = sorted({h["url"] for h in hits if h["and_hit"]})
            status[name]["sources"] = srcs
            if len(srcs) >= min_per_front:
                status[name]["saturated"] = True
    for name, st in status.items():
        if not st["sources"]:
            st["sources"] = sorted({h["url"] for h in vault.search(st["query"], limit=10)})
    srcs = vault.sources()
    return {
        "preset": preset, "passes_used": spent_passes,
        "budgets": {"max_passes": max_passes, "min_total_sources": min_total, "min_per_front": min_per_front},
        "fronts": status,
        "sources": [{"n": i + 1, "id": r["id"], "url": r["url"], "title": r["title"]} for i, r in enumerate(srcs)],
        "total_sources": len(srcs),
        "all_saturated": all(st["saturated"] for st in status.values()),
    }


def write_grounding(path, grounding, vault, fronts):
    lines = [f"# Grounding — preset {grounding['preset']}, passes {grounding['passes_used']}", ""]
    for name, st in grounding["fronts"].items():
        lines.append(f"## Front: {name} ({'saturated' if st['saturated'] else 'UNSATURATED'})")
        lines.append(f"Query: {st['query']}")
        hits = vault.search(st["query"], limit=3)
        for h in hits[:2]:
            n = next((s["n"] for s in grounding["sources"] if s["id"] == h["source_id"]), "?")
            lines.append(f'- "{h["text"][:280]}" [V#{n}]')
        lines.append("")
    lines.append("Source Links")
    for s in grounding["sources"]:
        lines.append(f"[#{s['n']}] {s['url']}")
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text("\n".join(lines) + "\n")
    return str(path)


def sha_text(s):
    return hashlib.sha256(s.encode()).hexdigest()
