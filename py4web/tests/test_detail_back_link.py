"""Detail pages lead back to the overview with the filters the visitor came from."""

from apps._default.controllers.default import overview_back_url

from py4web import URL, request


def _back_url_from(referer: str | None, overview: str) -> str:
    """Resolve the back link as if the visitor arrived from `referer`."""
    request.environ.pop("HTTP_REFERER", None)
    if referer is not None:
        # ombott reads request headers from the WSGI environ
        request.environ["HTTP_REFERER"] = referer

    return overview_back_url(overview)


def test_overview_back_url_keeps_filters_from_the_referring_overview(default_app_request_context: None) -> None:
    """Only a same-site referer on the matching overview restores its query string."""
    overview = URL("producten")

    filtered = _back_url_from(f"http://testserver{overview}?vak=biologie&niveau=havo", overview)
    other_overview = _back_url_from(f"http://testserver{URL('methodes')}?vak=biologie", overview)
    other_site = _back_url_from(f"http://elsewhere.example{overview}?vak=biologie", overview)
    no_referer = _back_url_from(None, overview)

    assert filtered == f"{overview}?vak=biologie&niveau=havo"
    assert other_overview == overview
    assert other_site == overview
    assert no_referer == overview
