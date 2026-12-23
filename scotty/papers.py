"""Engineering papers from the free public indexes, found and read on this computer.

search(): OpenAlex (default) or Semantic Scholar, by words. Only the words searched go out.
open_copies(): Unpaywall's legal free copies of a DOI. Unpaywall asks for a contact email with each request; it comes
  from SCOTTY_CONTACT_EMAIL and is sent only to Unpaywall and OpenAlex (its "polite pool"), never made up.
read(): a paper's full text as Markdown with its sections, figure and table captions: arXiv first (its HTML, then its
  PDF; a paper with no arXiv id is looked for there by its title), then the open copies OpenAlex and Unpaywall list,
  repositories before publishers (publisher sites mostly answer a script with a bot check). A PubMed Central copy is
  read from Europe PMC's open API; a link that answers with a landing page is followed to the PDF its
  citation_pdf_url tag names. PDFs are read in memory and never saved; the text is kept in the temp folder so asking
  for one section again doesn't fetch the paper again.

Gentle with hosts: one request every 3 s to arXiv, as it asks, one a second to Semantic Scholar and to other sites;
429s and 5xxs back off a little and give up after three tries. Optional keys: OPENALEX_API_KEY (free, $1 of calls a
day instead of a shared $0.10) and SEMANTIC_SCHOLAR_API_KEY (free; without it Semantic Scholar is often busy).
"""
from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from difflib import SequenceMatcher
from html.parser import HTMLParser
from pathlib import Path
from typing import NamedTuple

OPENALEX = "https://api.openalex.org"
S2 = "https://api.semanticscholar.org/graph/v1"
UNPAYWALL = "https://api.unpaywall.org/v2/"
ARXIV_API = "https://export.arxiv.org/api/query"
EUROPE_PMC = "https://www.ebi.ac.uk/europepmc/webservices/rest/{}/fullTextXML"
AGENT = "scotty-papers (https://github.com/Highlandmetal/scotty)"
GAP = {"arxiv.org": 3.0, "api.semanticscholar.org": 1.1, "api.openalex.org": 0.12, "api.unpaywall.org": 0.12}  # s; 1 elsewhere
MAX_BYTES = 80_000_000
MIN_WORDS = 800            # less is an abstract page, a cover sheet or a failed conversion
MAX_WORDS = 8000           # one answer; longer papers are read a section at a time
CACHE = Path.home() / ".cache" / "scotty" / "papers"   # the user's own folder, not a shared temp one

ARXIV_URL = re.compile(r"arxiv\.org/(?:abs|pdf|html)/(\d{4}\.\d{4,5}|[a-z-]+(?:\.[a-z]{2})?/\d{7})", re.I)
ARXIV_DOI = re.compile(r"^10\.48550/arxiv\.(.+)$", re.I)
ARXIV_ID = re.compile(r"^(?:arxiv:)?(\d{4}\.\d{4,5}|[a-z-]+(?:\.[a-z]{2})?/\d{7})(?:v\d+)?$", re.I)
DOI = re.compile(r"^(?:doi:|https?://(?:dx\.)?doi\.org/)?(10\.\d{4,9}/\S+)$", re.I)
OPENALEX_ID = re.compile(r"^(?:https://openalex\.org/)?(W\d+)$", re.I)
PMC_ID = re.compile(r"\b(PMC\d{4,})\b", re.I)
CITATION_PDF = re.compile(r"<meta\b[^>]*\bname=[\"']citation_pdf_url[\"'][^>]*>", re.I)
FIGURE = re.compile(r"^(?:Fig\.|Figure|FIG\.|FIGURE)\s*\d+[a-z]?\s*[.:|]")
TABLE = re.compile(r"^(?:Table\s+\d+[a-z]?\s*[.:|]|TABLE\s+[IVXLC\d]+\b)")
CAPTION = re.compile(FIGURE.pattern[1:] + "|" + TABLE.pattern[1:])


class PaperError(Exception):
    pass


class Answer(NamedTuple):
    status: int
    type: str
    body: bytes
    url: str


_last: dict[str, float] = {}


