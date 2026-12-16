import posixpath
import re
from html import unescape
from io import BytesIO
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import ZIP_DEFLATED, ZipFile

from django.contrib.staticfiles import finders
from django.template.loader import render_to_string
from django.utils.html import escape
from django.utils.translation import gettext_lazy as _
from django.utils.translation import override

from pretalx.common.exporter import BaseExporter
from pretalx.schedule.domain.ical import get_slots_ical
from pretalx.schedule.interfaces.exporters import FavedICalExporter

from .rendering import ScheduleRenderData, page_href


class StaticScheduleExporter(BaseExporter):
    verbose_name = _("Static HTML (ZIP)")
    public = False
    icon = "fa-download"
    filename_identifier = "static-schedule"
    extension = "zip"
    content_type = "application/zip"

    @property
    def schedule(self):
        schedule = self.event.current_schedule
        if schedule is None:
            raise ValueError("No published schedule is available.")
        if getattr(self, "_schedule", schedule) != schedule:
            raise ValueError("Only the current published schedule can be exported.")
        return schedule

    @schedule.setter
    def schedule(self, schedule):
        # pretalx assigns the schedule outside its render error handler.
        self._schedule = schedule

    def render(self, request, **kwargs):
        output = BytesIO()
        with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
            for name, content in self.get_files().items():
                archive.writestr(name, content)
        return self.filename, self.content_type, output.getvalue()

    def _favorites_ical(self, schedule):
        slots = list(schedule.scheduled_talks)
        calendar = get_slots_ical(self.event, slots, prodid_suffix="faved").serialize()
        header, *events = re.split(
            r"(?m)(?=^BEGIN:VEVENT\r\n)", calendar.removesuffix("END:VCALENDAR\r\n")
        )
        return {
            "filename": FavedICalExporter(self.event).filename,
            "header": header,
            "events": [
                (slot.submission.code, entry)
                for slot, entry in zip(slots, events, strict=True)
            ],
        }

    @override("en")
    def get_files(self):
        schedule = self.schedule
        data = ScheduleRenderData(self.event, schedule)
        links = (
            {
                self.event.urls.base: "./",
                self.event.urls.schedule: page_href(data.schedule_page),
                self.event.urls.schedule_nojs: page_href(data.talk_list_page),
                self.event.urls.talks: page_href(data.talk_list_page),
                self.event.urls.speakers: page_href(data.speaker_list_page),
            }
            | {
                session["submission"].urls.public: page_href(session["filename"])
                for session in data.sessions.values()
            }
            | {
                speaker["profile"].urls.public: page_href(speaker["filename"])
                for speaker in data.speakers.values()
            }
        )
        links |= {url.full(): destination for url, destination in links.items()}
        files = {
            "assets/schedule.css": Path(
                finders.find("pretalx_static_schedule/schedule.css")
            ).read_bytes(),
            "assets/variables.css": render_to_string(
                "pretalx_static_schedule/layouts/variables.css",
                {
                    "event": self.event,
                    "tracks": data.tracks,
                    "tags": {
                        tag.pk: tag
                        for session in data.sessions.values()
                        for tag in session["tags"]
                    }.values(),
                },
            ).encode("utf-8"),
        }
        for name in (
            "bootstrap-icons.css",
            "color-scheme.js",
            "favorites.js",
            "fonts/bootstrap-icons.woff2",
            "no-avatar.png",
            "favicon.png",
        ):
            files[f"assets/{name}"] = Path(
                finders.find(f"pretalx_static_schedule/{name}")
            ).read_bytes()
        files["assets/logo.svg"] = Path(
            finders.find("pretalx_static_schedule/logo.svg")
        ).read_bytes()
        context = {
            "event": self.event,
            "schedule": schedule,
            "metadata": data.metadata,
            "days": data.days,
            "asset_prefix": "",
            "files": files,
            "links": links,
            "recording_urls": {
                urlsplit(link["url"])._replace(query="", fragment="").geturl()
                for session in data.sessions.values()
                for link in session["recording"]["links"]
            },
        }
        html_files = []
        for page in data.pages():
            page_context = context | page | {"page": page}
            if page["kind"] == "speakers":
                page_context["speakers"] = page["items"]
            elif page["kind"] == "favorites":
                page_context["favorites_ical"] = self._favorites_ical(schedule)
            name = page["filename"]
            files[name] = render_to_string(
                f"pretalx_static_schedule/{page['template']}", page_context
            ).encode("utf-8")
            html_files.append(name)
        for name in html_files:
            directory = posixpath.dirname(name) or "."

            def rewrite_link(match, directory=directory):
                url = unescape(match[2])
                if url not in links or re.search(
                    r'\brel="[^"]*\bexternal\b[^"]*"', match[1] + match[3]
                ):
                    return match[0]
                destination = links[url]
                path = posixpath.relpath(destination, directory)
                if destination.endswith("/"):
                    path += "/"
                return f"{match[1]}{escape(path)}{match[3]}"

            files[name] = re.sub(
                r'(<a\b[^>]*\bhref=")([^"]*)("[^>]*>)',
                rewrite_link,
                files[name].decode("utf-8"),
            ).encode("utf-8")
        return files
