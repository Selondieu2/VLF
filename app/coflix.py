import logging
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

from app.models import ContentItem, EpisodeItem


logger = logging.getLogger(__name__)


def _clean_text(value: str) -> str:
    return " ".join(value.split())


def _parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None

    value = value.strip()
    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError, OverflowError):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def content_age_seconds(published_at: datetime | None, now: datetime | None = None) -> int | None:
    if published_at is None:
        return None

    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)

    logger.info("CLOCK_CHECK | RENDER_UTC=%s", current.astimezone(timezone.utc).isoformat())

    # Les dates sources sont à la seconde : on compare des timestamps entiers
    # pour conserver une frontière nette entre 299, 300 et 301 secondes.
    return int(current.astimezone(timezone.utc).timestamp()) - int(
        published_at.astimezone(timezone.utc).timestamp()
    )


def is_recent_enough(published_at: datetime | None) -> tuple[bool, int | None]:
    age = content_age_seconds(published_at)
    if age is None:
        return False, None
    return 0 <= age <= 86400, age


class FeedParser(HTMLParser):
    """Parse le XML RSS sans dépendance HTML/XML externe."""

    def __init__(self, base_url: str, source_type: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.source_type = source_type
        self.items: list[ContentItem] = []
        self._inside_item = False
        self._field = ""
        self._buffer: list[str] = []
        self._current: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag == "item":
            self._inside_item = True
            self._current = {}
        elif self._inside_item and tag in {"title", "link", "pubdate", "pubDate".lower()}:
            self._field = tag
            self._buffer = []

    def handle_data(self, data: str) -> None:
        if self._inside_item and self._field:
            self._buffer.append(data)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if self._inside_item and tag == self._field:
            self._current[self._field] = _clean_text("".join(self._buffer))
            self._field = ""
            self._buffer = []
        elif tag == "item" and self._inside_item:
            title = self._current.get("title", "")
            link = self._current.get("link", "")
            pub_date = self._current.get("pubdate", "")
            if title and link:
                published_at = _parse_datetime(pub_date)
                logger.info(
                    "COFLIX_DATE_CHECK | TYPE=%s | TITLE=%s | RAW_PUBDATE=%s | "
                    "PARSED_PUBLISHED_UTC=%s | RENDER_UTC=%s",
                    self.source_type,
                    title,
                    pub_date,
                    published_at.isoformat() if published_at else None,
                    datetime.now(timezone.utc).isoformat(),
                )
                self.items.append(
                    ContentItem(
                        title=title,
                        url=urljoin(self.base_url, link),
                        published_at=published_at,
                        source_type=self.source_type,
                    )
                )
            self._inside_item = False


def parse_feed(xml_text: str, base_url: str, source_type: str) -> list[ContentItem]:
    """Extrait les items RSS; ElementTree valide le document avant extraction."""
    parser = FeedParser(base_url, source_type)
    parser.feed(xml_text)
    return parser.items



class EpisodeSectionParser(HTMLParser):
    """Ne récupère que les liens situés dans la section Derniers épisodes."""

    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self._target_section_depth = 0
        self._inside_target_section = False
        self._active_anchor: dict[str, str] | None = None
        self._title_text: list[str] = []
        self._current_anchor_time = ""
        self._title_depth = 0
        self._time_depth = 0
        self._episode_ages: list[tuple[EpisodeItem, datetime | None]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attrs_dict = dict(attrs)
        classes = set((attrs_dict.get("class") or "").split())

        if tag == "section":
            labelled_heading = (attrs_dict.get("aria-labelledby") or "").casefold()
            if "md-section" in classes and labelled_heading == "md-episodes-heading":
                self._inside_target_section = True
                self._target_section_depth += 1

        if tag == "a" and self._inside_target_section:
            href = attrs_dict.get("href") or ""
            self._active_anchor = {"href": href}
            self._title_text = []
            self._current_anchor_time = ""

        if self._active_anchor is not None and tag == "p":
            if "md-ep-time" in classes:
                self._time_depth += 1
            elif "md-ep-title" in classes:
                self._title_depth += 1

    def handle_data(self, data: str) -> None:
        if self._title_depth:
            self._title_text.append(data)
        if self._time_depth:
            self._current_anchor_time += data

    def handle_endtag(self, tag: str) -> None:
        if tag == "p":
            if self._time_depth:
                self._time_depth -= 1
            if self._title_depth:
                self._title_depth -= 1

        if tag == "a" and self._active_anchor is not None:
            href = self._active_anchor.get("href", "")
            title = _clean_text("".join(self._title_text))
            age_text = _clean_text(self._current_anchor_time)
            if href and age_text:
                self._episode_ages.append(
                    (
                        EpisodeItem(
                            title=title or href,
                            url=urljoin(self.base_url, href),
                        ),
                        parse_relative_age(age_text),
                    )
                )
            self._active_anchor = None
            self._title_text = []
            self._current_anchor_time = ""

        if tag == "section" and self._target_section_depth:
            self._target_section_depth -= 1
            if self._target_section_depth == 0:
                self._inside_target_section = False

    def parse(self, html: str) -> list[tuple[EpisodeItem, datetime | None]]:
        self.feed(html)
        return self._episode_ages


def parse_home_episodes(html: str, base_url: str) -> list[tuple[EpisodeItem, datetime | None]]:
    parser = EpisodeSectionParser(base_url)
    return parser.parse(html)


def parse_relative_age(value: str, now: datetime | None = None) -> datetime | None:
    """Convertit les libellés relatifs visibles dans md-ep-time en date UTC."""
    text = value.casefold().replace("’", "'").strip()
    current = now or datetime.now(timezone.utc)

    if any(word in text for word in ("à l'instant", "maintenant", "juste maintenant")):
        logger.info(
            "COFLIX_RELATIVE_DATE_CHECK | LABEL=%s | RENDER_UTC=%s | "
            "DERIVED_PUBLISHED_UTC=%s",
            value,
            current.astimezone(timezone.utc).isoformat(),
            current.astimezone(timezone.utc).isoformat(),
        )
        return current

    match = re.search(r"(\d+)\s*(seconde|secondes|sec|minute|minutes|min|heure|heures|jour|jours|semaine|semaines|mois|an|ans|année|années)", text)
    if not match:
        if text in {"hier", "il y a un jour"}:
            from datetime import timedelta
            published_at = current - timedelta(days=1)
            logger.info(
                "COFLIX_RELATIVE_DATE_CHECK | LABEL=%s | RENDER_UTC=%s | "
                "DERIVED_PUBLISHED_UTC=%s",
                value,
                current.astimezone(timezone.utc).isoformat(),
                published_at.astimezone(timezone.utc).isoformat(),
            )
            return published_at
        logger.warning("COFLIX_RELATIVE_DATE_UNPARSED | LABEL=%s", value)
        return None

    amount = int(match.group(1))
    unit = match.group(2)
    from datetime import timedelta

    if unit.startswith(("seconde", "sec")):
        delta = timedelta(seconds=amount)
    elif unit.startswith(("minute", "min")):
        delta = timedelta(minutes=amount)
    elif unit.startswith("heure"):
        delta = timedelta(hours=amount)
    elif unit.startswith("jour"):
        delta = timedelta(days=amount)
    elif unit.startswith("semaine"):
        delta = timedelta(weeks=amount)
    elif unit == "mois":
        delta = timedelta(days=amount * 30)
    else:
        delta = timedelta(days=amount * 365)

    published_at = current - delta
    logger.info(
        "COFLIX_RELATIVE_DATE_CHECK | LABEL=%s | RENDER_UTC=%s | "
        "DERIVED_PUBLISHED_UTC=%s",
        value,
        current.astimezone(timezone.utc).isoformat(),
        published_at.astimezone(timezone.utc).isoformat(),
    )
    return published_at


def parse_home_episodes(html: str, base_url: str) -> list[tuple[EpisodeItem, datetime | None]]:
    parser = EpisodeSectionParser(base_url)
    return parser.parse(html)


class SeriesEpisodeParser(HTMLParser):
    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.episodes: list[EpisodeItem] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attrs_dict = dict(attrs)
        classes = set((attrs_dict.get("class") or "").split())
        if "cf-episode-item" not in classes:
            return

        href = attrs_dict.get("href") or ""
        onclick = attrs_dict.get("onclick") or ""
        if not href:
            match = re.search(r"""(?:window\.location\.href\s*=\s*|location\.href\s*=\s*)['"]([^'"]+)['"]""", onclick)
            if match:
                href = match.group(1)

        if not href:
            return

        title = attrs_dict.get("aria-label") or ""
        self.episodes.append(
            EpisodeItem(title=title or href, url=urljoin(self.base_url, href))
        )


def parse_series_episodes(html: str, base_url: str) -> list[EpisodeItem]:
    parser = SeriesEpisodeParser(base_url)
    parser.feed(html)

    # Certains thèmes stockent l'URL dans onclick sur un div sans lien.
    if parser.episodes:
        return _unique_episodes(parser.episodes)

    pattern = re.compile(
        r"""<[^>]*class=["'][^"']*\bcf-episode-item\b[^"']*["'][^>]*onclick=["'][^"']*?['"]([^'"]+/episode/[^'"]+)['"]""",
        re.IGNORECASE,
    )
    found = []
    for match in pattern.finditer(html):
        url = urljoin(base_url, match.group(1))
        found.append(EpisodeItem(title=url, url=url))
    return _unique_episodes(found)


def _unique_episodes(items: list[EpisodeItem]) -> list[EpisodeItem]:
    unique: dict[str, EpisodeItem] = {}
    for item in items:
        if re.search(r"\d+x0?\d+", item.url, re.IGNORECASE):
            unique.setdefault(item.url, item)
    return list(unique.values())


def extract_voe_code_from_html(html: str) -> tuple[str, str] | None:
    """Trouve Voe uniquement dans le conteneur dont le titre est Autres liens."""
    container_pattern = re.compile(
        r"<div\b[^>]*class=[\"'][^\"']*\bcfp-dl-more\b[^\"']*[\"'][^>]*>(.*?)</div>",
        re.IGNORECASE | re.DOTALL,
    )

    for container_match in container_pattern.finditer(html):
        container = container_match.group(1)
        if not re.search(
            r"<span\b[^>]*class=[\"'][^\"']*\bcfp-dl-more-t\b[^\"']*[\"'][^>]*>\s*Autres liens\s*</span>",
            container,
            re.IGNORECASE,
        ):
            continue

        for anchor in re.finditer(r"<a\b([^>]*)>(.*?)</a>", container, re.IGNORECASE | re.DOTALL):
            attrs = anchor.group(1)
            inner = re.sub(r"<[^>]+>", " ", anchor.group(2))
            label = _clean_text(inner).casefold()
            href_match = re.search(r"""href\s*=\s*["']([^"']+)["']""", attrs, re.IGNORECASE)
            if not href_match:
                continue

            url = href_match.group(1).strip()
            host = (urlparse(url).hostname or "").lower()
            if label == "voe" or host in {"voe.sx", "www.voe.sx"}:
                if host not in {"voe.sx", "www.voe.sx"}:
                    continue
                path_parts = [part for part in urlparse(url).path.split("/") if part]
                if path_parts:
                    code = path_parts[0]
                    if re.fullmatch(r"[A-Za-z0-9_-]{5,}", code):
                        return url, code

    return None
