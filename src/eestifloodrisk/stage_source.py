"""Download, save and reload the official Tartu stage readings."""

import hashlib
import http.client
import json
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib import request as url_request

from eestifloodrisk.errors import InputError

SERIES = ("daily", "hourly")
DEVELOPMENT_YEARS = (2023, 2024)
MAX_BYTES = 10_000_000
MAX_FILE_BYTES = 2 * MAX_BYTES + 10_000
FORMAT = "eestifloodrisk-stage-1"
KEYS = ("format", "series", "first", "last", "url", "retrieved_at", "sha256", "response")
DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
HEX_SIZE = re.compile(rb"[0-9A-Fa-f]+")
HTTP_1_1 = 11
MALFORMED = "The answer of the source is incomplete or malformed."


@dataclass(frozen=True)
class Record:
    series: str
    first: date
    last: date
    url: str
    retrieved_at: str
    sha256: str
    response: str


def parse_day(text: str) -> date:
    if not isinstance(text, str) or not DAY.fullmatch(text):
        raise InputError(f"{text!r} is not a day written as YYYY-MM-DD.")
    try:
        return date.fromisoformat(text)
    except ValueError as error:
        raise InputError(f"{text} is not a real calendar day.") from error


def check_period(first: date, last: date) -> None:
    if first > last:
        raise InputError("The first day is after the last day.")
    if first.year != last.year:
        raise InputError("The first day and the last day are not in the same calendar year.")
    if first.year not in DEVELOPMENT_YEARS:
        raise InputError(
            "This version reads only 2023 and 2024. Later years are kept unseen for testing."
        )


def request_url(series: str, first: date, last: date) -> str:
    check_period(first, last)
    if series == "hourly":
        upper = date.fromordinal(last.toordinal() + 1)
        return (
            "https://keskkonnaandmed.envir.ee/f_hydroseire"
            "?select=jaam_kood,jaam_nimi,veekogu_nimi,timeline_ts_utc,timeline_ts_local,"
            "aegrida_nimi,vaartus"
            "&jaam_kood=eq.41025"
            "&aegrida_nimi=eq.WL%20avg"
            f"&timeline_ts_utc=gte.{first.isoformat()}T00:00:00"
            f"&timeline_ts_utc=lt.{upper.isoformat()}T00:00:00"
            "&order=timeline_ts_utc.asc"
        )
    if series == "daily":
        return (
            "https://estmodel.envir.ee/stations/SJA7331000/measurements"
            f"?parameter=H&start-year={first.year}&end-year={last.year}"
        )
    raise InputError(f"Unknown series {series!r}; choose one of: {', '.join(SERIES)}.")


