"""Read external links from catalogue field values."""

from urllib.parse import urlsplit


def catalog_external_url(value: object) -> str | None:
    """Accept only absolute HTTP(S) links from catalogue source values; anything but text is never a link."""
    if not isinstance(value, str):
        return None

    text = value.strip()
    if not text.startswith(("https://", "http://")):
        return None

    try:
        return text if urlsplit(text).netloc else None
    except ValueError:
        return None


def catalog_external_urls(value: str | list[str] | None) -> list[str]:
    """Return the absolute HTTP(S) links in a catalogue value, one per item for list values."""
    if isinstance(value, list):
        return [url for item in value if (url := catalog_external_url(item))]
    elif url := catalog_external_url(value):
        return [url]
    else:
        return []
