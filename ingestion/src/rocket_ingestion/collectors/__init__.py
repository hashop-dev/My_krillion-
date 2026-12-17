"""Source collector adapters (independent per external/local source)."""

from rocket_ingestion.collectors.base import BaseCollector
from rocket_ingestion.collectors.wikidata import WIKIDATA_SCOPES, WikidataCollector
from rocket_ingestion.collectors.wordnet import WordNetCollector

__all__ = [
    "WIKIDATA_SCOPES",
    "BaseCollector",
    "WikidataCollector",
    "WordNetCollector",
]