class _NoRedirect(url_request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None  # urllib then reports the redirect as an error


def _body(headers, version: int, raw: bytes) -> bytes:
    if headers.defects or headers.get_unixfrom() or headers.get_payload():
        raise InputError(MALFORMED)
    lengths = headers.get_all("Content-Length", [])
    encodings = headers.get_all("Transfer-Encoding", [])
    if len(lengths) == 1 and not encodings:
        # Compared as text, so any number of digits is safe. An empty answer is refused too:
        # http.client does not tell it from an answer cut inside its headers.
        if lengths[0].strip(" \t").lstrip("0") != str(len(raw)):
            raise InputError(MALFORMED)
        return raw
    if len(encodings) == 1 and not lengths and version == HTTP_1_1:
        if encodings[0].strip(" \t").lower() != "chunked":
            raise InputError(MALFORMED)
        return _chunks(raw)
    raise InputError(MALFORMED)


def _chunks(raw: bytes) -> bytes:
    out = bytearray()
    pos = 0
    while True:
        end = raw.find(b"\r\n", pos)
        if end < 0:
            raise InputError(MALFORMED)
        size_text = raw[pos:end]
        if not HEX_SIZE.fullmatch(size_text):
            raise InputError(MALFORMED)
        size = int(size_text, 16)
        pos = end + 2
        if size == 0:
            if raw[pos:] != b"\r\n":
                raise InputError(MALFORMED)
            return bytes(out)
        if len(raw) - pos < size + 2 or raw[pos + size : pos + size + 2] != b"\r\n":
            raise InputError(MALFORMED)
        out += raw[pos : pos + size]
        pos += size + 2


def download(url: str) -> bytes:
    raw = b""
    try:
        with url_request.build_opener(_NoRedirect).open(url, timeout=60) as response:
            status = response.status
            version = response.version
            headers = response.headers
            if status == 200:
                # response.fp is the raw socket stream; response.read() would decode chunks.
                raw = response.fp.read(MAX_BYTES + 1)
    except (OSError, http.client.HTTPException, ValueError) as error:
        raise InputError(f"The source could not be read: {error}") from error
    if status != 200:
        raise InputError(f"The source answered with status {status} instead of 200.")
    if len(raw) > MAX_BYTES:
        raise InputError(f"The source is larger than {MAX_BYTES} bytes.")
    return _body(headers, version, raw)


def _unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise InputError("The JSON text has an object with a repeated key.")
    return result


def _no_constant(name: str):
    raise InputError(f"The JSON text contains {name}, which is not a number.")


def read_json(text: str, what: str, parse_float=float):
    """Strict JSON: no repeated keys, NaN or infinity."""
    try:
        return json.loads(
            text,
            object_pairs_hook=_unique_keys,
            parse_constant=_no_constant,
            parse_float=parse_float,
        )
    except InputError:
        raise
    except (ValueError, RecursionError) as error:  # ValueError includes over-long integers
        raise InputError(f"{what} is not valid JSON.") from error


def _save(path: Path, data: bytes) -> None:
    """Write a new file completely or not at all."""
    try:
        handle = open(path, "xb")
    except (OSError, ValueError) as error:
        raise InputError(f"The file {path} could not be written: {error}") from error
    try:
        with handle:
            handle.write(data)
        if path.read_bytes() != data:
            raise OSError("the saved file is incomplete")
    except OSError as error:
        left = ""
        try:
            path.unlink()  # created above, so nothing of the user's is lost
        except OSError:
            left = " An unusable file was left there."
        raise InputError(f"The file {path} could not be written: {error}.{left}") from error


def fetch(
    series: str,
    first: date,
    last: date,
    path: Path,
    download=download,
    now: datetime | None = None,
) -> Record:
    url = request_url(series, first, last)
    path = Path(path)
    try:
        if path.exists():
            raise InputError(f"The file {path} already exists.")
        if not path.parent.is_dir():
            raise InputError(f"The folder {path.parent} does not exist.")
    except OSError as error:
        raise InputError(f"The place to save {path} could not be checked: {error}") from error
    moment = now or datetime.now(UTC)
    try:
        if moment.utcoffset() is None:
            raise InputError("The retrieval time must carry a UTC offset.")
        retrieved_at = moment.astimezone(UTC).replace(microsecond=0).isoformat()
    except (NotImplementedError, OverflowError) as error:
        raise InputError("The retrieval time cannot be expressed in UTC.") from error
    try:
        response = download(url).decode("utf-8")
    except UnicodeDecodeError as error:
        raise InputError(f"The source did not send valid UTF-8: {error}") from error
    record = Record(
        series=series,
        first=first,
        last=last,
        url=url,
        retrieved_at=retrieved_at,
        sha256=hashlib.sha256(response.encode("utf-8")).hexdigest(),
        response=response,
    )
    from eestifloodrisk import stage

    stage.normalise(record)
    payload = {
        "format": FORMAT,
        "series": series,
        "first": first.isoformat(),
        "last": last.isoformat(),
        "url": url,
        "retrieved_at": retrieved_at,
        "sha256": record.sha256,
        "response": response,
    }
    _save(path, (json.dumps(payload, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
    return record


def load_record(path: Path) -> Record:
    path = Path(path)
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_FILE_BYTES + 1)
    except (OSError, ValueError) as error:  # ValueError: a name no file can have
        raise InputError(f"The file {path} could not be read: {error}") from error
    if len(raw) > MAX_FILE_BYTES:
        raise InputError(f"The file {path} is larger than {MAX_FILE_BYTES} bytes.")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise InputError(f"The file {path} is not valid UTF-8: {error}") from error
    payload = read_json(text, f"The file {path}")
    if not isinstance(payload, dict) or set(payload) != set(KEYS):
        raise InputError(f"The file {path} does not have exactly the keys {', '.join(KEYS)}.")
    if any(not isinstance(payload[key], str) for key in KEYS):
        raise InputError(f"In {path} every field must be a string.")
    if payload["format"] != FORMAT:
        raise InputError(f"The file {path} has format {payload['format']!r}, not {FORMAT!r}.")
    series = payload["series"]
    if series not in SERIES:
        raise InputError(f"Unknown series {series!r} in {path}.")
    first = parse_day(payload["first"])
    last = parse_day(payload["last"])
    if payload["url"] != request_url(series, first, last):
        raise InputError(f"The address saved in {path} does not match the series and days.")
    retrieved_at = payload["retrieved_at"]
    try:
        moment = datetime.fromisoformat(retrieved_at)
    except ValueError as error:
        raise InputError(
            f"The retrieval time {retrieved_at!r} in {path} is not a real time."
        ) from error
    if moment.microsecond or moment.isoformat() != retrieved_at:
        raise InputError(f"The retrieval time in {path} is not like 2026-01-31T12:00:00+00:00.")
    if moment.utcoffset() != timedelta(0):
        raise InputError(f"The retrieval time {retrieved_at!r} in {path} is not UTC offset zero.")
    response = payload["response"]
    # "surrogatepass": broken Unicode in the file must end as a mismatch, not as a crash.
    if hashlib.sha256(response.encode("utf-8", "surrogatepass")).hexdigest() != payload["sha256"]:
        raise InputError("The saved response was changed.")
    return Record(series, first, last, payload["url"], retrieved_at, payload["sha256"], response)
