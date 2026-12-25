"""Official flood-hazard maps at one point: what the publisher's polygons say, and no more.

This is an external comparison, not flood evidence. Live use is switched off, see LIVE_APPROVED.
Nothing is stored or logged, and no message contains an address, a box or text from the source.
"""

import http.client
import ssl
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import NamedTuple
from urllib.parse import urlencode

from eestifloodrisk import gml
from eestifloodrisk.decimals import MAX_DECIMALS, plain
from eestifloodrisk.errors import InputError
from eestifloodrisk.gml import SourceError
from eestifloodrisk.projection import to_geographic

# Changing this needs a separate change approved by the project owner. Nothing overrides it.
LIVE_APPROVED = False

ENDPOINT = "https://teenus.maaamet.ee/ows/yleujutusalad"
COORDINATE_SYSTEM = "urn:ogc:def:crs:EPSG::3301"

FAMILIES = {
    "nodir": "Coastal flood hazard",
    "dir": "Flood hazard area (Directive 2007/60/EC)",
}
RETURN_PERIODS = (10, 50, 100, 1000)  # years, from frequent to rare

CELL = 100  # metres; a request reveals only which cell the point is in
CONTROL_BOX: gml.Box = (6_300_000, 250_000, 6_670_000, 810_000)  # Estonia, no user location

FEATURES_PER_PAGE = 100
MAX_PAGES = 10  # per layer
MAX_REQUESTS = 40  # per run, like the next limits
MAX_TOTAL_BYTES = 20_000_000
MAX_SECONDS = 120
MAX_RESPONSE_BYTES = 10_000_000
MAX_REQUEST_SECONDS = 20
CHUNK_BYTES = 65_536
REFUSALS = (401, 403, 429, 503)  # after one of these, nothing more is sent

UNAVAILABLE = "SOURCE_UNAVAILABLE"
NO_DETERMINATION = "NO_DETERMINATION"
EDITION_UNKNOWN = "EDITION_UNKNOWN"
IN_AREA = "IN_PUBLISHED_AREA"
EDITION_FIELDS = ("aasta", "aruanne", "alus")

NOTES = (
    "NO_DETERMINATION means no published polygon was found at this point. "
    "It does not mean the place is safe or cannot flood.",
    "SOURCE_UNAVAILABLE means the source gave no usable answer. "
    "It is not a result about this place.",
    "Positional accuracy not stated.",
    "Defence treatment not verified.",
    "Edition as stated by publisher; current edition not verified.",
    "This is not an observed flood, a building prediction or an annual loss.",
    "Whether the published maps cover this place is not known.",
)
REASON_TEXT = {
    "timeout": "the source did not answer in time",
    "connection_failed": "the connection failed",
    "redirect": "the source pointed to another address, which is never followed",
    "refused_by_source": "the source refused the request",
    "http_status": "the source answered with an error status",
    "response_too_large": "the answer was too large",
    "wrong_content_type": "the answer was not of an XML type",
    "not_valid_xml": "the answer was not acceptable XML",
    "service_exception": "the source reported an error",
    "unexpected_structure": "the answer was not built as expected",
    "wrong_coordinate_system": "the answer was not in the expected coordinate system",
    "unsupported_geometry": "the answer used a kind of shape this program does not read",
    "invalid_geometry": "a shape in the answer was not valid",
    "limit_reached": "a limit of this program was reached before the answer was complete",
    "incomplete_pages": "the parts of the answer did not add up to a complete one",
    "axis_control_failed": "an empty answer could not be confirmed by a control request",
    "not_requested": "nothing was asked, because an earlier request ended the run",
}
FIELD_TEXT = {
    "aasta": "year (aasta)",
    "aruanne": "report (aruanne)",
    "alus": "basis (alus)",
    "toenaosus": "probability (toenaosus)",
}


class Reply(NamedTuple):
    status: int
    content_type: str
    body: bytes


Fetch = Callable[..., Reply]  # fetch(url, *, max_bytes, timeout)


# Permission


def check_position(easting: Decimal, northing: Decimal) -> None:
    """Refuse a place that is outside Estonia's surroundings or has its axes swapped."""
    try:
        to_geographic(easting, northing)
    except ArithmeticError as error:
        raise InputError("The program could not convert this position.") from error


