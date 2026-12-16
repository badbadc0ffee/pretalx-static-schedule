import datetime as dt
from io import BytesIO
from urllib.parse import quote
from zipfile import ZipFile

import pytest
from bs4 import BeautifulSoup
from django.test.html import parse_html
from django_scopes import scope
from pytest_django.asserts import assertInHTML

from pretalx.person.models import SpeakerProfile
from pretalx.schedule.domain.release import freeze_schedule
from pretalx.schedule.models import TalkSlot
from pretalx.submission.models import Submission, SubmissionStates

from pretalx_static_schedule.exporter import StaticScheduleExporter

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("name", ("Ada Example", "Ada & <team>"))
def test_speaker_page_uses_the_shared_layout(published_speaker, event, tmp_path, name):
    with scope(event=event):
        published_speaker.name = name
        published_speaker.save(update_fields=["name"])
        _, content_type, data = StaticScheduleExporter(event).render(request=None)

    assert content_type == "application/zip"
    with ZipFile(BytesIO(data)) as archive:
        archive.extractall(tmp_path)
    html = (tmp_path / "speaker/ADA0001/index.html").read_text(encoding="utf-8")
    page = BeautifulSoup(html, "html.parser")
    assert page.find("h1").get_text() == name
    assert page.title.get_text() == f"{name} – {event.name}"
    assert page.header.find("a")["href"] == "../../schedule/"
    assert page.header.find("a").img["alt"] == "40C3"
    assert page.find("link", rel="stylesheet", href="../../assets/schedule.css")
    assert "Europe/Berlin" in page.header.get_text()
    assert parse_html(html)
    assert not page.find(["script", "form", "iframe"])


@pytest.mark.parametrize("repeated", (False, True))
def test_shared_speakers_have_one_page_each(
    published_talk_slot, published_speaker, event, repeated
):
    with scope(event=event):
        second_speaker = SpeakerProfile.objects.create(event=event, name="Ada Example")
        other = Submission.objects.create(
            event=event,
            code="OTHER01",
            title="Other session",
            submission_type=published_talk_slot.submission.submission_type,
            state=SubmissionStates.CONFIRMED,
        )
        other.speakers.add(published_speaker, second_speaker)
        TalkSlot.objects.create(
            schedule=event.wip_schedule,
            submission=other,
            room=published_talk_slot.room,
            start=published_talk_slot.end,
            end=published_talk_slot.end + dt.timedelta(minutes=30),
        )
        if repeated:
            TalkSlot.objects.create(
                schedule=event.wip_schedule,
                submission=other,
                room=published_talk_slot.room,
                start=published_talk_slot.start + dt.timedelta(days=1),
                end=published_talk_slot.end + dt.timedelta(days=1),
            )
        freeze_schedule(event.wip_schedule, "2.0", notify_speakers=False)
        files = StaticScheduleExporter(event).get_files()

    assert {name for name in files if name.startswith("speaker/")} == {
        "speaker/index.html",
        "speaker/ADA0001/index.html",
        f"speaker/{second_speaker.code}/index.html",
    }
    for speaker in (published_speaker, second_speaker):
        assertInHTML(
            "<h1>Ada Example</h1>", files[f"speaker/{speaker.code}/index.html"].decode()
        )
    overview = BeautifulSoup(files["speaker/index.html"], "html.parser")
    assert {
        link["href"]
        for link in overview.select(
            'main > [data-rel="speakers"] > li > article[data-kind="speaker"] > h2 > a'
        )
    } == {f"{speaker.code}.html" for speaker in (published_speaker, second_speaker)}
    assert (
        len(
            overview.select(
                'main > [data-rel="speakers"] > li > article[data-kind="speaker"]'
            )
        )
        == 2
    )