def public(url) -> bool:
    """http(s) to an address on the public internet: a paper link may not reach this machine, the local network or a
    cloud's metadata address."""
    import ipaddress
    import socket
    u = urllib.parse.urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        return False
    try:
        return all(ipaddress.ip_address(a[4][0].split("%")[0]).is_global for a in socket.getaddrinfo(u.hostname, None))
    except (OSError, ValueError):
        return False


class PublicOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not public(newurl):
            raise urllib.error.URLError(f"a redirect to {newurl} was refused: not a public address")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _peer_checked(cls):
    """cls whose connection is refused once open if the address it reached isn't public: the name may have resolved
    to a public address for public() and to a private one a moment later (DNS rebinding)."""
    class Checked(cls):
        def connect(self):
            import ipaddress
            super().connect()
            ip = self.sock.getpeername()[0].split("%")[0]
            if not ipaddress.ip_address(ip).is_global:
                self.close()
                raise OSError(f"{ip} is not a public address")
    return Checked


class _Direct:
    def do_open(self, http_class, req, **kw):
        # a proxy the user set is theirs to trust (its own address is local); a direct connection must reach a public one
        direct = req.host == urllib.parse.urlsplit(req.full_url).netloc
        return super().do_open(_peer_checked(http_class) if direct else http_class, req, **kw)


class PublicHTTP(_Direct, urllib.request.HTTPHandler):
    pass


class PublicHTTPS(_Direct, urllib.request.HTTPSHandler):
    pass


def opener():
    return urllib.request.build_opener(PublicOnly, PublicHTTP, PublicHTTPS)


def get(url, params=None, headers=None, tries=3):
    """One GET, gently: a gap per host and a short backoff on 429 and 5xx. None when the host can't be reached."""
    import truststore                                  # the system's certificates, as quotes.py does
    truststore.inject_into_ssl()
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
    host = urllib.parse.urlsplit(url).hostname or ""
    if not public(url):
        return None
    key = next((d for d in GAP if host == d or host.endswith("." + d)), host)
    for attempt in range(tries):
        wait = _last.get(key, -1e9) + GAP.get(key, 1.0) - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        req = urllib.request.Request(url, headers={"User-Agent": AGENT, **(headers or {})})
        try:
            with opener().open(req, timeout=60) as r:
                return Answer(r.status, r.headers.get("Content-Type", ""), r.read(MAX_BYTES), r.url)
        except urllib.error.HTTPError as e:
            if (e.code != 429 and e.code < 500) or attempt == tries - 1:
                return Answer(e.code, e.headers.get("Content-Type", ""), e.read()[:4000], url)
            try:
                back = float(e.headers.get("Retry-After") or "")
            except ValueError:
                back = 2.0 ** (attempt + 1)
            time.sleep(min(back, 20))
        except (OSError, http.client.HTTPException):
            return None
        finally:
            _last[key] = time.monotonic()
    return None


def why(a):
    if a is None:
        return "no answer"
    return f"{a.status} {a.type.split(';')[0]} from {urllib.parse.urlsplit(a.url).hostname}"


def _json(a, who):
    if a is None or a.status != 200:
        said = a.body[:300].decode("utf-8", "replace") if a is not None and 400 <= a.status < 429 else ""
        raise PaperError(f"{who}: {why(a)} {said}".strip())
    return json.loads(a.body)


# ---------- search ----------

def abstract_of(inverted):
    """OpenAlex ships abstracts as {word: [positions]}; put the words back in order."""
    if not inverted:
        return None
    return " ".join(w for _, w in sorted((p, w) for w, ps in inverted.items() for p in ps))


def arxiv_of(doi, urls):
    if doi and (m := ARXIV_DOI.match(doi)):
        return re.sub(r"v\d+$", "", m.group(1))
    return next((m.group(1) for u in urls if u and (m := ARXIV_URL.search(u))), None)


def _authors(names):
    return names[:3] + (["et al."] if len(names) > 3 else [])


