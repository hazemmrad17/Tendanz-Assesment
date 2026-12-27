"""Hierarchical structure parser for insurance Conditions Générales."""

from __future__ import annotations

import os
import re

from src.extractor import PageContent
from src.geometry import union
from src.models import (
    Clause,
    DocumentMetadata,
    Element,
    ExtractedDocument,
    Section,
    TableBlock,
    TextBlock,
)


SECTION_KEYWORDS_RE = re.compile(
    r"^(PR[ÉE]AMBULE|PREAMBULE|SOMMAIRE|GLOSSAIRE)\b", re.IGNORECASE
)
TITRE_RE = re.compile(r"^Titre\s+[IVXLCl1]+\s*[-–:]\s*.+", re.IGNORECASE)
FICHE_RE = re.compile(r"^Fiche\s+d['’]information\b.+", re.IGNORECASE)

ARTICLE_RE = re.compile(r"^Article\s+\d+\s*[-–:]\s*.+", re.IGNORECASE)
CLAUSE_RE = re.compile(r"^Clause\s+\d+\s*(?:[A-Z]\s*)?[-–:]\s*.+", re.IGNORECASE)
CLAUSE_ELEMENT_RE = re.compile(r"^Clause\s+0\d\b.*", re.IGNORECASE)
SUBCLAUSE_RE = re.compile(r"^(\d{1,2})\.(\d{1,2})\s*[-–:.)]?\s*([A-ZÀ-ÖØ-Þ].*)$")
SUBSUBCLAUSE_RE = re.compile(r"^(\d{1,2})\.(\d{1,2})\.(\d{1,2})\s*[-–:.)]?\s*.+$")

ELEMENT_LIST_RE = re.compile(r"^[a-z]\)\s*\S+")

DOT_LEADER_RE = re.compile(r"(?:\.{2,}\s*){2,}\d+\s*$")
REF_PATTERN = re.compile(r"\b([A-Z]{2,6}\d{3,6}[A-Z0-9_/\-]*)\b")
POLICE_PATTERN = re.compile(r"N°\s*([A-Z]{1,4}\d{4,10})", re.IGNORECASE)
MARKER_PREFIX_RE = re.compile(r"^[>›»•·\-\s]+")
PREFIX_LOOKALIKE_RE = re.compile(r"^([0-9OolI]{1,2})(\s*[-–]\s*)")
ARTICLE_NUMBER_RE = re.compile(r"^Article\s+(\d+)", re.IGNORECASE)
CLAUSE_NUMBER_RE = re.compile(r"^Clause\s+(\d+)", re.IGNORECASE)
NUMERIC_CLAUSE_RE = re.compile(r"^(\d{1,2})\.(\d{1,2})(?![0-9])")
TOC_TRAILER_RE = re.compile(r"\s*\.{2,}\s*\d+\s*$")


def _strip_markers(line: str) -> str:
    return MARKER_PREFIX_RE.sub("", line).strip()


ROMAN_TITLE_PREFIX_RE = re.compile(r"^(Titre\s+)([IVXLCl1]+)(?=\s*[-–:])", re.IGNORECASE)


def _normalize_roman_title(line: str) -> str:
    """Fix OCR look-alikes in roman numerals of 'Titre' headings (e.g. 'Titre Il' -> 'Titre II')."""
    match = ROMAN_TITLE_PREFIX_RE.match(line)
    if not match:
        return line
    numeral = match.group(2).replace("l", "I").replace("1", "I")
    return f"{match.group(1)}{numeral}{line[match.end():]}"


def _normalize_heading_text(line: str) -> str:
    """Fix digit look-alikes (e.g. OCR '1O-' instead of '10-') in numbered heading prefixes."""
    line = _normalize_roman_title(line)
    match = PREFIX_LOOKALIKE_RE.match(line)
    if not match:
        return line
    raw_prefix, sep = match.groups()
    if not any(ch in raw_prefix for ch in "OolI"):
        return line
    digits = raw_prefix.translate(str.maketrans({"O": "0", "o": "0", "l": "1", "I": "1"}))
    if not digits.isdigit():
        return line
    return f"{digits}{sep}{line[match.end():]}"


