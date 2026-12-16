import datetime as dt
import json
from types import SimpleNamespace

import pytest
from bs4 import BeautifulSoup
from django.utils.translation import override
from django_scopes import scope
from freezegun import freeze_time

from pretalx.schedule.domain.release import freeze_schedule
from pretalx.schedule.interfaces.exporters import FavedICalExporter
from pretalx.schedule.models import TalkSlot
from pretalx.submission.models import Submission, SubmissionStates

from pretalx_static_schedule.exporter import StaticScheduleExporter

pytestmark = pytest.mark.django_db


def test_favorites_calendar_matches_pretalx(published_talk_slot, event, orga_user):
    with scope(event=event), override("en"):
        event.feature_flags["present_multiple_times"] = True
        event.save(update_fields=["feature_flags"])
        favorite = published_talk_slot.submission
        favorite.abstract = "Für Gäste, mit Semikolon; und </script>.\n" * 4
        favorite.save(update_fields=["abstract"])
        favorite.add_favourite(orga_user)
        other = Submission.objects.create(
            event=event,
            code="OTHER01",
            title="Unstarred talk",
            submission_type=favorite.submission_type,
            state=SubmissionStates.CONFIRMED,
        )
        for hours, submission in enumerate((other, favorite), start=1):
            start = published_talk_slot.start + dt.timedelta(hours=hours)
            TalkSlot.objects.create(
                schedule=event.wip_schedule,
                submission=submission,
                room=published_talk_slot.room,
                start=start,
                end=start + dt.timedelta(minutes=30),
            )
        freeze_schedule(event.wip_schedule, "2.0", notify_speakers=False)

        request = SimpleNamespace(event=event, user=orga_user)
        with freeze_time("2026-01-15T12:30:00Z"):
            expected = FavedICalExporter(event).get_data(request)
            files = StaticScheduleExporter(event).get_files()

    assert expected.count("BEGIN:VEVENT\r\n") == 2
    assert f"{favorite.code}-0@" in expected
    assert f"{favorite.code}-1@" in expected
    page = BeautifulSoup(files["favorites/index.html"], "html.parser")
    data = page.select_one('script#favorites-ical[type="application/json"]')
    assert data is not None
    calendar = json.loads(data.string)
    assert [code for code, _ in calendar["events"]] == [
        favorite.code,
        other.code,
        favorite.code,
    ]
    events = [entry for code, entry in calendar["events"] if code == favorite.code]
    assert calendar["header"] + "".join(events) + "END:VCALENDAR\r\n" == expected