@pytest.mark.parametrize("reason", ("archived", "wip", "unscheduled", "unconfirmed"))
def test_speaker_pages_use_only_current_published_sessions(
    published_talk_slot, published_speaker, event, reason
):
    with scope(event=event):
        unused = SpeakerProfile.objects.create(event=event, name="Unused speaker")
        excluded = SpeakerProfile.objects.create(event=event, name="Excluded speaker")
        submission = Submission.objects.create(
            event=event,
            code="EXCLUDE1",
            title="Excluded session",
            submission_type=published_talk_slot.submission.submission_type,
            state=SubmissionStates.SUBMITTED
            if reason == "unconfirmed"
            else SubmissionStates.CONFIRMED,
        )
        submission.speakers.add(excluded)
        TalkSlot.objects.create(
            schedule=event.wip_schedule,
            submission=submission,
            room=None if reason == "unscheduled" else published_talk_slot.room,
            start=published_talk_slot.end,
            end=published_talk_slot.end + dt.timedelta(minutes=30),
        )
        if reason != "wip":
            freeze_schedule(event.wip_schedule, "2.0", notify_speakers=False)
        if reason == "archived":
            event.wip_schedule.talks.filter(submission=submission).delete()
            freeze_schedule(event.wip_schedule, "3.0", notify_speakers=False)
        files = StaticScheduleExporter(event).get_files()

    assert {name for name in files if name.startswith("speaker/")} == {
        "speaker/index.html",
        "speaker/ADA0001/index.html",
    }
    assert f"speaker/{excluded.code}/index.html" not in files
    assert f"speaker/{unused.code}/index.html" not in files
    overview = BeautifulSoup(files["speaker/index.html"], "html.parser")
    assert [
        link["href"]
        for link in overview.select(
            'main > [data-rel="speakers"] > li > article[data-kind="speaker"] > h2 > a'
        )
    ] == ["ADA0001/"]


def test_empty_schedule_has_no_individual_speaker_pages(
    published_schedule, event, day_files, stylesheet_files
):
    with scope(event=event):
        SpeakerProfile.objects.create(event=event, name="Unused speaker")
        files = StaticScheduleExporter(event).get_files()

    assert set(files) == {
        "index.html",
        "speaker/index.html",
        *stylesheet_files,
        *day_files,
    }
    overview = BeautifulSoup(files["speaker/index.html"], "html.parser")
    assert overview.select_one('[data-state="no-speakers"]')
    assert not overview.select('main > [data-rel="speakers"]')


@pytest.mark.parametrize("has_biography", (True, False))
def test_speaker_page_biography_uses_rich_text_and_local_links(
    published_talk_slot, published_speaker, event, has_biography
):
    with scope(event=event):
        published_speaker.biography = (
            "Builds **small tools**. [Project](https://example.org). "
            f"[Schedule]({event.urls.schedule.full()}). "
            f"[Session]({published_talk_slot.submission.urls.public.full()})."
            if has_biography
            else None
        )
        published_speaker.internal_notes = "Private speaker notes"
        published_speaker.save(update_fields=["biography", "internal_notes"])
        files = StaticScheduleExporter(event).get_files()

    page = BeautifulSoup(files["speaker/ADA0001/index.html"], "html.parser")
    biography = page.select_one('[data-field="biography"]')
    if has_biography:
        assert biography is not None
        assert biography.find("strong").get_text() == "small tools"
        assert [
            (link["href"], link.get_text()) for link in biography.find_all("a")
        ] == [
            ("https://example.org", "Project"),
            ("../../schedule/", "Schedule"),
            ("../../talk/TOOLS01/", "Session"),
        ]
    else:
        assert biography is None
    assert "Private speaker notes" not in page.get_text()


@pytest.mark.parametrize("request_avatar", (True, False))
@pytest.mark.parametrize("has_photo", (True, False))
def test_speaker_page_uses_the_public_photo(
    image_uploads, published_speaker, event, request_avatar, has_photo
):
    uploads, contents = image_uploads
    with scope(event=event):
        event.cfp.fields["avatar"]["visibility"] = (
            "optional" if request_avatar else "do_not_ask"
        )
        event.cfp.save(update_fields=["fields"])
        if not has_photo:
            published_speaker.refresh_from_db()
            published_speaker.profile_picture = None
            published_speaker.save(update_fields=["profile_picture"])
        files = StaticScheduleExporter(event).get_files()

    page = BeautifulSoup(files["speaker/ADA0001/index.html"], "html.parser")
    photo = page.select_one('article[data-kind="speaker"] > [data-field="image"] img')
    path = f"media/{uploads['avatar'].name}"
    if request_avatar and has_photo:
        assert photo is not None
        assert photo["src"] == "../../" + quote(path)
        assert photo["alt"] == "Ada Example"
        assert photo.parent.name == "a"
        assert photo.parent["href"] == photo["src"]
        assert files[path] == contents
    else:
        assert photo is None
        assert path not in files