def _numbered_section_number(line: str) -> str | None:
    match = re.match(r"^(\d{1,2})\s*[-–]\s*(.+)$", line)
    if not match:
        return None
    num, title = match.groups()
    title = title.strip()
    letters = [c for c in title if c.isalpha()]
    if len(letters) < 3:
        return None
    upper_ratio = sum(1 for c in letters if c.isupper()) / len(letters)
    if upper_ratio < 0.7:
        return None
    return num


def _is_section_heading(line: str) -> bool:
    if SECTION_KEYWORDS_RE.match(line):
        return True
    if TITRE_RE.match(line):
        return True
    if FICHE_RE.match(line):
        return True
    if _numbered_section_number(line) is not None:
        return True
    return False


def _is_clause_heading(line: str) -> bool:
    return bool(ARTICLE_RE.match(line) or CLAUSE_RE.match(line) or SUBCLAUSE_RE.match(line))


def _is_heading_line(line: str) -> bool:
    cleaned = _strip_markers(_normalize_heading_text(line))
    return (
        _is_section_heading(cleaned)
        or _is_clause_heading(cleaned)
        or bool(ELEMENT_LIST_RE.match(cleaned))
        or bool(SUBSUBCLAUSE_RE.match(cleaned))
    )


HOOK_WORDS = {
    "recours", "défense", "garanties", "garantie", "contrat", "assurance",
    "responsabilité", "civile", "relative", "fonctionnement", "dans", "temps",
    "et", "ou", "de", "du", "des", "la", "le", "les", "pour", "en", "avec",
    "sur", "par", "aux", "au", "suite", "sinistre", "véhicule", "assuré",
}


def _is_continuation(previous: str, next_line: str) -> bool:
    candidate = next_line.strip()
    if not candidate or len(candidate) > 80:
        return False
    if candidate[0] in ">›»•·-–—":
        return False
    if _is_heading_line(candidate):
        return False
    prev = previous.rstrip()
    if prev.endswith((".", ";", "!", "?")):
        return False
    if candidate[0].islower():
        return True
    if prev.endswith(("-", "–", "—", ",")):
        return True
    if candidate[0] in "«\"'(":
        return True
    last_word = re.sub(r"[^\wÀ-ÿ]", "", prev.split()[-1]).lower() if prev.split() else ""
    return last_word in HOOK_WORDS


def _merge_heading_continuations(lines: list[str]) -> list[str]:
    merged: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if i + 1 < len(lines) and _is_heading_line(line) and _is_continuation(line, lines[i + 1]):
            line = f"{line} {lines[i + 1].strip()}"
            i += 1
        merged.append(line)
        i += 1
    return merged


def _merge_with_rects(lines: list[str], rects: list) -> tuple[list[str], list]:
    """Même fusion que _merge_heading_continuations, en conservant la boîte de chaque ligne fusionnée."""
    merged: list[str] = []
    merged_rects: list = []
    i = 0
    while i < len(lines):
        line = lines[i]
        box = rects[i]
        if i + 1 < len(lines) and _is_heading_line(line) and _is_continuation(line, lines[i + 1]):
            line = f"{line} {lines[i + 1].strip()}"
            box = union([box, rects[i + 1]])
            i += 1
        merged.append(line)
        merged_rects.append(box)
        i += 1
    return merged, merged_rects


def _fill_page_boxes(node) -> list[dict]:
    """Boîtes agrégées par page : titre + blocs + tableaux + descendants de la page.

    Le champ `bbox` d'un nœud reste sa propre boîte (son titre) sur `num_page` ;
    il ne mélange jamais les coordonnées de pages différentes.
    """
    per_page: dict[int, list] = {}

    def add(page, box) -> None:
        if page and box:
            per_page.setdefault(int(page), []).append(box)

    own_box = node.bbox
    add(node.num_page, own_box)
    for block in node.block:
        add(block.num_page, block.bbox)
    for table in node.tables:
        add(table.num_page, table.bbox)
    for child in [*getattr(node, "clauses", []), *getattr(node, "elements", [])]:
        for child_box in _fill_page_boxes(child):
            add(child_box["num_page"], child_box["bbox"])

    page_boxes = []
    for page in sorted(per_page):
        box = union(per_page[page])
        if box:
            page_boxes.append({"num_page": page, "bbox": box})
    node.page_boxes = page_boxes
    if own_box is None:
        own_box = next(
            (item["bbox"] for item in page_boxes if item["num_page"] == node.num_page),
            None,
        )
    node.bbox = own_box
    return page_boxes


