from urllib.parse import unquote, urljoin, urlsplit

import pytest
from bs4 import BeautifulSoup
from django_scopes import scope

from pretalx_static_schedule.exporter import StaticScheduleExporter

pytestmark = pytest.mark.django_db


def test_export_matches_pretalx_public_routes(
    image_uploads, published_talk_slot, event
):
    with scope(event=event):
        submission = published_talk_slot.submission
        speaker = submission.sorted_speakers.first()
        submission.description = f"[All talks]({event.urls.talks.full()})"
        submission.save(update_fields=["description"])
        files = StaticScheduleExporter(event).get_files()

    event_path = str(event.urls.base)
    routes = {
        "schedule": str(event.urls.schedule),
        "talks": str(event.urls.talks),
        "speakers": str(event.urls.speakers),
        "talk": str(submission.urls.public),
        "speaker": str(speaker.urls.public),
        "favorites": event_path + "favorites/",
    }
    pages = {
        name: BeautifulSoup(
            files[path.removeprefix(event_path) + "index.html"], "html.parser"
        )
        for name, path in routes.items()
    }
    for source, target, selector in (
        ("schedule", "talks", "nav a:has(.bi-list-ul)"),
        ("schedule", "speakers", "nav a:has(.bi-people)"),
        ("schedule", "talk", "main .event a"),
        ("talks", "talk", "main .event a"),
        ("talk", "talks", 'main [data-field="description"] a'),
        ("talk", "speaker", "main a.speaker"),
        ("speakers", "speaker", "main a.speaker"),
        ("speaker", "talk", "main .event a"),
        ("speaker", "schedule", "nav a:has(.bi-calendar-week)"),
        ("schedule", "favorites", "nav [data-favorites-nav] a"),
    ):
        href = pages[source].select_one(selector)["href"]
        assert urljoin(routes[source], href) == routes[target]

    assert pages["favorites"].select_one("a[data-import-profile-favorites]")[
        "href"
    ] == ("https://events.ccc.de/congress/2026/hub/favorites/import/fahrplan/")

    home = BeautifulSoup(files["index.html"], "html.parser")
    assert home.main["data-page"] == "calendar"
    assert home.main.select_one(".fahrplan-grid")
    assert (
        urljoin(event_path, home.select_one('nav a[aria-current="page"]')["href"])
        == routes["schedule"]
    )

    mount = f"https://schedule.example.org{event_path}"
    for filename, html in files.items():
        if not filename.endswith(".html"):
            continue
        url = mount + filename.removesuffix("index.html")
        page = BeautifulSoup(html, "html.parser")
        for element in page.select("[href], [src]"):
            href = element.get("href", element.get("src"))
            parsed = urlsplit(href)
            if parsed.scheme or parsed.netloc:
                continue
            destination = urljoin(url, href)
            assert destination.startswith(mount), (filename, href)
            target = unquote(urlsplit(destination).path.removeprefix(event_path))
            if not target or target.endswith("/"):
                target += "index.html"
            assert target in files, (filename, href)