def _require_approval() -> None:
    if not LIVE_APPROVED:
        raise InputError(
            "Live use is switched off until the project owner approves it. Nothing was sent."
        )


def check_command(easting: Decimal, northing: Decimal, live: bool) -> None:
    """Everything that must hold before the command may send anything."""
    check_position(easting, northing)
    if not live:
        raise InputError(
            "This command would send the approximate location (a 300 m box) to "
            "teenus.maaamet.ee. Nothing was sent. Add --live to allow it."
        )
    _require_approval()


# Network


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None  # the redirect then arrives as an ordinary answer with its own status


def fetch_https(url: str, *, max_bytes: int, timeout: float) -> Reply:
    """One GET request to the hazard service, with limits on size and on the total time."""
    _require_approval()
    if not url.startswith(f"{ENDPOINT}?"):
        raise InputError("Only the hazard-map service may be contacted. Nothing was sent.")
    body = bytearray()
    outcome: list[Reply | BaseException] = []

    def work():
        try:
            outcome.append(_download(url, body, max_bytes, timeout))
        except BaseException as error:  # handed to the caller below
            outcome.append(error)

    # The timeout of a socket restarts with every byte and does not cover the name lookup.
    # Waiting for a separate thread limits everything together.
    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    worker.join(timeout)
    result = outcome[0] if outcome else SourceError("timeout", len(body))
    if isinstance(result, BaseException):
        raise result
    return result


def _download(url: str, body: bytearray, max_bytes: int, timeout: float) -> Reply:
    """Fills `body`, so that the caller also knows how much had arrived when it stops waiting."""
    deadline = time.monotonic() + timeout
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "eestifloodrisk", "Accept-Encoding": "identity"},
        method="GET",
    )
    opener = urllib.request.build_opener(
        _NoRedirects(), urllib.request.HTTPSHandler(context=ssl.create_default_context())
    )
    try:
        with opener.open(request, timeout=timeout) as response:
            # read() waits for a full chunk, read1() only for the next piece from the network.
            real = isinstance(response, http.client.HTTPResponse)
            read = response.read1 if real else response.read
            while len(body) <= max_bytes:
                chunk = read(min(CHUNK_BYTES, max_bytes + 1 - len(body)))
                body += chunk
                if time.monotonic() >= deadline:
                    raise SourceError("timeout", len(body))
                if not chunk:
                    break
            if len(body) > max_bytes:
                raise SourceError("response_too_large", len(body))
            return Reply(response.status, response.headers.get("Content-Type", ""), bytes(body))
    except urllib.error.HTTPError as error:  # any status other than success; its text is not read
        with error:
            return Reply(error.code, "", b"")
    except (OSError, http.client.HTTPException) as error:
        cause = getattr(error, "reason", error)
        reason = "timeout" if isinstance(cause, TimeoutError) else "connection_failed"
        raise SourceError(reason, len(body)) from None


# Requests


