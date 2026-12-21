"""Use English until a visitor explicitly chooses a supported language."""

from collections.abc import Callable

from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.utils.cache import patch_vary_headers
from django.utils.translation import override


def language_preference(
    get_response: Callable[[HttpRequest], HttpResponse],
) -> Callable[[HttpRequest], HttpResponse]:
    """Scope the language to this request, including the login and admin screens."""

    def middleware(request: HttpRequest) -> HttpResponse:
        language = request.COOKIES.get(settings.LANGUAGE_COOKIE_NAME, "")
        if language not in dict(settings.LANGUAGES):
            language = settings.LANGUAGE_CODE
        request.LANGUAGE_CODE = language
        with override(language):
            response = get_response(request)
        response.headers.setdefault("Content-Language", language)
        patch_vary_headers(response, ["Cookie"])
        return response

    return middleware


def console_translation() -> Callable[[str], str]:
    """Use the same catalog in local tools without requiring a running Django site."""
    import gettext
    import os
    from pathlib import Path

    if os.getenv("CONTROL_LANGUAGE") == "zh-hans":
        directory = Path(__file__).resolve().parent.parent / "locale"
        return gettext.translation("django", localedir=directory, languages=["zh_Hans"]).gettext
    return gettext.NullTranslations().gettext