def work(w):
    """An OpenAlex work as a short row."""
    doi = (w.get("doi") or "").removeprefix("https://doi.org/").lower() or None
    locs = w.get("locations") or []
    oa = w.get("open_access") or {}
    return dict(id=w["id"].rsplit("/", 1)[-1], doi=doi, title=w.get("title") or "(untitled)",
                authors=_authors([(a.get("author") or {}).get("display_name") for a in w.get("authorships") or []]),
                year=w.get("publication_year"), venue=((w.get("primary_location") or {}).get("source") or {}).get("display_name"),
                type=w.get("type"), cited_by=w.get("cited_by_count") or 0, open_access=bool(oa.get("is_oa")), pdf=oa.get("oa_url"),
                arxiv=arxiv_of(doi, [u for l in locs for u in (l.get("landing_page_url"), l.get("pdf_url"))]),
                abstract=(abstract_of(w.get("abstract_inverted_index")) or "")[:1500] or None)


def openalex(path, params=None):
    return _json(get(OPENALEX + path, dict(params or {}, mailto=os.environ.get("SCOTTY_CONTACT_EMAIL"),
                                           api_key=os.environ.get("OPENALEX_API_KEY"))), "OpenAlex")


def semantic_scholar(path, params, tries=3):
    key = os.environ.get("SEMANTIC_SCHOLAR_API_KEY")
    a = get(S2 + path, params, {"x-api-key": key} if key else None, tries)
    if a is not None and a.status == 429:
        raise PaperError("Semantic Scholar is busy" + ("" if key else ": without a key it shares one limit with everyone. "
                         "Set SEMANTIC_SCHOLAR_API_KEY (free from semanticscholar.org), or search OpenAlex"))
    return _json(a, "Semantic Scholar")


def s2_row(p):
    ids = p.get("externalIds") or {}
    return dict(id=p.get("paperId"), doi=(ids.get("DOI") or "").lower() or None, title=p.get("title") or "(untitled)",
                authors=_authors([a.get("name") for a in p.get("authors") or []]), year=p.get("year"), venue=p.get("venue") or None,
                cited_by=p.get("citationCount") or 0, open_access=bool(p.get("isOpenAccess")),
                pdf=(p.get("openAccessPdf") or {}).get("url") or None, arxiv=ids.get("ArXiv"),
                abstract=(p.get("abstract") or "")[:1500] or None)


def search(query, limit=10, source="both", since_year=0, open_only=False):
    limit = max(1, min(int(limit), 25))
    if source == "both":
        return both(query, limit, since_year, open_only)
    if source == "openalex":
        flt = ",".join(f for f in (since_year and f"publication_year:>{int(since_year) - 1}", open_only and "is_oa:true") if f)
        j = openalex("/works", {"search": query, "filter": flt or None, "per-page": limit, "select": "id,doi,title,"
                     "publication_year,type,cited_by_count,open_access,primary_location,locations,authorships,abstract_inverted_index"})
        return dict(source="OpenAlex", found=(j.get("meta") or {}).get("count"), papers=[work(w) for w in j.get("results") or []])
    if source == "semantic_scholar":
        j = semantic_scholar("/paper/search", {"query": query, "limit": limit, "year": f"{since_year}-" if since_year else None,
                             "openAccessPdf": "" if open_only else None, "fields": "title,year,venue,citationCount,"
                             "externalIds,openAccessPdf,isOpenAccess,authors,abstract"})
        return dict(source="Semantic Scholar", found=j.get("total"), papers=[s2_row(p) for p in j.get("data") or []])
    raise PaperError("source is both, openalex or semantic_scholar")


