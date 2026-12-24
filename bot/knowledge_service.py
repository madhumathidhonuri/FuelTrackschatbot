import logging
import math
import os
import re
import threading
from collections import Counter
from django.conf import settings
from django.db.models import Count, Max
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

logger = logging.getLogger(__name__)

try:
    from pypdf import PdfReader
except ImportError:
    PdfReader = None

_INDEX_LOCK = threading.RLock()
_CACHED_INDEX = None
_CACHED_VERSION = None

_STOPWORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "do", "does",
    "for", "from", "get", "give", "have", "hello", "hey", "hi", "how", "i",
    "in", "is", "it", "me", "my", "of", "on", "or", "our", "please", "send",
    "share", "tell", "thank", "thanks", "that", "the", "their", "them",
    "this", "to", "us", "want", "we", "what", "when", "where", "which",
    "who", "why", "will", "with", "you", "your",
    # Common Tenglish / Tanglish / Hinglish filler words
    "cheppandi", "chepu", "enti", "anti", "ela", "gurinchi", "kavali",
    "pampandi", "undhi", "unayi", "vundhi", "vunnayi", "naku", "mana",
    "sollunga", "sollu", "venum", "evvalavu", "irukku", "iruku", "illa",
    "anuppunga", "eppo", "eppadi", "enna", "unga", "namma", "nandri",
    "batao", "kya", "kaise", "hai", "mera", "meri", "bhejo", "karo",
})


_TOKEN_RE = re.compile(r"[a-z0-9\u0c00-\u0c7f]+")
_WS_RE = re.compile(r"\s+")


def _tokenize(text):
    """Extract lowercase alphanumeric tokens, filtering short/stop words."""
    if not text:
        return []
    tokens = _TOKEN_RE.findall(text.lower())
    return [t for t in tokens if len(t) > 1 and t not in _STOPWORDS]


