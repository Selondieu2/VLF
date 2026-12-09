from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class ContentItem:
    title: str
    url: str
    published_at: datetime | None = None
    source_type: str = ""


@dataclass(frozen=True)
class EpisodeItem:
    title: str
    url: str