def both(query, limit, since_year=0, open_only=False):
    """OpenAlex and Semantic Scholar together: one row a paper (matched by DOI, arXiv id or title), taking turns so
    both indexes show, OpenAlex's row first with what Semantic Scholar adds (its id, a free PDF, the arXiv id). One
    index failing leaves the other's answer, with a note."""
    got, notes = {}, []
    for name, src in (("OpenAlex", "openalex"), ("Semantic Scholar", "semantic_scholar")):
        try:
            got[name] = search(query, limit, src, since_year, open_only)["papers"] if src == "openalex" else \
                [s2_row(p) for p in semantic_scholar("/paper/search", {
                    "query": query, "limit": limit, "year": f"{since_year}-" if since_year else None,
                    "openAccessPdf": "" if open_only else None, "fields": "title,year,venue,citationCount,externalIds,"
                    "openAccessPdf,isOpenAccess,authors,abstract"}, tries=1).get("data") or []]  # busy: no waiting
        except PaperError as e:
            got[name] = []
            notes.append(str(e))
    if not got["OpenAlex"] and not got["Semantic Scholar"] and notes:
        raise PaperError("; ".join(notes))
    rows, index = [], {}

    def keys(r):
        return [k for k in (r.get("doi") and "doi:" + r["doi"], r.get("arxiv") and "arxiv:" + r["arxiv"].lower(),
                            _norm(r.get("title")) and "title:" + _norm(r.get("title"))) if k]
    for r in got["Semantic Scholar"]:
        r["s2_id"] = r.pop("id")
    for pair in zip(got["OpenAlex"] + [None] * len(got["Semantic Scholar"]), got["Semantic Scholar"] + [None] * len(got["OpenAlex"])):
        for r in filter(None, pair):
            same = next((index[k] for k in keys(r) if k in index), None)
            if same is None:
                r["from"] = ["Semantic Scholar" if "s2_id" in r and "id" not in r else "OpenAlex"]
                rows.append(r)
                same = r
            elif same is not r:
                for k, v in r.items():
                    if v and not same.get(k):
                        same[k] = v
                same["from"] = sorted(set(same["from"]) | {"Semantic Scholar" if "s2_id" in r and "id" not in r else "OpenAlex"})
            for k in keys(r):
                index.setdefault(k, same)
    out = dict(source="OpenAlex and Semantic Scholar", papers=rows[:limit])
    if notes:
        out["note"] = "Only one index answered: " + "; ".join(notes)
    return out


# ---------- open copies ----------

def clean_doi(doi):
    m = DOI.match(doi.strip())
    if not m:
        raise PaperError(f"not a DOI: {doi!r} (one looks like 10.1016/j.ijfatigue.2020.105735)")
    return m.group(1).lower()


def unpaywall(doi):
    """Unpaywall's record for a DOI; None when it doesn't know it. Needs SCOTTY_CONTACT_EMAIL."""
    email = os.environ.get("SCOTTY_CONTACT_EMAIL")
    if not email:
        return None
    a = get(UNPAYWALL + urllib.parse.quote(doi, safe="/"), {"email": email})
    return None if a is not None and a.status in (404, 422) else _json(a, "Unpaywall")


def copies(rec):
    """Every free copy in an Unpaywall record, best first."""
    out, seen = [], set()
    for loc in [rec.get("best_oa_location") or {}] + list(rec.get("oa_locations") or []):
        url = loc.get("url_for_pdf") or loc.get("url")
        if url and url not in seen:
            seen.add(url)
            out.append(dict(pdf=loc.get("url_for_pdf"), page=loc.get("url_for_landing_page") or loc.get("url"),
                            version=loc.get("version"), license=loc.get("license"), host=loc.get("repository_institution") or loc.get("host_type"),
                            repository=loc.get("host_type") == "repository"))
    return out


def open_copies(doi):
    doi = clean_doi(doi)
    if not os.environ.get("SCOTTY_CONTACT_EMAIL"):
        return dict(doi=doi, error="Unpaywall asks for a contact email with each request. Ask the user to set "
                    "SCOTTY_CONTACT_EMAIL to their email where Scotty runs (it goes only to Unpaywall and OpenAlex), "
                    "then ask again. Meanwhile read_paper still tries the free copies OpenAlex and arXiv know.")
    rec = unpaywall(doi)
    if rec is None:
        return dict(doi=doi, found=False, note="Unpaywall doesn't know this DOI.")
    return dict(doi=doi, title=rec.get("title"), year=rec.get("year"), open_access=bool(rec.get("is_oa")),
                oa_status=rec.get("oa_status"), copies=copies(rec))


# ---------- text ----------

def _clean(s):
    return re.sub(r"\s+", " ", s).strip()


def _md_table(rows):
    rows = ["| " + " | ".join(c.replace("|", "/") for c in r) + " |" for r in rows if any(r)]
    return "\n".join(rows[:1] + ["|" + "---|" * (rows[0].count(" | ") + 1)] + rows[1:]) if rows else ""


