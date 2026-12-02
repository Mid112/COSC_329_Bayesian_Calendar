"""Single-user browser app on localhost, using the same planner as the CLI."""

from __future__ import annotations

import json
import logging
import secrets
import threading
import time
import webbrowser
from collections import OrderedDict
from datetime import UTC, datetime
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .calendar_api import CalendarError, LocalCalendar, event_bounds
from .demo import DEMO_NOW, demo_lecture, demo_profiles, updated_demo_profile
from .domain import Profile
from .planner import apply_plan, create_plan
from .web_google import WebGoogle

LOG = logging.getLogger(__name__)
MAX_REQUEST = 128_000
PREVIEW_TTL = 300
ASSETS = {
    "/": ("index.html", "text/html"),
    "/app.css": ("app.css", "text/css"),
    "/app.js": ("app.js", "text/javascript"),
}
POST_ROUTES = {
    "/api/preview",
    "/api/apply",
    "/api/google/configure",
    "/api/google/connect",
    "/api/google/disconnect",
}


def read_profile(data: dict) -> Profile:
    """Interpret the form's local wall times without using the browser's UTC offset."""
    if not isinstance(data, dict):
        raise ValueError("Enter your study preferences and exam details.")
    zone_name = data.get("timezone")
    if not isinstance(zone_name, str):
        raise ValueError("Choose a time zone.")
    try:
        zone = ZoneInfo(zone_name)
    except (ValueError, ZoneInfoNotFoundError):
        raise ValueError("Enter a valid time zone, such as America/Vancouver.") from None
    exams = data.get("exams")
    if not isinstance(exams, list) or not 1 <= len(exams) <= 20:
        raise ValueError("Enter between one and 20 exams.")
    converted = []
    for exam in exams:
        if not isinstance(exam, dict):
            raise ValueError("Enter each exam's name, date and time.")
        try:
            stamp = exam["exam_at"]
            if not isinstance(stamp, str) or "T" not in stamp:
                raise ValueError
            local = datetime.fromisoformat(stamp)
            if local.tzinfo is not None:
                raise ValueError
        except (KeyError, TypeError, ValueError):
            raise ValueError("Enter a date and local time for every exam.") from None
        first = local.replace(tzinfo=zone)
        second = first.replace(fold=1)
        if first.utcoffset() != second.utcoffset():
            raise ValueError("An exam is during a clock change. Choose an unambiguous local time.")
        converted.append({**exam, "exam_at": first.isoformat()})
    return Profile.from_dict({**data, "exams": converted})


@lru_cache(maxsize=1)
def simulations() -> list[dict]:
    results = []
    with TemporaryDirectory(prefix="study-scenarios-") as directory:
        path = Path(directory)
        for slug, name, description, profile in demo_profiles():
            calendar = LocalCalendar(path / f"{slug}.json")
            calendar.save_event(demo_lecture(), "lecture")
            plan = apply_plan(create_plan(profile, calendar, DEMO_NOW), calendar, DEMO_NOW)
            exam = profile.exams[0]
            results.append(
                {
                    "id": slug,
                    "name": name,
                    "description": description,
                    "stress": profile.stress,
                    "days": (exam.at.date() - DEMO_NOW.date()).days,
                    "concepts": [
                        {"name": c.name, "difficulty": c.difficulty, "mastery": c.mastery}
                        for c in exam.concepts
                    ],
                    "plan": plan,
                }
            )
        calendar = LocalCalendar(path / "replanning.json")
        calendar.save_event(demo_lecture(), "lecture")
        profile = demo_profiles()[0][3]
        before = apply_plan(create_plan(profile, calendar, DEMO_NOW), calendar, DEMO_NOW)
        after = apply_plan(
            create_plan(updated_demo_profile(profile), calendar, DEMO_NOW),
            calendar,
            DEMO_NOW,
        )
        results.append(
            {
                "id": "replanning",
                "name": "Replanning after a check-in",
                "description": "Mastery rises from low to high. Current stress rises to high.",
                "stress": "high",
                "days": 4,
                "plan": after,
                "before": before,
            }
        )
    return results


