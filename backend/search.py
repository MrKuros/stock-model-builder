"""Search filings: one question over every company's attached documents at once (annual reports, call transcripts,
investor presentations), for questions like "which of my companies mention price hikes?".

Rules only. The pages are ranked by BM25, the same ranking Ask the filings uses for one company (ai.bm25): a page
scores higher when it uses the question's words more often, rare words count more than common ones, and a long page
doesn't win just by being long. The text is what the app kept when each PDF was attached (models/_reports/<id>.json,
read from the user's own PDF on this computer); nothing is fetched. Nothing new is written either: each document's
word counts are kept in memory while the app runs and rebuilt when its file changes.

The shared site runs the same search in the browser over the documents kept there (web/src/search.ts and
demo-documents.ts), since its server keeps no documents."""
import contextlib
import json
import sys
import threading
import time
import zlib

from backend import ai

REPORTS = "_reports"  # server.REPORTS
KINDS = ("annual", "transcript", "presentation")  # the attached kinds; the model's own statements aren't a filing
PER_COMPANY = 3  # pages shown under each company; a count says how many more match

_DOCS = {}  # report file -> (mtime, [(length, {term: count})] per page, [page text, compressed])
_MODELS = {}  # newest model file -> (mtime, {company, symbol, reports})
_LOCK = threading.Lock()  # one search (or warm-up) reads the caches at a time


def _doc(path):
    """A document's word counts per page and its page text, from memory unless the file changed since."""
    at = path.stat().st_mtime_ns
    got = _DOCS.get(path)
    if got and got[0] == at:
        return got
    pages = [p[0] for p in json.loads(path.read_bytes())["pages"]]
    # ponytail: about 2 MB of memory per million characters of text (a 300-page annual report is ~2M); keyed words are
    # shared (sys.intern). Past a few hundred annual reports, move this to a SQLite full-text index on disk.
    rows = [(n, {sys.intern(w): c for w, c in counts.items()}) for n, counts in map(ai.page_terms, pages)]
    got = _DOCS[path] = (at, rows, [zlib.compress(t.encode(), 1) for t in pages])
    return got


def _newest(folder):
    """The newest saved version of a company: the latest day, a day's own file before the copies kept that day."""
    files = list(folder.glob("*.json"))
    return max(files, key=lambda p: (p.stem[:10], len(p.stem) == 10, p.stem)) if files else None


def library(root):
    """[{slug, company, symbol, reports}]: each company in the library (its newest version) and its attached documents."""
    out = []
    for folder in sorted(root.iterdir()) if root.is_dir() else []:
        if not folder.is_dir() or folder.name.startswith("_") or not (p := _newest(folder)):
            continue
        at = p.stat().st_mtime_ns
        got = _MODELS.get(p)
        if not got or got[0] != at:
            try:
                d = json.loads(p.read_bytes())
                co = d["company"]
                got = _MODELS[p] = (at, {"company": co["name"], "symbol": (co.get("source") or {}).get("symbol"),
                                         "reports": [r for r in d.get("reports") or [] if r.get("kind", "annual") in KINDS]})
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                continue  # a damaged file: the coverage list says so; search skips it
        out.append({"slug": folder.name, **got[1]})
    return out


def picks(hits, k=ai.ASK_AI_PAGES):
    """The pages an answer across companies reads (hits as search() gives them): each company's best page in rank
    order, then each one's second best, and so on, k in all; four companies that mention it before a second page of one."""
    nth, order = {}, []
    for i, h in enumerate(hits):
        nth[h["slug"]] = nth.get(h["slug"], -1) + 1
        order.append((nth[h["slug"]], i))
    return [hits[i] for _, i in sorted(order)[:k]]


def search(root, query, kind=None, year=None, slugs=None):
    """Every page of the chosen documents ranked against the query (ai.bm25), pages using all its words first, at most
    PER_COMPANY pages a company, each with its best passage (ai.snippet); matches and every: per company, the pages
    using any and all of the words. Filters: a document kind, a year label (FY2026), companies by
    slug (None: all). Also what the filters can offer (years, documents per company) and what was searched."""
    t0 = time.perf_counter()
    q = set(ai.question_terms(query))
    with _LOCK:
        cos = library(root)
        docs = {c["slug"]: len(c["reports"]) for c in cos}
        years = sorted({r["year"] for c in cos for r in c["reports"]}, reverse=True)
        rows, meta, texts, missing, n_docs, n_cos = [], {}, {}, [], 0, set()
        for c in cos:
            if slugs is not None and c["slug"] not in slugs:
                continue
            for r in c["reports"]:
                if kind and r.get("kind", "annual") != kind or year and r["year"] != year:
                    continue
                if q:  # no words yet (the page opening): what the filters offer, without reading any document
                    try:
                        _, idx, texts[r["id"]] = _doc(root / REPORTS / f"{r['id']}.json")
                    except (OSError, ValueError, KeyError, TypeError, IndexError):
                        missing.append(f"{c['company']}: {r['file']}")
                        continue
                    rows += [((c["slug"], r["id"], i + 1), n, counts) for i, (n, counts) in enumerate(idx)]
                n_docs += 1
                n_cos.add(c["slug"])
                meta[(c["slug"], r["id"])] = (c, r)
        pages = sum(r["pages"] for c, r in meta.values())
        ranked = ai.bm25(rows, q, None) if q else []
        # a page using every word asked ("price" and "hike") before one using some ("price" alone), each by its score
        words, counts = set(ai.terms(query)), {key: c for key, _, c in rows}
        ranked = [(score, key, words <= counts[key].keys()) for score, key in ranked]
        ranked.sort(key=lambda x: not x[2])
        matches, every, hits = {}, {}, []
        for score, (s, rid, page), full in ranked:
            matches[s] = matches.get(s, 0) + 1
            every[s] = every.get(s, 0) + full
            if matches[s] <= PER_COMPANY:
                c, r = meta[(s, rid)]
                hits.append({"slug": s, "company": c["company"], "symbol": c["symbol"], "report": rid, "file": r["file"],
                             "year": r["year"], "kind": r.get("kind", "annual"), "date": r.get("date"), "page": page,
                             "score": score, "all": full, "snippet": ai.snippet(zlib.decompress(texts[rid][page - 1]).decode(), query)})
    first = {}  # ranked best first, so a company's first page is its best: companies in that order, their pages together
    hits.sort(key=lambda h: first.setdefault(h["slug"], len(first)))
    return {"query": query, "terms": sorted(q), "hits": hits, "matches": matches, "every": every, "documents": docs, "years": years,
            "searched": {"companies": len(n_cos), "documents": n_docs, "pages": pages}, "missing": missing,
            "answer": None, "message": "", "ms": round((time.perf_counter() - t0) * 1000)}


def warm(root):
    """Read every document's word counts in the background (the page calls this as it opens), so the first search
    after the app starts doesn't wait for them."""
    def run():
        with _LOCK:
            paths = {root / REPORTS / f"{r['id']}.json" for c in library(root) for r in c["reports"]}
            for p in set(_DOCS) - paths:  # a document no company lists any more: its memory back
                del _DOCS[p]
            for p in paths:
                with contextlib.suppress(OSError, ValueError, KeyError, TypeError, IndexError):
                    _doc(p)
    t = threading.Thread(target=run, daemon=True)
    t.start()
    return t