def _is_toc_page(pages_lines: list[str]) -> bool:
    has_sommaire = any(
        re.match(r"^Sommaire\b", line, re.IGNORECASE) for line in pages_lines
    )
    dot_lines = sum(1 for line in pages_lines if DOT_LEADER_RE.search(line))
    return has_sommaire or dot_lines >= 2


def _section_number(title: str) -> str | None:
    match = re.match(r"^(\d{1,2})\s*[-–]", title)
    return match.group(1) if match else None


def _extract_metadata(
    pages: list[PageContent], pdf_path: str, mode: str
) -> DocumentMetadata:
    """Extract document metadata from the first few pages (body + running elements)."""
    parts: list[str] = []
    for p in pages[:3]:
        parts.extend(blk.text for blk in p.blocks)
        parts.extend(blk.text for blk in p.boilerplate)
    sample_text = "\n".join(parts)
    ref_match = REF_PATTERN.search(sample_text)
    pol_match = POLICE_PATTERN.search(sample_text)

    sha256 = ""
    if pdf_path and os.path.isfile(pdf_path):
        import hashlib
        with open(pdf_path, "rb") as fh:
            sha256 = hashlib.sha256(fh.read()).hexdigest()

    page_sizes = [
        {
            "num_page": page.num_page,
            "width": round(float(page.width), 1),
            "height": round(float(page.height), 1),
        }
        for page in pages
    ]

    return DocumentMetadata(
        num_police_mere=pol_match.group(1) if pol_match else None,
        reference=ref_match.group(1) if ref_match else None,
        source_file=os.path.basename(pdf_path),
        source_sha256=sha256,
        total_pages=len(pages),
        extraction_mode=mode,  # type: ignore[arg-type]
        page_sizes=page_sizes,
    )


def _clean_toc_title(line: str) -> str:
    return re.sub(r"\s+", " ", TOC_TRAILER_RE.sub("", line)).strip()


def _title_key(title: str) -> str:
    return re.sub(r"[^a-z0-9]", "", title.lower())


def _titles_match(a: str, b: str) -> bool:
    ka, kb = _title_key(a), _title_key(b)
    if not ka or not kb:
        return False
    return ka == kb or ka.startswith(kb) or kb.startswith(ka)


TITLE_WORDS = set(
    """
    objet contrat conditions de du des la le les et ou a au aux en dans sur par pour
    souscription modalites modalite prise effet duree resiliation declarations declaration
    cadre juridique garanties garantie etendue territoriale montant remboursements
    remboursement limitation specifique chambre particuliere delais delai attente exclusions
    exclusion modifications modification ajout sortie ayants ayant droit droits cotisations
    cotisation prestations prestation controle procedure expertise arbitrage subrogation
    prescription examen reclamations reclamation mediation informatique libertes autorite
    renonciation vente distance conclusion formes formuler demande assure assureur plein
    evenement modifiant faites lors revue variation revision paiement defaut justificatifs
    produire depenses service services informations information donnees personnelles
    protection traitement finalites bases juridiques responsable delegue coordonnees
    prospection profilage decision automatisee reclamation reclamations reparation
    indemnisation garantie sinistre vehicule assurance assuree assureur compagnie
    defense penale recours suite accident tacite reconduction restitution documents
    concernant risque obligations obligation sauvegarde reglement reglements dispositions
    diverses loi applicable tribunaux competents langue utilisee utilisation protection
    demarchage faculte opposition telephonique reduction majoration fonctionnement
    responsabilite civile temps enumeration numerotation usages pouvant etre accordes
    conduite privative trajet retraite retraites pre retraites affaires deplacements
    tournees avec sans litige expertise contradictoire reparation remboursement
    """.split()
)