class Application:
    def __init__(self, directory: Path, google: WebGoogle | None = None):
        self.calendar_path = directory / "calendar.json"
        self.google = google or WebGoogle(directory)
        self.lock = threading.Lock()
        self.previews: OrderedDict[str, tuple[float, str, dict]] = OrderedDict()

    def calendar(self, mode: str):
        if mode == "practice":
            return LocalCalendar(self.calendar_path)
        if mode == "google":
            return self.google.calendar()
        raise ValueError("Choose a calendar.")

    def practice_events(self, timezone: str) -> list[dict]:
        with self.lock:
            events = LocalCalendar(self.calendar_path).events
        agenda = []
        for event in events:
            if event.get("status") == "cancelled":
                continue
            start, end = event_bounds(event, timezone)
            agenda.append(
                {
                    "title": event.get("summary") or "Calendar event",
                    "start": start.isoformat(),
                    "end": end.isoformat(),
                    "all_day": "date" in event["start"],
                }
            )
        return sorted(agenda, key=lambda event: event["start"])

    def preview(self, body: dict) -> dict:
        profile = read_profile(body.get("profile", {}))
        mode = body.get("mode", "practice")
        with self.lock:
            calendar = self.calendar(mode)
            now = datetime.now(UTC)
            if all(exam.at <= now for exam in profile.exams):
                raise ValueError("Enter at least one exam that starts in the future.")
            plan = create_plan(profile, calendar, now)
            key = secrets.token_urlsafe(24)
            self.previews[key] = (time.monotonic(), mode, plan)
            while len(self.previews) > 24:
                self.previews.popitem(last=False)
        return {"key": key, "plan": plan, "mode": mode}

    def apply(self, key: str) -> dict:
        if not isinstance(key, str):
            raise ValueError("Generate a fresh plan before saving.")
        with self.lock:
            preview = self.previews.pop(key, None)
            if preview is None or time.monotonic() - preview[0] > PREVIEW_TTL:
                raise ValueError("This preview has expired. Generate a fresh plan before saving.")
            _, mode, plan = preview
            self.previews.clear()
            result = apply_plan(plan, self.calendar(mode))
        return {"plan": result, "mode": mode}

    def post(self, path: str, body: dict, origin: str) -> dict:
        if path == "/api/preview":
            return self.preview(body)
        if path == "/api/apply":
            return self.apply(body.get("key"))
        with self.lock:
            if path == "/api/google/configure":
                self.google.configure(body.get("credentials"))
                self.previews.clear()
                return self.google.status()
            if path == "/api/google/connect":
                return {"url": self.google.start(f"{origin}/oauth/callback")}
            if path == "/api/google/disconnect":
                self.google.disconnect()
                self.previews.clear()
                return self.google.status()
        raise ValueError("Unknown operation.")


class Server(ThreadingHTTPServer):
    def __init__(self, port: int, app: Application):
        super().__init__(("127.0.0.1", port), Handler)
        self.app = app
        self.host = f"127.0.0.1:{self.server_port}"
        self.origin = f"http://{self.host}"


class Handler(BaseHTTPRequestHandler):
    server: Server

    def setup(self):
        self.request.settimeout(30)
        super().setup()

    def log_message(self, *args):
        # The OAuth callback URL contains a short-lived authorization code.
        pass

    def send_content(
        self,
        status: int,
        body: bytes,
        content_type: str,
        location: str | None = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; "
            "form-action 'self'; object-src 'none'",
        )
        if location:
            self.send_header("Location", location)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def send_json(self, status: int, data: dict) -> None:
        self.send_content(status, json.dumps(data, allow_nan=False).encode(), "application/json")

    def valid_host(self) -> bool:
        if self.headers.get("Host") == self.server.host:
            return True
        self.send_json(403, {"error": "Open the local address printed when the app starts."})
        return False

    def do_GET(self):
        if not self.valid_host():
            return
        request = urlsplit(self.path)
        path = request.path
        assets = files("study_planner").joinpath("web_assets")
        if path in ASSETS:
            name, media_type = ASSETS[path]
            self.send_content(200, assets.joinpath(name).read_bytes(), media_type)
        elif path == "/api/state":
            with self.server.app.lock:
                self.send_json(200, self.server.app.google.status())
        elif path == "/api/scenarios":
            self.send_json(200, {"scenarios": simulations()})
        elif path == "/api/practice-calendar":
            timezone = parse_qs(request.query).get("timezone", ["UTC"])[0]
            try:
                ZoneInfo(timezone)
                events = self.server.app.practice_events(timezone)
            except (ValueError, ZoneInfoNotFoundError, CalendarError, OSError):
                self.send_json(400, {"error": "The practice calendar could not be read."})
            else:
                self.send_json(200, {"events": events})
        elif path == "/oauth/callback":
            with self.server.app.lock:
                status = self.server.app.google.finish(parse_qs(request.query))
                self.server.app.previews.clear()
            self.send_content(303, b"", "text/plain", f"/?calendar={status}")
        elif path == "/favicon.ico":
            self.send_content(204, b"", "image/x-icon")
        else:
            self.send_json(404, {"error": "Page not found."})

    def do_POST(self):
        if not self.valid_host():
            return
        origin = self.server.origin
        if (
            self.headers.get("X-Study-Planner") != "1"
            or self.headers.get("Origin") not in (None, origin)
            or self.headers.get_content_type() != "application/json"
        ):
            self.send_json(403, {"error": "Open the planner in your browser and retry."})
            return
        if self.path not in POST_ROUTES:
            self.send_json(404, {"error": "Page not found."})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_REQUEST:
                self.send_json(413, {"error": "The request is empty or too large."})
                return
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError("Expected a JSON object.")
            result = self.server.app.post(self.path, body, origin)
        except (ValueError, TypeError, OverflowError) as exc:
            self.send_json(400, {"error": str(exc)})
        except CalendarError as exc:
            self.send_json(409, {"error": str(exc)})
        except OSError:
            LOG.exception("Local app could not access its data")
            self.send_json(500, {"error": "The planner could not access its local data. Retry."})
        else:
            self.send_json(200, result)


def serve(port: int, directory: Path, *, open_browser: bool) -> None:
    with Server(port, Application(directory)) as server:
        print(f"Study Planner is running at {server.origin}/", flush=True)
        print("Press Ctrl+C to stop the local app.", flush=True)
        if open_browser:
            threading.Thread(
                target=webbrowser.open,
                args=(f"{server.origin}/",),
                daemon=True,
            ).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
