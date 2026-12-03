"""Grid search filters must not pick up fields from a posted record form."""

from io import BytesIO
from urllib.parse import urlencode

from common.models.grid_support.search import search_request_data

from py4web import request


def _post(form: dict[str, str], query: str = "") -> None:
    """Turn the seeded request into a form POST with the given body and query string."""
    body = urlencode(form).encode()
    request.environ.update(
        {
            "REQUEST_METHOD": "POST",
            "QUERY_STRING": query,
            "CONTENT_TYPE": "application/x-www-form-urlencoded",
            "CONTENT_LENGTH": str(len(body)),
            "wsgi.input": BytesIO(body),
        }
    )


def test_saving_an_edit_form_does_not_become_a_search_filter(admin_app_request_context: None) -> None:
    """Saving a supplier with a new endpoint type must not filter that supplier out of the grid."""
    _post({"name": "Neon", "endpoint_type": "edu-v"}, query="page=2")

    assert search_request_data() == {"page": "2"}


def test_grid_search_posts_keep_their_filters(admin_app_request_context: None) -> None:
    """The HTMX search form posts its filters together with the grid id."""
    _post({"_grid_id": "eddie-grid-1", "endpoint_type": "edu-v", "q": "neon"})

    data = search_request_data()

    assert data["endpoint_type"] == "edu-v"
    assert data["q"] == "neon"