class _El:
    __slots__ = ("tag", "attrs", "kids")

    def __init__(self, tag, attrs):
        self.tag, self.attrs, self.kids = tag, attrs, []

    def classes(self):
        return set((self.attrs.get("class") or "").split())

    def find(self, *tags):
        for k in self.kids:
            if isinstance(k, _El):
                if k.tag in tags:
                    yield k
                yield from k.find(*tags)


class _Tree(HTMLParser):
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = _El("root", {})
        self.open = [self.root]

    def handle_starttag(self, tag, attrs):
        el = _El(tag, dict(attrs))
        self.open[-1].kids.append(el)
        if tag not in self.VOID:
            self.open.append(el)

    def handle_startendtag(self, tag, attrs):
        self.open[-1].kids.append(_El(tag, dict(attrs)))

    def handle_endtag(self, tag):
        for i in range(len(self.open) - 1, 0, -1):
            if self.open[i].tag == tag:
                del self.open[i:]
                break

    def handle_data(self, data):
        self.open[-1].kids.append(data)


SKIP = {"ltx_bibliography", "ltx_page_footer", "ltx_page_header", "ltx_authors", "ltx_dates", "ltx_pagination"}


def _inline(el):
    """Text of an element with each equation as $alttext$."""
    if isinstance(el, str):
        return el
    if el.tag == "math":
        return f"${el.attrs.get('alttext') or ''.join(_inline(c) for c in el.kids)}$"
    if el.tag in ("script", "style", "annotation", "annotation-xml"):
        return ""
    return "".join(_inline(c) for c in el.kids)


def html_to_md(html):
    """arXiv's HTML (LaTeXML): sections, paragraphs, tables and captions; each equation from its alttext."""
    t = _Tree()
    t.feed(html)
    root = next(t.root.find("article"), None) or t.root
    out = []

    def walk(el):
        for c in el.kids:
            if not isinstance(c, _El):
                continue
            cls = c.classes()
            if cls & SKIP or c.tag in ("nav", "header", "footer", "script", "style"):
                continue
            if c.tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
                if text := _clean(_inline(c)):
                    out.append("#" * int(c.tag[1]) + " " + text)
            elif c.tag == "p" or ("ltx_para" in cls and not next(c.find("p", "table", "figure"), None)):
                if text := _clean(_inline(c)):
                    out.append(text)
            elif c.tag == "table" and "ltx_equation" in cls or "ltx_equationgroup" in cls:
                if maths := [m.attrs["alttext"] for m in c.find("math") if m.attrs.get("alttext")]:
                    out.append("$$" + " \\quad ".join(maths) + "$$")
            elif c.tag == "table":
                if table := _md_table([[_clean(_inline(td)) for td in tr.find("td", "th")] for tr in c.find("tr")]):
                    out.append(table)
            elif c.tag == "figcaption":
                if text := _clean(_inline(c)):
                    out.append(f"*{text}*")
            elif c.tag in ("ul", "ol"):
                out.extend(f"- {text}" for li in c.kids if isinstance(li, _El) and li.tag == "li" and (text := _clean(_inline(li))))
            else:
                walk(c)

    walk(root)
    return "\n\n".join(out) + "\n"


def _local(tag):
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _xml_text(el, skip=("fig", "table-wrap", "disp-formula", "list")):
    parts = [el.text or ""]
    for c in el:
        if _local(c.tag) not in skip:
            parts.append(_xml_text(c, skip))
        parts.append(c.tail or "")
    return _clean("".join(parts))