def _segment_glued_word(word: str, vocab: set[str]) -> list[str] | None:
    """Segment a glued OCR word using known document/title vocabulary."""
    n = len(word)
    if n < 2:
        return None
    best: list[tuple[float, list[str]] | None] = [None] * (n + 1)
    best[0] = (0.0, [])
    for i in range(1, n + 1):
        for j in range(i):
            if best[j] is None:
                continue
            piece = word[j:i]
            low = piece.lower()
            if low in vocab:
                cost = 1.0 if len(piece) > 1 else 0.2
            elif len(piece) == 1:
                cost = 25.0
            else:
                continue
            cand_cost = best[j][0] + cost
            cand_pieces = best[j][1] + [piece]
            if best[i] is None or cand_cost < best[i][0]:
                best[i] = (cand_cost, cand_pieces)
    if best[n] is None:
        return None
    pieces = best[n][1]
    if len(pieces) < 2:
        return None
    # Reject segmentations that rely mostly on unknown single characters.
    known = sum(1 for piece in pieces if piece.lower() in vocab)
    if known / len(pieces) < 0.75:
        return None
    return pieces


def _apply_title_case(original: str, pieces: list[str]) -> str:
    if original.isupper():
        return " ".join(piece.upper() for piece in pieces)
    text = " ".join(piece.lower() for piece in pieces)
    if original[:1].isupper() and text:
        text = text[0].upper() + text[1:]
    return text


def _respace_fragment(fragment: str, vocab: set[str]) -> str:
    tokens = re.findall(
        r"[A-Za-zÀ-ÿ]+(?:['’][A-Za-zÀ-ÿ]+)*|[^A-Za-zÀ-ÿ\s]+|\s+",
        fragment,
    )
    out: list[str] = []
    for token in tokens:
        if token.isspace():
            out.append(" ")
            continue
        if not re.match(r"^[A-Za-zÀ-ÿ]", token):
            out.append(token)
            if token in ",;:":
                out.append(" ")
            continue
        if "'" in token or "’" in token:
            apos = "'" if "'" in token else "’"
            pre, post = token.split(apos, 1)
            post_out = post
            if len(post) >= 7 and post.isascii() and post.lower() not in vocab:
                post_pieces = _segment_glued_word(post.lower(), vocab)
                if post_pieces:
                    post_out = _apply_title_case(post, post_pieces)
            if len(pre) == 1:
                out.append(f"{pre}{apos}{post_out}")
            elif len(pre) > 2 and pre[-1].lower() in "dljmnstci" and pre.isascii():
                base = pre[:-1]
                base_pieces = [base] if base.lower() in vocab else _segment_glued_word(base.lower(), vocab)
                if base_pieces:
                    prefix = _apply_title_case(base, base_pieces)
                    liaison = pre[-1]
                    if liaison == "I" and post.lower().startswith("assur"):
                        liaison = "l" if not pre.isupper() else "L"
                    out.append(f"{prefix} {liaison}{apos}{post_out}")
                else:
                    out.append(token)
            else:
                out.append(token)
            continue
        low = token.lower()
        if not token.isascii():
            out.append(token)
            continue
        if (
            len(token) >= 7
            or (token.isupper() and len(token) >= 3)
        ) and low not in vocab:
            pieces = _segment_glued_word(low, vocab)
            if pieces:
                out.append(_apply_title_case(token, pieces))
            else:
                out.append(token)
        else:
            out.append(token)
    return re.sub(r"\s+", " ", "".join(out)).strip()


def _respace_title(title: str, vocab: set[str]) -> str:
    clean = re.sub(r"\s+", " ", title).strip()
    match = re.match(
        r"^(\d{1,2}(?:\.\d{1,2})?)(\s*[-–:]\s*|\s*)([A-ZÀ-ÖØ-Þ].*)$",
        clean,
    )
    if match:
        num, sep, body = match.groups()
        if sep or body[:1].isupper():
            body = _respace_fragment(body, vocab)
            return f"{num} - {body}".strip()
    return _respace_fragment(clean, vocab)