def test_speaker_session_cards_contain_the_public_page_information(
    published_speaker, event, client
):
    with scope(event=event):
        files = StaticScheduleExporter(event).get_files()

    response = client.get(published_speaker.urls.public)
    assert response.status_code == 200
    assert response.wsgi_request.user.is_anonymous
    online = BeautifulSoup(response.content, "html.parser").select(
        ".speaker-talks .pretalx-session"
    )
    page = BeautifulSoup(files["speaker/ADA0001/index.html"], "html.parser")
    exported = page.select(
        '[data-rel="sessions"] article:is([data-kind="session"], [data-kind="break"])'
    )
    assert len(online) == len(exported) == 1
    for selector in (".title", ".abstract", ".track", ".room"):
        value = " ".join(
            online[0].select_one(selector).get_text(" ", strip=True).split()
        )
        assert value.replace(" .", ".") in " ".join(
            exported[0].get_text(" ", strip=True).split()
        ).replace(" .", ".")
    assert exported[0].find("a")["href"] == "../../talk/TOOLS01/"
    assert not exported[0].select('[data-rel="speakers"]')
    assert (
        exported[0].select_one('[data-field="start"] time').get_text().endswith("10:00")
    )
    assert exported[0].select_one('[data-field="duration"] data')["value"] == "PT45M"
    assert not page.find(["script", "form", "button", "iframe"])


def test_session_speaker_names_link_to_their_pages(published_talk_slot, event):
    with scope(event=event):
        other = SpeakerProfile.objects.create(
            event=event, code="BOB0001", name="Ada Example"
        )
        published_talk_slot.submission.speakers.add(other)
        files = StaticScheduleExporter(event).get_files()

    page = BeautifulSoup(files["talk/TOOLS01/index.html"], "html.parser")
    assert {
        (link["href"], link.get_text())
        for link in page.select('article[data-kind="speaker"] > h2 > a')
    } == {
        ("../../speaker/ADA0001/", "Ada Example"),
        ("../../speaker/BOB0001/", "Ada Example"),
    }
    for link in page.select('article[data-kind="speaker"] > h2 > a'):
        target = "speaker/" + link["href"].removeprefix("../../speaker/") + "index.html"
        assert (
            BeautifulSoup(files[target], "html.parser").find("h1").get_text()
            == link.get_text()
        )


@pytest.mark.parametrize("custom_domain", (None, "https://schedule.example.net"))
@pytest.mark.parametrize(
    "names",
    (
        (),
        ("Ada Example",),
        ("Ada Example", "Ada Example"),
        ("Ada & <team>", "Bob Example"),
    ),
)
def test_overview_speaker_names_link_to_their_pages(
    published_talk_slot, event, custom_domain, names
):
    with scope(event=event):
        event.custom_domain = custom_domain
        event.save(update_fields=["custom_domain"])
        submission = published_talk_slot.submission
        submission.speakers.clear()
        speakers = [
            SpeakerProfile.objects.create(
                event=event, code=f"LINK{index:02d}", name=name
            )
            for index, name in enumerate(names)
        ]
        submission.speakers.add(*speakers)
        files = StaticScheduleExporter(event).get_files()

    page = BeautifulSoup(files["index.html"], "html.parser")
    links = page.select('article[data-kind="session"] > [data-rel="speakers"] > li > a')
    assert len(links) == len(speakers)
    assert {(link["href"], link.get_text()) for link in links} == {
        (f"speaker/{speaker.code}/index.html", speaker.get_display_name())
        for speaker in speakers
    }
    for link in links:
        target = BeautifulSoup(files[link["href"]], "html.parser")
        assert target.h1.get_text() == link.get_text()
    assert (
        page.select_one(
            'article:is([data-kind="session"], [data-kind="break"]) > h3 > a'
        )["href"]
        == "talk/TOOLS01/index.html"
    )