def jats_to_md(xml):
    """A PubMed Central article's JATS XML (Europe PMC's fullTextXML): its body, without the reference list."""
    root = ET.fromstring(xml)
    t = root.find(".//article-title")
    out = [f"# {_xml_text(t)}"] if t is not None else []

    def walk(el, depth):
        for c in el:
            tag = _local(c.tag)
            if tag == "title" and _local(el.tag) == "sec":
                out.append("#" * min(depth, 6) + " " + _xml_text(c))
            elif tag == "sec":
                walk(c, depth + 1)
            elif tag == "p":
                if text := _xml_text(c):
                    out.append(text)
                walk(c, depth)                              # figures, tables and equations set inside a paragraph
            elif tag in ("fig", "table-wrap"):
                label, cap = c.find("label"), c.find("caption")
                out.append(f"*{_xml_text(label) if label is not None else tag}: {_xml_text(cap) if cap is not None else ''}*")
                if table := _md_table([[_xml_text(td) for td in tr if _local(td.tag) in ("td", "th")] for tr in c.iter("tr")]):
                    out.append(table)
            elif tag == "disp-formula":
                tex = next(c.iter("tex-math"), None)
                if tex is not None and tex.text:
                    out.append(f"$${tex.text.strip()}$$")
            elif tag == "list":
                out.extend(f"- {_xml_text(li)}" for li in c if _local(li.tag) == "list-item")
            elif tag not in ("ref-list", "back"):
                walk(c, depth)

    body = root.find(".//body")
    if body is not None:
        walk(body, 1)
    return "\n\n".join(out) + "\n"


PDFIUM = threading.Lock()                          # PDFium is not thread-safe: two PDFs read at once can crash the process


def pdf_to_md(data):
    """A PDF's text by page under "## p. N" headings, so a quote can be found again; running heads and page numbers
    dropped, words hyphenated across lines joined, the first line of each figure or table caption its own paragraph."""
    import pypdfium2 as pdfium
    with PDFIUM:
        pdf = pdfium.PdfDocument(data)
        try:
            pages = [pdf[i].get_textpage().get_text_range().replace("\r", "") for i in range(len(pdf))]
        finally:
            pdf.close()
    counts = Counter(line.strip() for p in pages for line in set(p.splitlines()) if 0 < len(line.strip()) < 120)
    common = {line for line, n in counts.items() if len(pages) >= 3 and n >= 0.6 * len(pages)}
    out = []
    for i, p in enumerate(pages, 1):
        lines = [f"\n{line}\n" if CAPTION.match(line.strip()) else line for line in p.splitlines()
                 if line.strip() not in common and not line.strip().isdigit()]
        text = re.sub(r"-\n(?=[a-z])", "", "\n".join(lines))
        paras = [re.sub(r"\s*\n\s*", " ", para).strip() for para in re.split(r"\n\s*\n", text)]
        if body := "\n\n".join(x for x in paras if x):
            out.append(f"## p. {i}\n\n{body}")
    return "\n\n".join(out) + "\n"


def outline(md):
    """Each heading with its words, and the figure and table captions."""
    sections, figures, tables = [], [], []
    for para in md.split("\n\n"):
        if para.startswith("#"):
            sections.append(dict(heading=para.lstrip("#").strip(), level=len(para) - len(para.lstrip("#")), words=0))
            continue
        if sections:
            sections[-1]["words"] += len(para.split())
        cap = para.strip().strip("*").strip()
        if FIGURE.match(cap):
            figures.append(cap[:300])
        elif TABLE.match(cap):
            tables.append(cap[:300])
    return sections, figures[:80], tables[:80]


def section_of(md, name):
    """The text under the first heading holding name, down to the next heading of its level or above."""
    paras, out, level = md.split("\n\n"), [], 0
    for para in paras:
        n = len(para) - len(para.lstrip("#"))
        if level and n and n <= level:
            break
        if not level and n and name.lower() in para.lower():
            level = n
        if level:
            out.append(para)
    return "\n\n".join(out)


# ---------- finding the full text ----------

def _norm(title):
    return " ".join(re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).split())


def find_arxiv(title):
    """The arXiv id of a preprint whose title matches this one (92% alike after lower-casing, no punctuation)."""
    stop = {"the", "and", "for", "with", "from", "into", "via", "its", "are", "between", "under"}
    words = [w for w in _norm(title).split() if len(w) > 2 and w not in stop][:12]
    if len(words) < 3:
        return None
    a = get(ARXIV_API, {"search_query": " AND ".join(f"ti:{w}" for w in words), "max_results": 5})
    if a is None or a.status != 200:
        return None
    atom = "{http://www.w3.org/2005/Atom}"
    for e in ET.fromstring(a.body).iter(atom + "entry"):
        if SequenceMatcher(None, _norm(e.findtext(atom + "title")), _norm(title)).ratio() >= 0.92:
            if m := ARXIV_URL.search(e.findtext(atom + "id") or ""):
                return m.group(1)
    return None