def _build_title_vocab(pages: list[PageContent]) -> set[str]:
    return set(TITLE_WORDS)


def _normalize_document_titles(sections: list[Section], vocab: set[str]) -> None:
    for section in sections:
        section.titre = _respace_title(section.titre, vocab)
        for clause in section.clauses:
            clause.titre = _respace_title(clause.titre, vocab)
            for element in clause.elements:
                element.titre = _respace_title(element.titre, vocab)


def _postprocess_hierarchy(
    sections: list[Section], toc_article_parent: dict[int, str]
) -> None:
    """Use TOC parentage and numbering to repair clause/element placement and order."""
    if toc_article_parent:
        for sec in list(sections):
            kept: list[Clause] = []
            for clause in sec.clauses:
                match = ARTICLE_NUMBER_RE.match(clause.titre)
                target_title = (
                    toc_article_parent.get(int(match.group(1))) if match else None
                )
                if target_title:
                    target_sec = next(
                        (s for s in sections if _titles_match(s.titre, target_title)),
                        None,
                    )
                    if target_sec is not None and target_sec is not sec:
                        target_sec.clauses.append(clause)
                        continue
                kept.append(clause)
            sec.clauses = kept

    def sort_clauses(sec: Section) -> None:
        indexed = list(enumerate(sec.clauses))

        def key(pair: tuple[int, Clause]) -> tuple[int, int, int]:
            idx, clause = pair
            art = ARTICLE_NUMBER_RE.match(clause.titre)
            if art:
                return (0, int(art.group(1)), 0)
            num = NUMERIC_CLAUSE_RE.match(clause.titre.strip())
            if num:
                return (1, int(num.group(1)), int(num.group(2)))
            return (2, idx, 0)

        indexed.sort(key=key)
        sec.clauses = [cl for _, cl in indexed]

    for sec in sections:
        sort_clauses(sec)

    clause_by_article: dict[str, Clause] = {}
    for sec in sections:
        for clause in sec.clauses:
            art = ARTICLE_NUMBER_RE.match(clause.titre)
            if art:
                clause_by_article[art.group(1)] = clause

    for sec in sections:
        for clause in sec.clauses:
            art = ARTICLE_NUMBER_RE.match(clause.titre)
            if not art or not clause.elements:
                continue
            article_num = art.group(1)
            kept: list[Element] = []
            for element in clause.elements:
                num = NUMERIC_CLAUSE_RE.match(element.titre.strip())
                if num and num.group(1) != article_num:
                    target = clause_by_article.get(num.group(1))
                    if target is not None and target.num_page <= element.num_page:
                        target.elements.append(element)
                        continue
                kept.append(element)
            clause.elements = kept

    for sec in sections:
        for clause in sec.clauses:
            if clause.elements:
                def elem_key(element: Element) -> tuple[int, int, int]:
                    num = NUMERIC_CLAUSE_RE.match(element.titre.strip())
                    if num:
                        return (0, int(num.group(1)), int(num.group(2)))
                    return (1, 0, 0)

                clause.elements.sort(key=elem_key)


