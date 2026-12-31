"""Stand-in for the carrier. A real client would replace this class and nothing else."""
import json
from pathlib import Path

L1 = Path(__file__).resolve().parent.parent / "fixtures" / "l1"


def load_l1():
    return {name: json.loads((L1 / f"{file}.json").read_text("utf-8"))
            for name, file in {"index": "index", "pages": "pages", "docs": "docs", "cards": "metric_cards"}.items()}


class PageUnavailable(Exception):
    pass


class FixtureSource:
    def __init__(self, data):
        self._data = data
        self.cards = data["cards"]

    def index(self, revision):
        """The carrier's own list of shipments, kept apart from the pages so the two can disagree."""
        return self._data["index"][revision]

    def docs(self, revision):
        docs = self._data["docs"]
        return {ref: docs["sections"][ref] for ref in docs["active"][revision]}

    def page(self, revision, cursor):
        """GET /shipments. Returns text, the way a response body would arrive."""
        for page in self._data["pages"][revision]:
            if page["cursor"] == cursor:
                return page["body"] if isinstance(page["body"], str) else json.dumps(page["body"], ensure_ascii=False)
        raise PageUnavailable(f"no page for cursor {cursor!r}")


class ImpatientSource(FixtureSource):
    """Stops a reader that never stops by itself."""
    requests = 0

    def page(self, revision, cursor):
        self.requests += 1
        if self.requests > 20:
            raise PageUnavailable("would never finish; stopped here after 20 requests")
        return super().page(revision, cursor)