def citation_pdf(html, base):
    """The PDF a landing page names in its citation_pdf_url meta tag, made absolute."""
    m = CITATION_PDF.search(html)
    c = m and re.search(r"\bcontent=[\"']([^\"']+)[\"']", m.group(0))
    return urllib.parse.urljoin(base, c.group(1).strip()) if c else None


def _pdf(a, url, tried, need):
    """Markdown from an answer that is a PDF with enough words; otherwise None, with the reason in tried."""
    if a is None or a.status != 200 or a.body[:4] != b"%PDF":
        tried.append(dict(url=url, result=why(a)))
        return None
    try:
        md = pdf_to_md(a.body)
    except Exception as e:                                  # a damaged or encrypted PDF
        tried.append(dict(url=url, result=f"unreadable PDF: {type(e).__name__}"))
        return None
    if len(md.split()) >= need:
        return md
    tried.append(dict(url=url, result=f"PDF with {len(md.split())} words: a cover page, or a scan with no text layer"))
    return None


def _europe_pmc(pmcid, tried):
    url = EUROPE_PMC.format(pmcid.upper())
    a = get(url)
    if a is not None and a.status == 200 and b"<article" in a.body[:5000]:
        try:
            md = jats_to_md(a.body)
        except ET.ParseError as e:
            tried.append(dict(url=url, result=f"unreadable XML: {e}"))
            return None
        if len(md.split()) >= MIN_WORDS:
            return md
        tried.append(dict(url=url, result="too short"))
        return None
    tried.append(dict(url=url, result=why(a)))
    return None


def from_url(url, tried, need=MIN_WORDS):
    """(source, url, markdown) from one link: a PDF, a PubMed Central copy, or a landing page naming its PDF."""
    if (m := PMC_ID.search(url)) and not any(t["url"] == EUROPE_PMC.format(m.group(1).upper()) for t in tried):
        if md := _europe_pmc(m.group(1), tried):
            return "europe-pmc", EUROPE_PMC.format(m.group(1).upper()), md
    a = get(url)
    if a is not None and a.status == 200 and a.body[:4] != b"%PDF" and "html" in a.type:
        text = a.body.decode("utf-8", "replace")
        if "ltx_" in text and (md := html_to_md(text)) and len(md.split()) >= need:
            return "html", a.url, md
        tried.append(dict(url=url, result=why(a)))
        pdf = citation_pdf(text, a.url)
        if not pdf or pdf == url:
            return None
        url, a = pdf, get(pdf)
    if md := _pdf(a, url, tried, need):
        return "pdf", url, md
    return None


def from_arxiv(ax, tried):
    url = f"https://arxiv.org/html/{ax}"
    a = get(url)
    if a is not None and a.status == 200 and b"ltx_" in a.body:
        md = html_to_md(a.body.decode("utf-8", "replace"))
        if len(md.split()) >= MIN_WORDS:
            return "arxiv-html", url, md
        tried.append(dict(url=url, result="too short"))
    else:
        tried.append(dict(url=url, result=why(a)))
    url = f"https://arxiv.org/pdf/{ax}"
    if md := _pdf(get(url), url, tried, MIN_WORDS):
        return "arxiv-pdf", url, md
    return None


