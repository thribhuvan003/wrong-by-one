"""The simple rival of the AI helper: a reader that accepts the usual other ways of writing a time or naming the field. No AI.

Written by the author of the program, who had seen the first three sets of damage but not the fresh one.
"""
import copy
from datetime import datetime, timezone

UTC = "%Y-%m-%dT%H:%M:%SZ"
NAMES = {"delivered_at": "actual", "delivered": "actual", "delivery_time": "actual", "actual_at": "actual", "promised_at": "due", "due_at": "due"}


def moment(value):
    """A time as the contract writes it, or the value unchanged. Slashes are read as day/month/year, and no zone means UTC."""
    try:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            found = datetime.fromtimestamp(value / 1000 if value > 1e11 else value, timezone.utc)
        else:
            try:
                found = datetime.fromisoformat(value.strip())
            except ValueError:
                found = datetime.strptime(value.strip(), "%d/%m/%Y %H:%M")
        return (found.astimezone(timezone.utc) if found.tzinfo else found).strftime(UTC)
    except (AttributeError, TypeError, ValueError, OverflowError, OSError):
        return value


def tolerant_pages(pages):
    pages = copy.deepcopy(pages)
    for page in pages:
        for row in page.get("items") or []:
            for old, new in NAMES.items():
                if old in row and new not in row:
                    row[new] = row.pop(old)
            for field in ("due", "actual"):
                if field in row:
                    row[field] = moment(row[field])
    return pages