def _chunk_text(text, chunk_size=550, overlap=80):
    """Split text into clean overlapping chunks at sentence/line boundaries."""
    cleaned = _WS_RE.sub(" ", (text or "")).strip()
    if not cleaned:
        return []
    if len(cleaned) <= chunk_size:
        return [cleaned]

    chunks = []
    start = 0
    total_len = len(cleaned)
    while start < total_len:
        end = min(start + chunk_size, total_len)
        if end < total_len:
            # Prefer breaking at sentence or space boundary
            split_pos = max(
                cleaned.rfind(". ", start, end),
                cleaned.rfind(" ", start, end),
            )
            if split_pos > start + chunk_size // 2:
                end = split_pos + 1
        chunk = cleaned[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= total_len:
            break
        start = max(end - overlap, start + 1)
    return chunks


def _extract_pdf_chunks(media_dir):
    """Read all *.pdf catalog files in media_dir and return structured chunks."""
    chunks = []
    if not PdfReader or not media_dir or not os.path.isdir(media_dir):
        return chunks

    for fname in sorted(os.listdir(media_dir)):
        if not fname.lower().endswith(".pdf"):
            continue
        fpath = os.path.join(media_dir, fname)
        if not os.path.isfile(fpath):
            continue
        try:
            reader = PdfReader(fpath)
            pages_text = []
            for page in reader.pages:
                try:
                    txt = page.extract_text() or ""
                    if txt.strip():
                        pages_text.append(txt)
                except Exception:
                    continue
            full_text = "\n".join(pages_text)
            if not full_text.strip():
                continue

            title_hint = fname.replace("_", " ").replace(".pdf", "")
            for idx, piece in enumerate(_chunk_text(full_text)):
                chunks.append({
                    "source": fname,
                    "source_type": "pdf",
                    "title": title_hint,
                    "chunk_id": f"pdf:{fname}:{idx}",
                    "text": piece,
                    "boost_tokens": set(_tokenize(title_hint)),
                    "weight": 1.0,
                })
        except Exception as err:
            logger.warning("Skipping unreadable PDF '%s': %s", fname, err)
    return chunks


def _extract_db_chunks():
    """Load active FAQEntry and KnowledgeDocument records from the database."""
    chunks = []
    try:
        from bot.models import FAQEntry, KnowledgeDocument

        for faq in FAQEntry.objects.filter(is_active=True).iterator():
            combined = f"Q: {faq.question}\nA: {faq.answer}"
            boost = set(_tokenize(f"{faq.question} {faq.keywords} {faq.category}"))
            chunks.append({
                "source": f"FAQ #{faq.id} ({faq.category})",
                "source_type": "faq",
                "faq_id": faq.id,
                "language": faq.language,
                "title": faq.question[:80],
                "chunk_id": f"faq:{faq.id}",
                "text": combined,
                "boost_tokens": boost,
                "weight": 1.35,  # Curated FAQs rank slightly higher than raw PDF text
            })

        for doc in KnowledgeDocument.objects.filter(is_active=True).iterator():
            title_tokens = set(_tokenize(f"{doc.title} {doc.source_file}"))
            for idx, piece in enumerate(_chunk_text(doc.content)):
                chunks.append({
                    "source": doc.title,
                    "source_type": "doc",
                    "title": doc.title,
                    "chunk_id": f"doc:{doc.id}:{idx}",
                    "text": piece,
                    "boost_tokens": title_tokens,
                    "weight": 1.15,
                })
    except Exception as err:
        # Safe during initial migrations or if DB tables are not yet created
        logger.debug("DB knowledge load skipped: %s", err)
    return chunks


def _build_index():
    """Build an in-memory BM25 index over PDFs, FAQs, and KnowledgeDocuments."""
    media_dir = getattr(settings, "MEDIA_ROOT", None)
    if not media_dir:
        media_dir = os.path.join(settings.BASE_DIR, "media")

    docs = _extract_pdf_chunks(media_dir) + _extract_db_chunks()
    tokenized_docs = []
    df = Counter()

    for doc in docs:
        tokens = _tokenize(doc["text"])
        if doc["boost_tokens"]:
            tokens = tokens + list(doc["boost_tokens"])
        tf = Counter(tokens)
        tokenized_docs.append((doc, tf, len(tokens)))
        for term in tf.keys():
            df[term] += 1

    num_docs = len(tokenized_docs)
    avgdl = (sum(length for _, _, length in tokenized_docs) / num_docs) if num_docs else 1.0

    return {
        "docs": tokenized_docs,
        "df": df,
        "num_docs": num_docs,
        "avgdl": avgdl or 1.0,
    }


def _get_db_version():
    """Lightweight version signature so all Gunicorn workers detect FAQ/Doc updates."""
    try:
        from bot.models import FAQEntry, KnowledgeDocument
        faq_agg = FAQEntry.objects.filter(is_active=True).aggregate(
            cnt=Count("id"), max_upd=Max("updated_at")
        )
        doc_agg = KnowledgeDocument.objects.filter(is_active=True).aggregate(
            cnt=Count("id"), max_upd=Max("updated_at")
        )
        return (
            faq_agg["cnt"],
            faq_agg["max_upd"],
            doc_agg["cnt"],
            doc_agg["max_upd"],
        )
    except Exception:
        return None


def invalidate_knowledge_cache():
    """Clear the cached BM25 index so the next query rebuilds it cleanly."""
    global _CACHED_INDEX, _CACHED_VERSION
    with _INDEX_LOCK:
        _CACHED_INDEX = None
        _CACHED_VERSION = None


def rebuild_knowledge_index():
    """Force-rebuild and return stats about the indexed knowledge base."""
    global _CACHED_INDEX, _CACHED_VERSION
    with _INDEX_LOCK:
        _CACHED_VERSION = _get_db_version()
        _CACHED_INDEX = _build_index()
        return {
            "total_chunks": _CACHED_INDEX["num_docs"],
            "unique_terms": len(_CACHED_INDEX["df"]),
        }


def _get_index():
    global _CACHED_INDEX, _CACHED_VERSION
    current_version = _get_db_version()
    with _INDEX_LOCK:
        if _CACHED_INDEX is None or (current_version is not None and current_version != _CACHED_VERSION):
            _CACHED_VERSION = current_version
            _CACHED_INDEX = _build_index()
        return _CACHED_INDEX


def search_knowledge(query, top_k=3, max_chars=1200, min_score=1.2):
    """
    Retrieve the top_k most relevant knowledge chunks for `query`.
    Returns a list of dicts: [{source, source_type, text, score}, ...].
    """
    q_tokens = _tokenize(query)
    if not q_tokens:
        return []

    index = _get_index()
    num_docs = index["num_docs"]
    if num_docs == 0:
        return []

    df = index["df"]
    avgdl = index["avgdl"]
    k1 = 1.5
    b = 0.75

    scored = []
    q_unique = set(q_tokens)

    for doc, tf, dl in index["docs"]:
        score = 0.0
        matched_terms = 0
        for term in q_unique:
            freq = tf.get(term, 0)
            if freq <= 0:
                continue
            matched_terms += 1
            n_q = df.get(term, 0)
            idf = math.log(1.0 + (num_docs - n_q + 0.5) / (n_q + 0.5))
            denom = freq + k1 * (1.0 - b + b * (dl / avgdl))
            score += idf * ((freq * (k1 + 1.0)) / denom)

        if matched_terms == 0:
            continue

        # Bonus for matching title/keyword boost tokens
        if doc["boost_tokens"]:
            overlap = len(q_unique & doc["boost_tokens"])
            if overlap:
                score += overlap * 1.1

        score *= doc["weight"]
        if score >= min_score:
            scored.append((score, doc))

    if not scored:
        return []

    scored.sort(key=lambda item: item[0], reverse=True)

    results = []
    used_chars = 0
    seen_sources = set()
    for score, doc in scored:
        # Keep diversity across sources when possible
        if len(results) >= top_k:
            break
        snippet = doc["text"]
        if len(snippet) > 750:
            snippet = snippet[:747] + "..."
        if used_chars + len(snippet) > max_chars and results:
            break
        if doc["chunk_id"] in seen_sources:
            continue
        seen_sources.add(doc["chunk_id"])
        results.append({
            "source": doc["source"],
            "source_type": doc["source_type"],
            "text": snippet,
            "score": round(score, 2),
        })
        used_chars += len(snippet)

    return results


def format_knowledge_context(query, top_k=3, max_chars=1800):
    """
    Format retrieved RAG snippets into a compact prompt block for the LLM.
    Returns an empty string if no relevant snippets meet the threshold.
    """
    hits = search_knowledge(query, top_k=top_k, max_chars=max_chars)
    if not hits:
        return ""

    lines = [
        "\n\nRETRIEVED KNOWLEDGE BASE CONTEXT (Use these verified facts if relevant; do not invent specs or prices):"
    ]
    for i, hit in enumerate(hits, 1):
        lines.append(f"[{i}] ({hit['source']}): {hit['text']}")
    return "\n".join(lines)


# Automatically invalidate cache whenever an admin edits FAQs or Documents
def _connect_signals():
    try:
        from bot.models import FAQEntry, KnowledgeDocument

        @receiver(post_save, sender=FAQEntry, weak=False)
        @receiver(post_delete, sender=FAQEntry, weak=False)
        @receiver(post_save, sender=KnowledgeDocument, weak=False)
        @receiver(post_delete, sender=KnowledgeDocument, weak=False)
        def _on_knowledge_change(sender, **kwargs):
            invalidate_knowledge_cache()
    except Exception:
        pass


_connect_signals()