def full_text(paper, files=True):
    """Fetch a paper (a DOI, an arXiv id or link, an OpenAlex id, a link, or a PDF on this computer):
    dict(source, url, title, md, tried); md is None when no free copy could be read."""
    s, tried, title, ax, links = paper.strip(), [], None, None, []
    if files and Path(s).expanduser().is_file():       # files=False (hosted): never a path on the server
        f = Path(s).expanduser()
        if f.read_bytes()[:4] != b"%PDF":
            raise PaperError(f"{f} is not a PDF")
        md = _pdf(Answer(200, "application/pdf", f.read_bytes(), str(f)), str(f), tried, 1)
        return dict(source="file", url=str(f), title=None, md=md, tried=tried)
    if (m := ARXIV_URL.search(s)) or (m := ARXIV_ID.match(s)):
        ax = m.group(1)
    elif (m := DOI.match(s)) or (m := OPENALEX_ID.match(s)):
        doi = clean_doi(s) if DOI.match(s) else None
        ax = arxiv_of(doi, [])
        if not ax:
            try:
                w = openalex(f"/works/doi:{urllib.parse.quote(doi, safe='/')}" if doi else f"/works/{m.group(1).upper()}")
            except PaperError as e:
                tried.append(dict(url="OpenAlex", result=str(e)))
                w = {}
            title, doi = w.get("title"), doi or (w.get("doi") or "").removeprefix("https://doi.org/").lower() or None
            locs = w.get("locations") or []
            repo = [l for l in locs if (l.get("source") or {}).get("type") == "repository"]
            links = [l.get("pdf_url") or (l.get("is_oa") and l.get("landing_page_url")) for l in repo]   # a page names its PDF
            links += [l.get("pdf_url") for l in locs if l not in repo] + [(w.get("open_access") or {}).get("oa_url")]
            ax = arxiv_of(doi, links + [l.get("landing_page_url") for l in locs])
            if doi:
                try:
                    rec = unpaywall(doi) or {}
                except PaperError as e:
                    tried.append(dict(url="Unpaywall", result=str(e)))
                    rec = {}
                title = title or rec.get("title")
                found = copies(rec)
                links = [c["pdf"] or c["page"] for c in found if c["repository"]] + links + [c["pdf"] or c["page"] for c in found]
                ax = ax or arxiv_of(None, links)
        if not ax and title:
            ax = find_arxiv(title)
            if not ax:
                tried.append(dict(url="arXiv title search", result="no match"))
    elif s.startswith(("http://", "https://")):
        got = from_url(s, tried, need=1)
        return dict(zip(("source", "url", "md"), got or (None, None, None)), title=None, tried=tried)
    else:
        raise PaperError("paper: a DOI, an arXiv id or link, an OpenAlex id (W...), a link, or a PDF's path on this "
                         "computer. Find one with search_papers.")
    if ax and (got := from_arxiv(ax, tried)):
        return dict(source=got[0], url=got[1], md=got[2], title=title, tried=tried)
    for url in [u for u in dict.fromkeys(links) if u and "arxiv.org" not in u][:4]:
        if got := from_url(url, tried):
            return dict(source=got[0], url=got[1], md=got[2], title=title, tried=tried)
    return dict(source=None, url=None, md=None, title=title, tried=tried)


def cached(paper):
    """Where read() keeps a paper's text on this computer."""
    return CACHE / (hashlib.sha1(paper.strip().encode()).hexdigest()[:20] + ".json")


def read(paper, section="", files=True):
    key = cached(paper)
    doc = json.loads(key.read_bytes()) if key.exists() else None
    if not doc:
        doc = full_text(paper, files)
        if doc["md"] and doc["source"] != "file":           # a file on this computer is read again each time
            CACHE.mkdir(mode=0o700, parents=True, exist_ok=True)
            key.write_text(json.dumps(doc))
    if not doc["md"]:
        return dict(error="No free full text could be read. If the user has the PDF (from a library, the publisher or "
                    "the authors), pass its path.", title=doc["title"], tried=doc["tried"])
    md = doc["md"]
    sections, figures, tables = outline(md)
    title = doc["title"] or next((s["heading"] for s in sections if s["level"] == 1), None)
    out = dict(source=doc["source"], url=doc["url"], title=title, words=len(md.split()),
               sections=sections, figures=figures, tables=tables)
    if section:
        md = section_of(md, section)
        if not md:
            return dict(out, error=f"no heading holds {section!r}: pick one from sections")
    words = md.split(" ")
    out["text"] = md if len(words) <= MAX_WORDS else " ".join(words[:MAX_WORDS])
    if len(words) > MAX_WORDS:
        out["cut"] = f"The text stops after {MAX_WORDS} of {len(words)} words: ask for the rest by section."
    out["tried"] = doc["tried"]
    return out
