import datetime as dt
from pathlib import PurePosixPath

from django.utils.formats import date_format
from django.utils.text import slugify
from django.utils.translation import get_language_info, override

from pretalx.schedule.interfaces.exporters import ScheduleData
from pretalx.submission.domain.queries.question import public_answers_for_speaker

from . import __version__
from .recording import recording_data


def page_href(filename):
    if PurePosixPath(filename).name == "index.html":
        return filename.removesuffix("index.html") or "./"
    return filename


def omit_backlink(kind, codes, parent):
    identities = set(codes)
    return len(identities) == 1 and parent == (kind, next(iter(identities)))


def language_name(code):
    try:
        return get_language_info(code)["name"]
    except KeyError:
        return code


class ScheduleRenderData:
    @override("en")
    def __init__(self, event, schedule):
        self.public_base = PurePosixPath(str(event.urls.base))
        self.schedule_page = self.public_filename(event.urls.schedule)
        self.talk_list_page = self.public_filename(event.urls.talks)
        self.speaker_list_page = self.public_filename(event.urls.speakers)
        self.metadata = {
            "title": str(event.name),
            "logo": event.logo,
            "banner": event.header_image,
            "schedule_version": schedule.version,
            "timezone": event.timezone,
            "exporter_version": __version__,
            "source_url": str(event.urls.schedule.full()),
            "schedule_href": page_href(self.schedule_page),
        }
        self.tracks = list(event.tracks.order_by("position", "pk"))
        self.rooms = list(event.rooms.order_by("position", "pk"))
        self.track_classes = {
            track.pk: f"fp-track-{slugify(str(track.name))}" for track in self.tracks
        }
        self.room_columns = {room.pk: index for index, room in enumerate(self.rooms)}
        self.track_names = {track.pk: str(track.name) for track in self.tracks}
        self.room_names = {room.pk: str(room.name) for room in self.rooms}
        self.days = list(ScheduleData(event, schedule=schedule, with_breaks=True).data)
        self.occurrences = {}
        slots_by_code = {}
        for index, day in enumerate(self.days, start=1):
            day["index"] = index
            day["date"] = day["start"].date().isoformat()
            day["label"] = date_format(day["start"], "l, F j")
            day["filename"] = f"days/{day['start']:%y-%m-%d}.html"
            day["attributes"] = {"data-day": day["date"]}
            day["talks"] = sorted(
                [slot for room in day["rooms"] for slot in room["talks"]],
                key=lambda slot: (slot.start, self.room_columns[slot.room_id], slot.pk),
            )
            day["occurrences"] = []
            for slot in day["talks"]:
                submission = slot.submission
                attributes = {
                    "data-kind": "session" if submission else "break",
                    "data-slot": str(slot.pk),
                    "data-day": day["date"],
                    "data-room": str(slot.room_id),
                }
                if submission:
                    attributes["data-session"] = submission.code
                    if submission.track_id:
                        attributes["data-track"] = str(submission.track_id)
                    slots_by_code.setdefault(submission.code, []).append(slot)
                occurrence = {
                    "id": slot.pk,
                    "slot": slot,
                    "attributes": attributes,
                    "title": submission.title if submission else slot.description,
                    "session_code": submission.code if submission else None,
                    "track_id": submission.track_id if submission else None,
                    "room_id": slot.room_id,
                    "room_name": str(slot.room.name),
                    "room_description": str(slot.room.description or ""),
                    "day": day["date"],
                    "start": slot.local_start,
                    "end": slot.local_end,
                    "duration": slot.duration,
                    "duration_iso": f"PT{slot.duration}M",
                    "duration_label": (
                        f"{slot.duration}m"
                        if slot.duration <= 60
                        else f"{slot.duration // 60}h"
                        + (f" {slot.duration % 60}m" if slot.duration % 60 else "")
                    ),
                    "day_index": index,
                    "signup_status": getattr(slot, "signup_status", None),
                }
                self.occurrences[slot.pk] = occurrence
                day["occurrences"].append(occurrence)
        self.sessions = {}
        self.speakers = {}
        for code, slots in slots_by_code.items():
            submission = slots[0].submission
            profiles = list(submission.sorted_speakers)
            attributes = {"data-kind": "session", "data-session": code}
            if submission.track_id:
                attributes["data-track"] = str(submission.track_id)
            self.sessions[code] = {
                "code": code,
                "filename": self.public_filename(submission.urls.public),
                "url": str(submission.urls.public),
                "submission": submission,
                "title": submission.title,
                "abstract": submission.abstract,
                "description": submission.description,
                "image": submission.image,
                "language": submission.content_locale,
                "language_name": language_name(submission.content_locale),
                "track": submission.track,
                "track_class": self.track_classes.get(submission.track_id, ""),
                "attributes": attributes,
                "slots": slots,
                "occurrences": [self.occurrences[slot.pk] for slot in slots],
                "speaker_codes": [profile.code for profile in profiles],
                "answers": list(submission.public_answers),
                "files": list(submission.public_resources),
                "tags": list(submission.tags.filter(is_public=True)),
                "recording": recording_data(submission),
                "recording_forbidden": submission.do_not_record,
            }
            for profile in profiles:
                if profile.code not in self.speakers:
                    self.speakers[profile.code] = {
                        "code": profile.code,
                        "filename": self.public_filename(profile.urls.public),
                        "url": str(profile.urls.public),
                        "profile": profile,
                        "name": profile.get_display_name(),
                        "biography": profile.biography,
                        "image": profile.avatar if event.cfp.request_avatar else None,
                        "language": None,
                        "answers": list(public_answers_for_speaker(profile)),
                        "attributes": {
                            "data-kind": "speaker",
                            "data-speaker": profile.code,
                        },
                        "slots": [],
                        "session_codes": [],
                    }
                speaker = self.speakers[profile.code]
                speaker["slots"].extend(slots)
                speaker["session_codes"].append(code)
        for speaker in self.speakers.values():
            speaker["slots"].sort(key=lambda slot: (slot.start, slot.pk))
            speaker["occurrences"] = [
                self.occurrences[slot.pk] for slot in speaker["slots"]
            ]
            speaker["submission_count"] = len(speaker["session_codes"])
        self.sorted_speakers = sorted(
            self.speakers.values(),
            key=lambda speaker: (speaker["name"].casefold(), speaker["code"]),
        )
        self.navigation = [
            {
                "kind": "sessions",
                "label": "Sessions",
                "items": [
                    {
                        "label": "Schedule Calendar",
                        "filename": self.schedule_page,
                        "icon": "calendar-week",
                        "attributes": {},
                    },
                    {
                        "label": "Schedule List",
                        "filename": self.talk_list_page,
                        "icon": "list-ul",
                        "attributes": {},
                    },
                ],
            },
            {
                "kind": "days",
                "label": "Days",
                "items": [
                    {
                        "label": day["label"],
                        "date": day["date"],
                        "index": day["index"],
                        "icon": f"{day['index']}-square",
                        "filename": day["filename"],
                        "attributes": day["attributes"],
                    }
                    for day in self.days
                ],
            },
            {
                "kind": "speakers",
                "label": "Speakers",
                "items": [
                    {
                        "label": "Speakers",
                        "icon": "people",
                        "filename": self.speaker_list_page,
                        "attributes": {},
                    }
                ],
            },
            {
                "kind": "favorites",
                "label": "My Schedule",
                "items": [
                    {
                        "label": "My Schedule",
                        "icon": "bookmark",
                        "filename": "favorites/index.html",
                        "attributes": {},
                    }
                ],
            },
            {
                "kind": "tracks",
                "label": "Tracks",
                "items": [
                    {
                        "label": self.track_names[track.pk],
                        "filename": f"tracks/{track.pk}.html",
                        "attributes": {"data-track": str(track.pk)},
                    }
                    for track in self.tracks
                ],
            },
            {
                "kind": "rooms",
                "label": "Rooms",
                "items": [
                    {
                        "label": self.room_names[room.pk],
                        "filename": f"rooms/{room.pk}.html",
                        "attributes": {"data-room": str(room.pk)},
                    }
                    for room in self.rooms
                ],
            },
        ]

    def public_filename(self, url):
        return (
            PurePosixPath(str(url)).relative_to(self.public_base) / "index.html"
        ).as_posix()

    def session_view(
        self, code, *, occurrence=None, parent=None, expand=None, view="summary"
    ):
        if expand is None:
            expand = view == "detail"
        session = self.sessions[code]
        attributes = session["attributes"] | {"data-view": view}
        if occurrence is not None:
            attributes |= occurrence["attributes"]
        speakers = []
        if not omit_backlink("speaker", session["speaker_codes"], parent):
            for speaker_code in session["speaker_codes"]:
                if parent == ("speaker", speaker_code):
                    continue
                speaker = self.speakers[speaker_code]
                speakers.append(
                    self.speaker_view(
                        speaker_code, parent=("session", code), expand=False
                    )
                    if expand
                    else {
                        "code": speaker_code,
                        "name": speaker["name"],
                        "filename": speaker["filename"],
                        "url": speaker["url"],
                        "attributes": speaker["attributes"],
                    }
                )
        return session | {
            "view": view,
            "attributes": attributes,
            "occurrences": [occurrence]
            if occurrence is not None
            else session["occurrences"],
            "speakers": speakers,
            "relationship_mode": "summaries" if expand else "references",
            "grid_style": occurrence.get("grid_style", "") if occurrence else "",
        }

    def speaker_view(self, code, *, parent=None, expand=None, view="summary"):
        if expand is None:
            expand = view == "detail"
        speaker = self.speakers[code]
        presentations = []
        presentation_codes = set()
        if not omit_backlink("session", speaker["session_codes"], parent):
            for occurrence in speaker["occurrences"]:
                session_code = occurrence["session_code"]
                if parent == ("session", session_code):
                    continue
                if not expand and session_code in presentation_codes:
                    continue
                presentation_codes.add(session_code)
                session = self.sessions[session_code]
                presentations.append(
                    self.session_view(
                        session_code,
                        occurrence=occurrence,
                        parent=("speaker", code),
                        expand=False,
                    )
                    if expand
                    else {
                        "code": session_code,
                        "title": session["title"],
                        "language": session["language"],
                        "filename": session["filename"],
                        "url": session["url"],
                        "occurrence": occurrence,
                        "attributes": occurrence["attributes"],
                    }
                )
        return speaker | {
            "view": view,
            "answers": speaker["answers"]
            if view == "detail"
            else [
                answer
                for answer in speaker["answers"]
                if answer.question.variant != "file"
            ],
            "attributes": speaker["attributes"] | {"data-view": view},
            "presentations": presentations,
            "relationship_mode": "summaries" if expand else "references",
        }

    def filtered_days(self, field, value):
        days = []
        for day in self.days:
            occurrences = [item for item in day["occurrences"] if item[field] == value]
            if occurrences:
                days.append(
                    day
                    | {
                        "occurrences": occurrences,
                        "talks": [item["slot"] for item in occurrences],
                    }
                )
        return days

    def page(self, kind, filename, title):
        return {
            "kind": kind,
            "filename": filename,
            "title": title,
            "attributes": {"data-page": kind},
            "asset_prefix": "../" * len(PurePosixPath(filename).parent.parts),
            "navigation": [
                group
                | {
                    "items": [
                        item
                        | {
                            "href": page_href(item["filename"]),
                            "is_current": item["filename"] == filename,
                        }
                        for item in group["items"]
                    ]
                }
                for group in self.navigation
            ],
        }

    def overview(self, kind, filename, title, days):
        groups = []
        for day in days:
            items = []
            for occurrence in day["occurrences"]:
                code = occurrence["session_code"]
                items.append(
                    self.session_view(code, occurrence=occurrence)
                    if code
                    else occurrence
                )
            groups.append(
                {
                    "date": day["date"],
                    "index": day["index"],
                    "label": day["label"],
                    "filename": day["filename"],
                    "attributes": day["attributes"],
                    "items": items,
                }
            )
        return self.page(kind, filename, title) | {"days": days, "groups": groups}

    def calendar(self):
        room_ids = {item["room_id"] for item in self.occurrences.values()}
        rooms = [room for room in self.rooms if room.pk in room_ids]
        room_columns = {room.pk: index for index, room in enumerate(rooms)}
        rows = ["[header] 3rem"]
        time_steps = []
        for day in self.days:
            occurrences = day["occurrences"]
            if not occurrences:
                rows.append(f"[day-{day['index']}] minmax(30px, auto)")
                day["grid_row"] = f"day-{day['index']}"
                continue
            for occurrence in occurrences:
                start = occurrence["start"]
                start = start.replace(
                    minute=start.minute // 5 * 5, second=0, microsecond=0
                )
                end = occurrence["end"]
                rounded_end = end.replace(
                    minute=end.minute // 5 * 5, second=0, microsecond=0
                )
                if rounded_end < end:
                    rounded_end += dt.timedelta(minutes=5)
                occurrence["grid_start"] = start
                occurrence["grid_end"] = max(
                    rounded_end, start + dt.timedelta(minutes=5)
                )
                occurrence["grid_style"] = (
                    f"grid-row-start: slice-{start:%Y-%m-%d_%H-%M}; "
                    f"grid-column: room-{room_columns[occurrence['room_id']]}; "
                    f"grid-row-end: slice-{occurrence['grid_end']:%Y-%m-%d_%H-%M}"
                )
            start = min(item["grid_start"] for item in occurrences) - dt.timedelta(
                minutes=30
            )
            end = max(item["grid_end"] for item in occurrences) + dt.timedelta(
                minutes=30
            )
            day["grid_row"] = f"day-{start:%Y-%m-%d_%H-%M}"
            rows.append(f"[{day['grid_row']}] minmax(30px, auto)")
            step = start
            while step < end:
                rows.append(f"[slice-{step:%Y-%m-%d_%H-%M}] minmax(5px, auto)")
                if step.minute in {0, 30}:
                    time_steps.append(
                        {"start": step, "end": step + dt.timedelta(minutes=5)}
                    )
                step += dt.timedelta(minutes=5)
        grid_css = (
            ".fahrplan-grid { "
            f"--total-rooms: {len(rooms)}; grid-template-rows: {' '.join(rows)}; "
            "grid-template-columns: 4rem "
            + " ".join(f"[room-{index}] 1fr" for index in room_columns.values())
            + " auto; }"
        )
        page = self.overview(
            "calendar", self.schedule_page, "Schedule Calendar", self.days
        )
        for group, day in zip(page["groups"], self.days, strict=True):
            group["grid_row"] = day["grid_row"]
        return page | {
            "template": "sessions/list.html",
            "time_steps": time_steps,
            "rooms": rooms,
            "grid_css": grid_css,
        }

    def pages(self):
        calendar = self.calendar()
        yield calendar | {"filename": "index.html", "asset_prefix": ""}
        yield calendar
        yield self.overview(
            "sessions", self.talk_list_page, "Schedule List", self.days
        ) | {"template": "sessions/list.html"}
        yield self.overview(
            "favorites", "favorites/index.html", "My Schedule", self.days
        ) | {"template": "favorites/list.html"}
        for day in self.days:
            yield self.overview("day", day["filename"], day["date"], [day]) | {
                "template": "sessions/list.html",
                "overview_day": day,
                "attributes": {"data-page": "day"} | day["attributes"],
            }
        for track in self.tracks:
            yield self.overview(
                "track",
                f"tracks/{track.pk}.html",
                self.track_names[track.pk],
                self.filtered_days("track_id", track.pk),
            ) | {
                "template": "tracks/detail.html",
                "track": track,
                "attributes": {"data-page": "track", "data-track": str(track.pk)},
            }
        for room in self.rooms:
            yield self.overview(
                "room",
                f"rooms/{room.pk}.html",
                self.room_names[room.pk],
                self.filtered_days("room_id", room.pk),
            ) | {
                "template": "rooms/detail.html",
                "room": room,
                "attributes": {"data-page": "room", "data-room": str(room.pk)},
            }
        for code, session in self.sessions.items():
            item = self.session_view(code, view="detail")
            yield self.page("session", session["filename"], session["title"]) | {
                "template": "sessions/detail.html",
                "item": item,
                "session": item,
                "submission": session["submission"],
                "slots": session["slots"],
                "speakers": item["speakers"],
                "recording": session["recording"],
            }
        for code, speaker in self.speakers.items():
            item = self.speaker_view(code, view="detail")
            yield self.page("speaker", speaker["filename"], speaker["name"]) | {
                "template": "speakers/detail.html",
                "item": item,
                "speaker": item,
            }
        yield self.page("speakers", self.speaker_list_page, "All speakers") | {
            "template": "speakers/list.html",
            "items": [
                self.speaker_view(speaker["code"]) for speaker in self.sorted_speakers
            ],
        }