def _box(easting: Decimal, northing: Decimal) -> gml.Box:
    """The 100 m cell of the point with one more cell on every side."""
    low_north, low_east = (CELL * (int(value) // CELL - 1) for value in (northing, easting))
    return low_north, low_east, low_north + 3 * CELL, low_east + 3 * CELL


def _url(layer: str, box: gml.Box, count: int, start: int) -> str:
    return f"{ENDPOINT}?" + urlencode(
        {
            "SERVICE": "WFS",
            "VERSION": "2.0.0",
            "REQUEST": "GetFeature",
            "TYPENAMES": layer,
            "SRSNAME": COORDINATE_SYSTEM,
            "OUTPUTFORMAT": "application/gml+xml; version=3.2",
            "BBOX": ",".join([*map(str, box), COORDINATE_SYSTEM]),
            "COUNT": count,
            "STARTINDEX": start,
        }
    )


class _Run:
    """Sends the requests of one lookup and keeps them within the limits of a run."""

    def __init__(self, fetch: Fetch, max_total_bytes: int, clock: Callable[[], float]):
        self.fetch = fetch
        self.clock = clock
        self.end = clock() + MAX_SECONDS
        self.bytes_left = max_total_bytes
        self.requests = 0
        self.refused = False

    def page(self, layer: str, box: gml.Box, count: int, start: int) -> gml.Page:
        seconds_left = self.end - self.clock()
        if (
            self.refused
            or self.requests >= MAX_REQUESTS
            or self.bytes_left <= 0
            or seconds_left <= 0
        ):
            raise SourceError("limit_reached")
        self.requests += 1
        reply = self._send(_url(layer, box, count, start), min(MAX_REQUEST_SECONDS, seconds_left))
        return gml.read_page(reply.content_type, reply.body, layer.removeprefix("ms:"))

    def _send(self, url: str, timeout: float) -> Reply:
        max_bytes = min(MAX_RESPONSE_BYTES, self.bytes_left)
        try:
            reply = self.fetch(url, max_bytes=max_bytes, timeout=timeout)
            self.bytes_left -= len(reply.body)
            if reply.status in REFUSALS:
                raise SourceError("refused_by_source")
            if 300 <= reply.status < 400:
                raise SourceError("redirect")
            if reply.status != 200:
                raise SourceError("http_status")
            if len(reply.body) > max_bytes:
                raise SourceError("response_too_large")
        except SourceError as error:
            self.bytes_left -= error.received
            self.refused |= error.reason == "refused_by_source"
            if error.reason == "response_too_large" and max_bytes < MAX_RESPONSE_BYTES:
                self.bytes_left = 0  # it was the limit of the run that cut this answer off
                raise SourceError("limit_reached") from None
            raise
        return reply


# Lookup


def _confirm_axis_order(run: _Run, layer: str) -> None:
    """A server that swaps the axes finds nothing at a point, so make sure it finds something."""
    page = run.page(layer, CONTROL_BOX, 1, 0)
    if page.returned != 1 or len(page.features) != 1 or page.matched == 0:
        raise SourceError("axis_control_failed")


def _ask(run: _Run, layer: str, easting: Decimal, northing: Decimal) -> dict:
    """State, matches and nearest edge of one layer. SourceError if anything is incomplete."""
    box = _box(easting, northing)
    point = gml.scaled(northing), gml.scaled(easting)
    matches: list[dict] = []
    distances: list[float] = []
    identifiers: set[str] = set()
    count, total = 0, None
    for _ in range(MAX_PAGES):
        page = run.page(layer, box, FEATURES_PER_PAGE, count)
        if not all(gml.touches(feature, box) for feature in page.features):
            raise SourceError("unexpected_structure")
        count += page.returned
        named = [feature.identifier for feature in page.features if feature.identifier]
        if (
            page.returned != len(page.features)
            or (None not in (page.matched, total) and page.matched != total)
            or len(set(named)) != len(named)
        ):
            raise SourceError("incomplete_pages")
        total = total if page.matched is None else page.matched
        if total is not None and count > total:
            raise SourceError("incomplete_pages")
        identifiers.update(named)

        for feature in page.features:
            inside, on_edge = gml.contains(feature, point)
            if inside:
                matches.append({**feature.fields, "on_edge": on_edge})
        distance = gml.edge_distance(page.features, point)
        if distance is not None:
            distances.append(distance)

        complete = page.matched == count  # never when the server says "unknown"
        one_page = complete and count == page.returned
        if not one_page and len(identifiers) != count:  # a name is missing or repeated
            raise SourceError("incomplete_pages")
        if (complete and page.has_next) or (not complete and page.returned == 0):
            raise SourceError("incomplete_pages")
        if complete:
            break
    else:
        raise SourceError("limit_reached")

    if count == 0:
        _confirm_axis_order(run, layer)
    if not matches:
        state = NO_DETERMINATION
    elif all(match[field] is not None for match in matches for field in EDITION_FIELDS):
        state = IN_AREA
    else:
        state = EDITION_UNKNOWN
    return {
        "state": state,
        "reason": None,
        "features": matches,
        "edge_within_100_m": bool(distances),
        "edge_distance_m": min(distances, default=None),
    }


def _unavailable(reason: str) -> dict:
    return {
        "state": UNAVAILABLE,
        "reason": reason,
        "features": [],
        "edge_within_100_m": None,
        "edge_distance_m": None,
    }


def _flags(layers: list[dict]) -> list[dict]:
    """Every place in the area of a frequent flood but not of a rarer one, which cannot be."""
    return [
        {
            "code": "INCONSISTENT",
            "family": family,
            "in_area_years": frequent["return_period_years"],
            "no_determination_years": rare["return_period_years"],
        }
        for family in FAMILIES
        for frequent in layers
        for rare in layers
        if frequent["family"] == rare["family"] == family
        and frequent["return_period_years"] < rare["return_period_years"]
        and frequent["state"] in (IN_AREA, EDITION_UNKNOWN)
        and rare["state"] == NO_DETERMINATION
    ]


def look_up(
    easting: Decimal,
    northing: Decimal,
    *,
    fetch: Fetch,
    max_total_bytes: int = MAX_TOTAL_BYTES,
    clock: Callable[[], float] = time.monotonic,
) -> dict:
    """What the eight published layers say at one point, as plain data for a report."""
    for name, value in (("easting", easting), ("northing", northing)):
        if (
            not isinstance(value, Decimal)
            or not value.is_finite()
            or value.as_tuple().exponent < -MAX_DECIMALS
        ):
            raise InputError(
                f"The {name} must be a finite Decimal with at most {MAX_DECIMALS} decimals."
            )
    check_position(easting, northing)

    retrieved = datetime.now(UTC)
    run = _Run(fetch, max_total_bytes, clock)
    layers = []
    for family, title in FAMILIES.items():
        for years in RETURN_PERIODS:
            layer = f"ms:yua_{family}_toenaosus_1_{years}_aasta_jooksul"
            sent_before = run.requests
            try:
                answer = _ask(run, layer, easting, northing)
            except SourceError as error:
                started = run.requests > sent_before
                answer = _unavailable(error.reason if started else "not_requested")
            layers.append(
                {
                    "layer": layer,
                    "family": family,
                    "family_title": title,
                    "return_period_years": years,
                    **answer,
                }
            )
    return {
        "schema": "hazard-lookup-1",
        "location": {
            "crs": "EPSG:3301",
            "easting": plain(easting),
            "northing": plain(northing),
        },
        "source": {
            "service": ENDPOINT,
            "retrieved_utc": retrieved.strftime("%Y-%m-%dT%H:%M:%SZ"),
        },
        "complete": all(layer["state"] != UNAVAILABLE for layer in layers),
        "layers": layers,
        "flags": _flags(layers),
        "notes": list(NOTES),
    }


def has_answer(result: dict) -> bool:
    return any(layer["state"] != UNAVAILABLE for layer in result["layers"])


# Text


def _printable(text: str) -> str:
    """Text from the source, with anything that could disturb a terminal shown as an escape."""
    return "".join(
        character if character.isprintable() else character.encode("unicode_escape").decode("ascii")
        for character in text
    )


def _layer_lines(layer: dict, flags: list[dict]) -> list[str]:
    lines = [f"  1 in {layer['return_period_years']} years: {layer['state']}"]
    if layer["reason"] is not None:
        return [*lines, f"    Reason: {layer['reason']} ({REASON_TEXT[layer['reason']]})"]
    for feature in layer["features"]:
        edition = "; ".join(
            f"{label}: {'not stated' if feature[field] is None else _printable(feature[field])}"
            for field, label in FIELD_TEXT.items()
        )
        lines.append(f"    Published area: {edition}")
        if feature["on_edge"]:
            lines.append("    The point is exactly on an edge of this area, which counts as in it.")
    if layer["edge_within_100_m"]:
        lines.append(f"    Nearest area edge: {layer['edge_distance_m']:.2f} m away")
    else:
        lines.append("    No area edge within 100 m")
    lines += [
        f"    {flag['code']}: in the area for 1 in {flag['in_area_years']} years, "
        "but not for this rarer case"
        for flag in flags
        if flag["family"] == layer["family"]
        and flag["no_determination_years"] == layer["return_period_years"]
    ]
    return lines


def render_hazard(result: dict) -> str:
    """Readable text. There is deliberately no overall verdict."""
    location, source = result["location"], result["source"]
    lines = [
        f"Location: easting {location['easting']} m, northing {location['northing']} m "
        f"({location['crs']})",
        f"Source: {source['service']}, retrieved {source['retrieved_utc']}",
    ]
    family = None
    for layer in result["layers"]:
        if layer["family"] != family:
            family = layer["family"]
            lines += ["", layer["family_title"]]
        lines += _layer_lines(layer, result["flags"])
    lines += ["", "Notes", *(f"  {note}" for note in result["notes"])]
    return "\n".join(lines) + "\n"