def parse_document(
    pages: list[PageContent], pdf_path: str, mode: str
) -> ExtractedDocument:
    """Convert ordered PageContent into a hierarchical ExtractedDocument."""
    metadata = _extract_metadata(pages, pdf_path, mode)
    sections: list[Section] = []
    toc_article_parent: dict[int, str] = {}

    current_section: Section | None = None
    current_clause: Clause | None = None
    current_element: Element | None = None
    current_clause_is_article = False

    def ensure_section(num_page: int) -> Section:
        nonlocal current_section
        if current_section is None:
            current_section = Section(titre="INTRODUCTION", num_page=num_page)
            sections.append(current_section)
        return current_section

    def append_block(tb: TextBlock) -> None:
        if current_element is not None:
            node = current_element
        elif current_clause is not None:
            node = current_clause
        else:
            node = ensure_section(tb.num_page)
        tb.order = len(node.block) + len(node.tables)
        node.block.append(tb)

    def append_table(tbl: TableBlock) -> None:
        if current_element is not None:
            node = current_element
        elif current_clause is not None:
            node = current_clause
        else:
            node = ensure_section(tbl.num_page)
        tbl.order = len(node.block) + len(node.tables)
        node.tables.append(tbl)

    for page in pages:
        flow: list[TextBlock | TableBlock] = page.flow or [
            *page.blocks,
            *page.tables,
        ]
        page_lines = [
            ln.strip()
            for item in flow
            if isinstance(item, TextBlock)
            for ln in item.text.splitlines()
            if ln.strip()
        ]

        if _is_toc_page(page_lines):
            current_toc_parent: str | None = None
            for line in page_lines:
                cleaned = _clean_toc_title(line)
                if not cleaned:
                    continue
                if (
                    TITRE_RE.match(cleaned)
                    or FICHE_RE.match(cleaned)
                    or (
                        SECTION_KEYWORDS_RE.match(cleaned)
                        and not re.match(r"^Sommaire\b", cleaned, re.IGNORECASE)
                    )
                ):
                    current_toc_parent = cleaned
                    continue
                article_match = ARTICLE_NUMBER_RE.match(cleaned)
                if article_match and current_toc_parent:
                    toc_article_parent[int(article_match.group(1))] = current_toc_parent

            toc_section = Section(titre="Sommaire", num_page=page.num_page)
            text_blocks = [item for item in flow if isinstance(item, TextBlock)]
            if text_blocks:
                confidence = min(blk.confidence for blk in text_blocks)
                status = min(
                    (blk.status for blk in text_blocks),
                    key=lambda s: {"ok": 0, "low_confidence": 1, "unreadable": 2}[s],
                )
                toc_section.block.append(
                    TextBlock(
                        text="\n".join(page_lines),
                        num_page=page.num_page,
                        confidence=confidence,
                        status=status,
                        method=text_blocks[0].method,
                        bbox=union(blk.bbox for blk in text_blocks),
                    )
                )
            sections.append(toc_section)
            current_section = toc_section
            current_clause = None
            current_element = None
            current_clause_is_article = False
            continue

        if isinstance(flow, list) and page.flow:
            page_iter: list[TextBlock | TableBlock] = flow
        else:
            page_iter = [*page.blocks, *page.tables]

        for item in page_iter:
            if isinstance(item, TableBlock):
                append_table(item)
                continue

            raw_lines_text = [ln.strip() for ln in item.text.splitlines() if ln.strip()]
            if len(item.line_bboxes) == len(raw_lines_text):
                item_rects = list(item.line_bboxes)
            else:
                item_rects = [item.bbox] * len(raw_lines_text)
            lines, line_rects = _merge_with_rects(raw_lines_text, item_rects)
            buffer: list[str] = []
            buffer_rects: list = []

            def flush_buffer() -> None:
                if not buffer:
                    return
                tb = TextBlock(
                    text="\n".join(buffer),
                    num_page=item.num_page,
                    confidence=item.confidence,
                    status=item.status,
                    method=item.method,
                    bbox=union(buffer_rects),
                    line_bboxes=[r for r in buffer_rects if r is not None],
                )
                append_block(tb)
                buffer.clear()
                buffer_rects.clear()

            for raw_line, raw_rect in zip(lines, line_rects):
                line = _normalize_heading_text(raw_line)
                heading = _strip_markers(line)

                if _is_section_heading(heading):
                    flush_buffer()
                    current_section = Section(titre=heading, num_page=item.num_page, bbox=raw_rect)
                    sections.append(current_section)
                    current_clause = None
                    current_element = None
                    current_clause_is_article = False
                    continue

                if SUBSUBCLAUSE_RE.match(heading):
                    flush_buffer()
                    sec = ensure_section(item.num_page)
                    if current_clause is None:
                        current_clause = Clause(titre=heading, num_page=item.num_page, bbox=raw_rect)
                        sec.clauses.append(current_clause)
                        current_clause_is_article = False
                    else:
                        current_element = Element(titre=heading, num_page=item.num_page, bbox=raw_rect)
                        current_clause.elements.append(current_element)
                    continue

                if ELEMENT_LIST_RE.match(heading) and current_clause is not None:
                    flush_buffer()
                    current_element = Element(titre=heading, num_page=item.num_page, bbox=raw_rect)
                    current_clause.elements.append(current_element)
                    continue

                if ARTICLE_RE.match(heading):
                    flush_buffer()
                    sec = ensure_section(item.num_page)
                    current_clause = Clause(titre=heading, num_page=item.num_page, bbox=raw_rect)
                    sec.clauses.append(current_clause)
                    current_element = None
                    current_clause_is_article = True
                    continue

                if CLAUSE_RE.match(heading):
                    flush_buffer()
                    sec = ensure_section(item.num_page)
                    if (
                        CLAUSE_ELEMENT_RE.match(heading)
                        and current_clause is not None
                        and current_clause_is_article
                    ):
                        current_element = Element(titre=heading, num_page=item.num_page, bbox=raw_rect)
                        current_clause.elements.append(current_element)
                    else:
                        current_clause = Clause(titre=heading, num_page=item.num_page, bbox=raw_rect)
                        sec.clauses.append(current_clause)
                        current_element = None
                        current_clause_is_article = False
                    continue

                sub_match = SUBCLAUSE_RE.match(heading)
                if sub_match:
                    flush_buffer()
                    sec = ensure_section(item.num_page)
                    prefix = sub_match.group(1)
                    sec_num = _section_number(current_section.titre) if current_section else None
                    if sec_num == prefix:
                        current_clause = Clause(titre=heading, num_page=item.num_page, bbox=raw_rect)
                        sec.clauses.append(current_clause)
                        current_element = None
                        current_clause_is_article = False
                    elif current_clause is not None and current_clause_is_article:
                        # Sous-numérotation d'un article (ex. 13.2 sous l'Article 13) : élément.
                        current_element = Element(titre=heading, num_page=item.num_page, bbox=raw_rect)
                        current_clause.elements.append(current_element)
                    else:
                        # Sous-section numérotée hors article (ex. Fiche d'information 2.1, 3.1) :
                        # chaque sous-section est une clause à part entière.
                        current_clause = Clause(titre=heading, num_page=item.num_page, bbox=raw_rect)
                        sec.clauses.append(current_clause)
                        current_element = None
                        current_clause_is_article = False
                    continue

                buffer.append(raw_line)
                buffer_rects.append(raw_rect)

            flush_buffer()

    _normalize_document_titles(sections, _build_title_vocab(pages))
    _postprocess_hierarchy(sections, toc_article_parent)
    page_furniture = [
        {"text": blk.text, "num_page": blk.num_page, "role": "header_or_footer", "bbox": blk.bbox}
        for page in pages
        for blk in page.boilerplate
    ]
    num_re = re.compile(r"^\s*((?:Article|ANNEXE)\s+\d+|\d+(?:\.\d+)*|[IVXLCDM]+(?=\s*[-–:.]))\b", re.IGNORECASE)

    def assign_content_ids(node) -> None:
        for i, block in enumerate(node.block, 1):
            block.id = f"{node.id}.b{i}"
        for i, table in enumerate(node.tables, 1):
            table.id = f"{node.id}.t{i}"

    for s_idx, sec in enumerate(sections, 1):
        sec.id = f"s{s_idx}"
        m = num_re.match(sec.titre)
        sec.numbering = m.group(1).strip() if m else None
        assign_content_ids(sec)
        for c_idx, cls in enumerate(sec.clauses, 1):
            cls.id = f"{sec.id}.c{c_idx}"
            cls.parent_id = sec.id
            m = num_re.match(cls.titre)
            cls.numbering = m.group(1).strip() if m else None
            assign_content_ids(cls)
            for e_idx, el in enumerate(cls.elements, 1):
                el.id = f"{cls.id}.e{e_idx}"
                el.parent_id = cls.id
                m = num_re.match(el.titre)
                el.numbering = m.group(1).strip() if m else None
                assign_content_ids(el)

    for sec in sections:
        _fill_page_boxes(sec)

    return ExtractedDocument(metadata=metadata, sections=sections, page_furniture=page_furniture)
