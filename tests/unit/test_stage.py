"""Unit tests for eestifloodrisk.stage and eestifloodrisk.stage_source.

Every stage value in this module is invented by the test author (for example
101, 202.5, 1.0100000000000002); none of them is a real measurement.
"""

import hashlib
import http.server
import io
import json
import re
import socket
import threading
from datetime import UTC, date, datetime, timedelta, timezone, tzinfo

import pytest

from eestifloodrisk import manifest, stage, stage_source
from eestifloodrisk.errors import InputError

FIXED_NOW = datetime(2026, 12, 24, 6, 33, 28, tzinfo=UTC)
RETRIEVED = "2026-12-24T06:33:28+00:00"

SUMMER = {
    2023: (datetime(2023, 3, 26, 1), datetime(2023, 10, 29, 1)),
    2024: (datetime(2024, 3, 31, 1), datetime(2024, 10, 27, 1)),
}


def local_stamp(utc_text):
    utc = datetime.strptime(utc_text, "%Y-%m-%dT%H:%M:%S")
    start, end = SUMMER[utc.year]
    hours = 3 if start <= utc < end else 2
    return (utc + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%S")


def hrow(utc, value, **overrides):
    row = {
        "jaam_kood": 41025,
        "jaam_nimi": "Tartu",
        "veekogu_nimi": "Emajõgi",
        "timeline_ts_utc": utc,
        "timeline_ts_local": local_stamp(utc),
        "aegrida_nimi": "WL avg",
        "vaartus": value,
    }
    row.update(overrides)
    return row


def drow(day, value, **overrides):
    row = {
        "parameter": "H",
        "startDate": day,
        "endDate": day,
        "value": value,
        "unit": "m",
    }
    row.update(overrides)
    return row


def raw(text):
    return f"__RAW__{text}__"


def rows_text(rows):
    return re.sub(r'"__RAW__(.*?)__"', r"\1", json.dumps(rows, ensure_ascii=False))


def make_record(series, first, last, rows):
    text = rows if isinstance(rows, str) else rows_text(rows)
    return stage_source.Record(
        series=series,
        first=first,
        last=last,
        url=stage_source.request_url(series, first, last),
        retrieved_at=RETRIEVED,
        sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
        response=text,
    )


def hourly_rows(first_day, last_day, base=100, skip=(), nulls=()):
    rows = []
    for day in range(first_day, last_day + 1):
        for hour in range(24):
            stamp = f"2024-03-{day:02d}T{hour:02d}:00:00"
            if stamp in skip:
                continue
            rows.append(hrow(stamp, None if stamp in nulls else base + hour))
    return rows


BASE_H = hourly_rows(1, 1)
BASE_H2 = hourly_rows(1, 2, skip={"2024-03-02T07:00:00"}, nulls={"2024-03-02T05:00:00"})
BASE_D = [drow("2024-03-01", 1.01), drow("2024-03-02", 2.03)]

BAD_PERIODS = [
    (date(2022, 1, 1), date(2022, 12, 31)),
    (date(2025, 6, 1), date(2025, 6, 2)),
    (date(2023, 12, 31), date(2024, 1, 1)),
    (date(2024, 3, 2), date(2024, 3, 1)),
]

CLOCK = [
    ("2023-03-26T00:00:00", 2, 3),
    ("2023-03-26T01:00:00", 3, 2),
    ("2023-10-29T00:00:00", 3, 2),
    ("2023-10-29T01:00:00", 2, 3),
    ("2024-03-31T00:00:00", 2, 3),
    ("2024-03-31T01:00:00", 3, 2),
    ("2024-10-27T00:00:00", 3, 2),
    ("2024-10-27T01:00:00", 2, 3),
]


def test_parse_day_ok():
    assert stage_source.parse_day("2024-03-01") == date(2024, 3, 1)


@pytest.mark.parametrize(
    "text",
    [
        "2024-3-1",
        "2024-03-1",
        "01-03-2024",
        "2024/03/01",
        "2024-03-01T00:00:00",
        "2024-02-30",
        "2024-13-01",
        "",
        " 2024-03-01",
    ],
)
def test_parse_day_rejects(text):
    with pytest.raises(InputError):
        stage_source.parse_day(text)


def test_check_period_ok():
    stage_source.check_period(date(2023, 1, 1), date(2023, 12, 31))
    stage_source.check_period(date(2024, 2, 29), date(2024, 2, 29))


def test_check_period_first_after_last():
    with pytest.raises(InputError):
        stage_source.check_period(date(2024, 3, 2), date(2024, 3, 1))


def test_check_period_two_years():
    with pytest.raises(InputError):
        stage_source.check_period(date(2023, 12, 31), date(2024, 1, 1))


@pytest.mark.parametrize("year", [2022, 2025])
def test_check_period_other_year(year):
    with pytest.raises(InputError) as exc:
        stage_source.check_period(date(year, 1, 1), date(year, 12, 31))
    msg = str(exc.value)
    assert "2023" in msg
    assert "2024" in msg
    assert "unseen" in msg


def test_request_url_hourly_exact():
    url = stage_source.request_url("hourly", date(2024, 3, 1), date(2024, 6, 30))
    expected = (
        "https://keskkonnaandmed.envir.ee/f_hydroseire?"
        "select=jaam_kood,jaam_nimi,veekogu_nimi,timeline_ts_utc,"
        "timeline_ts_local,aegrida_nimi,vaartus"
        "&jaam_kood=eq.41025"
        "&aegrida_nimi=eq.WL%20avg"
        "&timeline_ts_utc=gte.2024-03-01T00:00:00"
        "&timeline_ts_utc=lt.2024-07-01T00:00:00"
        "&order=timeline_ts_utc.asc"
    )
    assert url == expected


def test_request_url_daily_exact():
    url = stage_source.request_url("daily", date(2024, 1, 1), date(2024, 12, 31))
    expected = (
        "https://estmodel.envir.ee/stations/SJA7331000/measurements"
        "?parameter=H&start-year=2024&end-year=2024"
    )
    assert url == expected


def test_request_url_hourly_last_day_of_year():
    url = stage_source.request_url("hourly", date(2024, 1, 1), date(2024, 12, 31))
    assert "timeline_ts_utc=gte.2024-01-01T00:00:00" in url
    assert "timeline_ts_utc=lt.2025-01-01T00:00:00" in url


def test_request_url_daily_2023():
    url = stage_source.request_url("daily", date(2023, 5, 4), date(2023, 5, 4))
    assert url.endswith("start-year=2023&end-year=2023")


def test_request_url_unknown_series():
    with pytest.raises(InputError):
        stage_source.request_url("weekly", date(2024, 1, 1), date(2024, 1, 2))


@pytest.mark.parametrize("first,last", BAD_PERIODS)
def test_request_url_refuses_bad_period(first, last):
    with pytest.raises(InputError):
        stage_source.request_url("daily", first, last)


def test_normalise_hourly_base():
    result = stage.normalise(make_record("hourly", date(2024, 3, 1), date(2024, 3, 2), BASE_H2))
    assert result["data_kind"] == "official"
    assert result["series"] == "hourly"
    assert result["first"] == "2024-03-01"
    assert result["last"] == "2024-03-02"
    assert result["station"] == "Tartu, Emajõgi"
    assert result["counts"] == {
        "expected": 48,
        "reported": 46,
        "unchecked": 0,
        "withheld": 0,
        "missing": 2,
        "outside_period": 0,
    }
    assert result["lowest"] == {"time": "2024-03-01T00:00:00+00:00", "stage_cm": "100"}
    assert result["highest"] == {"time": "2024-03-01T23:00:00+00:00", "stage_cm": "123"}
    assert len(result["observations"]) == 48
    assert result["observations"][0] == {
        "time": "2024-03-01T00:00:00+00:00",
        "stage_cm": "100",
        "status": "reported",
        "source_value": "100",
        "source_unit": "cm",
    }
    null_row = result["observations"][29]
    assert null_row == {
        "time": "2024-03-02T05:00:00+00:00",
        "stage_cm": None,
        "status": "missing",
        "source_value": None,
        "source_unit": "cm",
    }
    skipped = result["observations"][31]
    assert skipped["time"] == "2024-03-02T07:00:00+00:00"
    assert skipped["status"] == "missing"
    assert skipped["stage_cm"] is None
    assert result["height_above_sea_level"]["value"] is None
    assert result["height_above_sea_level"]["reason"]
    assert (
        result["response_sha256"]
        == make_record("hourly", date(2024, 3, 1), date(2024, 3, 2), BASE_H2).sha256
    )


def test_normalise_daily_base():
    result = stage.normalise(make_record("daily", date(2024, 3, 1), date(2024, 3, 2), BASE_D))
    assert result["series"] == "daily"
    assert result["counts"]["expected"] == 2
    assert result["counts"]["reported"] == 2
    assert result["counts"]["missing"] == 0
    assert result["lowest"] == {"time": "2024-03-01", "stage_cm": "101"}
    assert result["highest"] == {"time": "2024-03-02", "stage_cm": "203"}
    assert result["observations"][0]["stage_cm"] == "101"
    assert result["observations"][0]["source_value"] == "1.01"
    assert result["observations"][0]["source_unit"] == "m"
    assert result["observations"][1]["stage_cm"] == "203"


def hourly_record(rows):
    return make_record("hourly", date(2024, 3, 1), date(2024, 3, 1), rows)


@pytest.mark.parametrize(
    "override",
    [
        {"jaam_kood": 41026},
        {"jaam_kood": "41025"},
        {"jaam_kood": True},
        {"jaam_nimi": "Tartu2"},
        {"veekogu_nimi": "Other river"},
        {"aegrida_nimi": "WL max"},
    ],
)
def test_hourly_wrong_station_fields(override):
    rows = [hrow("2024-03-01T00:00:00", 101, **override), *BASE_H[1:]]
    with pytest.raises(InputError) as exc:
        stage.normalise(hourly_record(rows))
    assert "1" in str(exc.value)


def test_hourly_extra_column():
    row = hrow("2024-03-01T00:00:00", 101)
    row["lisa"] = 1
    with pytest.raises(InputError):
        stage.normalise(hourly_record([row, *BASE_H[1:]]))
    base = stage.normalise(hourly_record(BASE_H))
    assert base["counts"]["reported"] == 24


def test_hourly_missing_column():
    row = hrow("2024-03-01T00:00:00", 101)
    del row["aegrida_nimi"]
    with pytest.raises(InputError):
        stage.normalise(hourly_record([row, *BASE_H[1:]]))
    base = stage.normalise(hourly_record(BASE_H))
    assert base["counts"]["reported"] == 24


@pytest.mark.parametrize(
    "bad",
    [
        "2024-03-01T00:00:00Z",
        "2024-03-01T00:00:00+00:00",
        "2024-03-01 00:00:00",
        "2024-02-30T00:00:00",
        "2024-03-01T00:30:00",
        "2024-03-01T00:00:01",
        "2024-03-01",
    ],
)
def test_hourly_malformed_stamp(bad):
    row = hrow("2024-03-01T00:00:00", 101, timeline_ts_utc=bad)
    with pytest.raises(InputError):
        stage.normalise(hourly_record([row, *BASE_H[1:]]))
    base = stage.normalise(hourly_record(BASE_H))
    assert base["counts"]["reported"] == 24


@pytest.mark.parametrize("utc,good,bad", CLOCK)
def test_clock_change_accepts_correct_offset(utc, good, bad):
    day = date.fromisoformat(utc[:10])
    utc_dt = datetime.strptime(utc, "%Y-%m-%dT%H:%M:%S")
    local = (utc_dt + timedelta(hours=good)).strftime("%Y-%m-%dT%H:%M:%S")
    row = hrow(utc, 101, timeline_ts_local=local)
    result = stage.normalise(make_record("hourly", day, day, [row]))
    assert result["counts"]["reported"] == 1


@pytest.mark.parametrize("utc,good,bad", CLOCK)
def test_clock_change_rejects_other_offset(utc, good, bad):
    day = date.fromisoformat(utc[:10])
    utc_dt = datetime.strptime(utc, "%Y-%m-%dT%H:%M:%S")
    local = (utc_dt + timedelta(hours=bad)).strftime("%Y-%m-%dT%H:%M:%S")
    row = hrow(utc, 101, timeline_ts_local=local)
    with pytest.raises(InputError):
        stage.normalise(make_record("hourly", day, day, [row]))
    good_row = hrow(utc, 101)
    assert stage.normalise(make_record("hourly", day, day, [good_row]))["counts"]["reported"] == 1


def daily_record(rows):
    return make_record("daily", date(2024, 3, 1), date(2024, 3, 2), rows)


@pytest.mark.parametrize(
    "override",
    [
        {"unit": "cm"},
        {"parameter": "T"},
        {"startDate": "2024-03-02"},
    ],
)
def test_daily_wrong_fields(override):
    rows = [drow("2024-03-01", 1.01, **override), drow("2024-03-02", 2.03)]
    with pytest.raises(InputError):
        stage.normalise(daily_record(rows))
    assert stage.normalise(daily_record(BASE_D))["counts"]["reported"] == 2


def test_daily_extra_key():
    row = drow("2024-03-01", 1.01)
    row["lisa"] = 1
    with pytest.raises(InputError):
        stage.normalise(daily_record([row, drow("2024-03-02", 2.03)]))
    assert stage.normalise(daily_record(BASE_D))["counts"]["reported"] == 2


def test_daily_missing_key():
    row = drow("2024-03-01", 1.01)
    del row["unit"]
    with pytest.raises(InputError):
        stage.normalise(daily_record([row, drow("2024-03-02", 2.03)]))
    assert stage.normalise(daily_record(BASE_D))["counts"]["reported"] == 2


def test_hourly_row_outside_period_rejected():
    rows = [*BASE_H, hrow("2024-03-02T00:00:00", 101)]
    with pytest.raises(InputError):
        stage.normalise(hourly_record(rows))
    assert stage.normalise(hourly_record(BASE_H))["counts"]["expected"] == 24


def test_daily_outside_period_in_year_counted():
    rows = [*BASE_D, drow("2024-03-05", 4.04)]
    result = stage.normalise(daily_record(rows))
    assert result["counts"]["outside_period"] == 1
    assert result["counts"]["expected"] == 2
    assert len(result["observations"]) == 2


def test_daily_row_other_year_rejected():
    rows = [*BASE_D, drow("2023-03-05", 4.04)]
    with pytest.raises(InputError):
        stage.normalise(daily_record(rows))
    assert stage.normalise(daily_record(BASE_D))["counts"]["outside_period"] == 0


def test_hourly_repeated_row():
    rows = [*BASE_H, hrow("2024-03-01T00:00:00", 100)]
    with pytest.raises(InputError) as exc:
        stage.normalise(hourly_record(rows))
    assert "repeated" in str(exc.value)


def test_hourly_conflicting_row():
    rows = [*BASE_H, hrow("2024-03-01T00:00:00", 999)]
    with pytest.raises(InputError) as exc:
        stage.normalise(hourly_record(rows))
    assert "conflicting" in str(exc.value)


def test_daily_repeated_row():
    rows = [*BASE_D, drow("2024-03-01", 1.01)]
    with pytest.raises(InputError) as exc:
        stage.normalise(daily_record(rows))
    assert "repeated" in str(exc.value)


def test_daily_conflicting_row():
    rows = [*BASE_D, drow("2024-03-01", 9.99)]
    with pytest.raises(InputError) as exc:
        stage.normalise(daily_record(rows))
    assert "conflicting" in str(exc.value)


def test_daily_repeated_outside_period():
    rows = [*BASE_D, drow("2024-03-05", 4.04), drow("2024-03-05", 4.04)]
    with pytest.raises(InputError) as exc:
        stage.normalise(daily_record(rows))
    assert "repeated" in str(exc.value)


def test_daily_unchecked_flag():
    rows = [drow("2024-03-01", 1.01, qualityFlag="UNCHECKED"), drow("2024-03-02", 2.03)]
    result = stage.normalise(daily_record(rows))
    assert result["counts"]["unchecked"] == 1
    obs = result["observations"][0]
    assert obs["status"] == "unchecked"
    assert obs["stage_cm"] == "101"
    assert result["lowest"] == {"time": "2024-03-01", "stage_cm": "101"}


def test_daily_outlier_withheld():
    rows = [
        drow("2024-03-01", raw("9.9900000000000002"), qualityFlag="OUTLIER"),
        drow("2024-03-02", 2.03),
    ]
    result = stage.normalise(daily_record(rows))
    assert result["counts"]["withheld"] == 1
    obs = result["observations"][0]
    assert obs["status"] == "withheld"
    assert obs["stage_cm"] is None
    assert obs["source_value"] == "9.9900000000000002"
    assert result["lowest"] == {"time": "2024-03-02", "stage_cm": "203"}
    assert result["highest"] == {"time": "2024-03-02", "stage_cm": "203"}


def test_daily_unknown_flag_rejected():
    rows = [drow("2024-03-01", 1.01, qualityFlag="BAD"), drow("2024-03-02", 2.03)]
    with pytest.raises(InputError):
        stage.normalise(daily_record(rows))
    assert stage.normalise(daily_record(BASE_D))["counts"]["reported"] == 2


def test_daily_null_flag_rejected():
    rows = [drow("2024-03-01", 1.01, qualityFlag=None), drow("2024-03-02", 2.03)]
    with pytest.raises(InputError):
        stage.normalise(daily_record(rows))
    assert stage.normalise(daily_record(BASE_D))["counts"]["reported"] == 2


def test_daily_binary_noise_above():
    rows = [drow("2024-03-01", raw("1.0100000000000002"))]
    result = stage.normalise(make_record("daily", date(2024, 3, 1), date(2024, 3, 1), rows))
    assert result["observations"][0]["stage_cm"] == "101"
    assert result["observations"][0]["source_value"] == "1.0100000000000002"


def test_daily_binary_noise_below():
    rows = [drow("2024-03-01", raw("1.0099999999999998"))]
    result = stage.normalise(make_record("daily", date(2024, 3, 1), date(2024, 3, 1), rows))
    assert result["observations"][0]["stage_cm"] == "101"
    assert result["observations"][0]["source_value"] == "1.0099999999999998"


def test_daily_thousandth_of_metre_rejected():
    rows = [drow("2024-03-01", raw("1.234"))]
    with pytest.raises(InputError):
        stage.normalise(make_record("daily", date(2024, 3, 1), date(2024, 3, 1), rows))
    good = stage.normalise(
        make_record("daily", date(2024, 3, 1), date(2024, 3, 1), [drow("2024-03-01", 1.23)])
    )
    assert good["observations"][0]["stage_cm"] == "123"


def test_hourly_four_decimals_rejected():
    rows = [hrow("2024-03-01T00:00:00", raw("101.2345"))]
    with pytest.raises(InputError):
        stage.normalise(hourly_record(rows))
    good = stage.normalise(hourly_record([hrow("2024-03-01T00:00:00", 101.234), *BASE_H[1:]]))
    assert good["observations"][0]["stage_cm"] == "101.234"


def test_hourly_trailing_zeros_accepted():
    rows = [hrow("2024-03-01T00:00:00", raw("101.2300"))]
    result = stage.normalise(hourly_record(rows))
    obs = result["observations"][0]
    assert obs["stage_cm"] == "101.23"
    assert obs["source_value"] == "101.2300"


def test_hourly_negative_accepted():
    rows = [hrow("2024-03-01T00:00:00", -12.5)]
    result = stage.normalise(hourly_record(rows))
    assert result["observations"][0]["stage_cm"] == "-12.5"
    assert result["lowest"]["stage_cm"] == "-12.5"


@pytest.mark.parametrize("value", ["-500", "5000"])
def test_stage_bounds_inside_accepted(value):
    rows = [hrow("2024-03-01T00:00:00", raw(value))]
    result = stage.normalise(hourly_record(rows))
    assert result["observations"][0]["stage_cm"] == value


@pytest.mark.parametrize("value", ["-500.1", "5000.1"])
def test_stage_bounds_outside_rejected(value):
    rows = [hrow("2024-03-01T00:00:00", raw(value))]
    with pytest.raises(InputError):
        stage.normalise(hourly_record(rows))
    good = stage.normalise(hourly_record(BASE_H))
    assert good["counts"]["reported"] == 24


@pytest.mark.parametrize("const", ["NaN", "Infinity", "-Infinity"])
def test_json_constants_rejected(const):
    rows = [hrow("2024-03-01T00:00:00", raw(const))]
    with pytest.raises(InputError):
        stage.normalise(hourly_record(rows))


def test_repeated_json_keys_rejected():
    text = rows_text([hrow("2024-03-01T00:00:00", 101)])
    text = text.replace('"jaam_kood": 41025', '"jaam_kood": 41025, "jaam_kood": 41025', 1)
    with pytest.raises(InputError):
        stage.normalise(make_record("hourly", date(2024, 3, 1), date(2024, 3, 1), text))


@pytest.mark.parametrize("value", ['"101"', "true"])
def test_value_wrong_type_rejected(value):
    rows = [hrow("2024-03-01T00:00:00", raw(value))]
    with pytest.raises(InputError):
        stage.normalise(hourly_record(rows))


def test_not_a_list_rejected():
    with pytest.raises(InputError):
        stage.normalise(make_record("hourly", date(2024, 3, 1), date(2024, 3, 1), '{"a": 1}'))


def test_empty_list_rejected():
    with pytest.raises(InputError) as exc:
        stage.normalise(make_record("hourly", date(2024, 3, 1), date(2024, 3, 1), "[]"))
    assert "no readings" in str(exc.value)


def test_only_null_values_rejected():
    rows = [hrow("2024-03-01T00:00:00", None), hrow("2024-03-01T01:00:00", None)]
    with pytest.raises(InputError) as exc:
        stage.normalise(hourly_record(rows))
    assert "no readings" in str(exc.value)


def test_shuffled_rows_same_result():
    rows = [drow("2024-03-01", 1.01), drow("2024-03-02", 2.03), drow("2024-03-03", 3.03)]
    first = date(2024, 3, 1)
    last = date(2024, 3, 3)
    a = stage.normalise(make_record("daily", first, last, rows))
    b = stage.normalise(make_record("daily", first, last, list(reversed(rows))))
    for key in ("counts", "lowest", "highest", "observations"):
        assert a[key] == b[key]
    hrows = hourly_rows(1, 2)
    c = stage.normalise(make_record("hourly", first, last, hrows))
    d = stage.normalise(make_record("hourly", first, last, list(reversed(hrows))))
    for key in ("counts", "lowest", "highest", "observations"):
        assert c[key] == d[key]


def test_tie_earliest_wins():
    rows = [
        drow("2024-03-02", 1.01),
        drow("2024-03-01", 1.01),
        drow("2024-03-03", 5.05),
        drow("2024-03-04", 5.05),
    ]
    result = stage.normalise(make_record("daily", date(2024, 3, 1), date(2024, 3, 4), rows))
    assert result["lowest"] == {"time": "2024-03-01", "stage_cm": "101"}
    assert result["highest"] == {"time": "2024-03-03", "stage_cm": "505"}


def test_daily_missing_day_listed_and_counted():
    rows = [drow("2024-03-01", 1.01)]
    result = stage.normalise(make_record("daily", date(2024, 3, 1), date(2024, 3, 3), rows))
    assert result["counts"] == {
        "expected": 3,
        "reported": 1,
        "unchecked": 0,
        "withheld": 0,
        "missing": 2,
        "outside_period": 0,
    }
    missing = [o for o in result["observations"] if o["status"] == "missing"]
    assert [o["time"] for o in missing] == ["2024-03-02", "2024-03-03"]
    assert all(o["stage_cm"] is None for o in missing)


def test_render_hourly_layout_bits():
    result = stage.normalise(hourly_record(BASE_H))
    text = stage.render(result)
    assert text.endswith("\n")
    assert not text.endswith("\n\n")
    assert text.startswith("OFFICIAL MEASUREMENTS.")
    assert "Expected:  24" in text
    assert "Missing:   0" in text
    assert "Lowest:    100 cm at 2024-03-01T00:00:00+00:00" in text
    assert "Highest:   123 cm at 2024-03-01T23:00:00+00:00" in text
    assert "Height above sea level: not given." in text
    assert "First missing:" not in text
    assert "Not used:" not in text


def test_render_first_missing_and_not_used():
    rows = [drow("2024-03-01", 1.01), drow("2024-03-05", 4.04)]
    result = stage.normalise(daily_record(rows))
    text = stage.render(result)
    assert "First missing: 2024-03-02" in text
    assert "Not used:  1 rows of the same year outside the period" in text


def test_manifest_official_gate():
    result = stage.normalise(daily_record(BASE_D))
    m = result["manifest"]
    assert m["units"] == "cm"
    assert m["licence_url"] == "https://creativecommons.org/licenses/by/4.0/"
    assert "retrieved 2026-12-24" in m["attribution"]
    manifest.check_manifest("stage", m, m["crs"], "cm", data_kind="official")
    with pytest.raises(InputError):
        manifest.check_manifest("stage", m, m["crs"], "cm")


def fake_download(payload, calls):
    def fake(url):
        calls.append(url)
        return payload

    return fake


def test_fetch_saves_and_loads_back(tmp_path):
    payload = rows_text(BASE_D).encode("utf-8")
    calls = []
    path = tmp_path / "stage.json"
    record = stage_source.fetch(
        "daily",
        date(2024, 3, 1),
        date(2024, 3, 2),
        path,
        download=fake_download(payload, calls),
        now=FIXED_NOW,
    )
    assert calls == [stage_source.request_url("daily", date(2024, 3, 1), date(2024, 3, 2))]
    assert stage_source.load_record(path) == record
    assert record.response == payload.decode("utf-8")
    assert record.retrieved_at == "2026-12-24T06:33:28+00:00"


def test_fetch_file_format_exact(tmp_path):
    payload = rows_text(BASE_D)
    path = tmp_path / "stage.json"
    stage_source.fetch(
        "daily",
        date(2024, 3, 1),
        date(2024, 3, 2),
        path,
        download=fake_download(payload.encode("utf-8"), []),
        now=FIXED_NOW,
    )
    text = path.read_text(encoding="utf-8")
    data = json.loads(text)
    assert text == json.dumps(data, ensure_ascii=False, indent=1) + "\n"
    keys = json.loads(text, object_pairs_hook=lambda pairs: [k for k, _ in pairs])
    assert keys == [
        "format",
        "series",
        "first",
        "last",
        "url",
        "retrieved_at",
        "sha256",
        "response",
    ]
    assert data["format"] == "eestifloodrisk-stage-1"
    assert data["response"] == payload


def test_fetch_existing_file_refused_and_unchanged(tmp_path):
    path = tmp_path / "stage.json"
    path.write_text("old content", encoding="utf-8")
    calls = []
    with pytest.raises(InputError) as exc:
        stage_source.fetch(
            "daily",
            date(2024, 3, 1),
            date(2024, 3, 2),
            path,
            download=fake_download(rows_text(BASE_D).encode("utf-8"), calls),
            now=FIXED_NOW,
        )
    assert "already exists" in str(exc.value)
    assert path.read_text(encoding="utf-8") == "old content"
    assert calls == []


def test_fetch_missing_folder_refused(tmp_path):
    path = tmp_path / "no_such_folder" / "stage.json"
    calls = []
    with pytest.raises(InputError):
        stage_source.fetch(
            "daily",
            date(2024, 3, 1),
            date(2024, 3, 2),
            path,
            download=fake_download(rows_text(BASE_D).encode("utf-8"), calls),
            now=FIXED_NOW,
        )
    assert calls == []
    assert not path.exists()


def test_fetch_bad_response_leaves_no_file(tmp_path):
    path = tmp_path / "stage.json"
    with pytest.raises(InputError):
        stage_source.fetch(
            "daily",
            date(2024, 3, 1),
            date(2024, 3, 2),
            path,
            download=fake_download(b"this is not json", []),
            now=FIXED_NOW,
        )
    assert not path.exists()


def test_fetch_non_utf8_refused(tmp_path):
    path = tmp_path / "stage.json"
    with pytest.raises(InputError):
        stage_source.fetch(
            "daily",
            date(2024, 3, 1),
            date(2024, 3, 2),
            path,
            download=fake_download(b"\xff\xfe\x00\x01", []),
            now=FIXED_NOW,
        )
    assert not path.exists()


@pytest.mark.parametrize("first,last", BAD_PERIODS)
def test_fetch_refuses_period_without_download(tmp_path, first, last):
    path = tmp_path / "stage.json"
    calls = []
    with pytest.raises(InputError):
        stage_source.fetch(
            "daily",
            first,
            last,
            path,
            download=fake_download(rows_text(BASE_D).encode("utf-8"), calls),
            now=FIXED_NOW,
        )
    assert calls == []
    assert not path.exists()


def make_saved(tmp_path):
    payload = rows_text(BASE_D)
    path = tmp_path / "record.json"
    stage_source.fetch(
        "daily",
        date(2024, 3, 1),
        date(2024, 3, 2),
        path,
        download=lambda url: payload.encode("utf-8"),
        now=FIXED_NOW,
    )
    return path


def rewrite(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def test_load_record_changed_response(tmp_path):
    path = make_saved(tmp_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["response"] = data["response"].replace("1.01", "1.02")
    rewrite(path, data)
    with pytest.raises(InputError) as exc:
        stage_source.load_record(path)
    assert "changed" in str(exc.value)


@pytest.mark.parametrize(
    "key,value",
    [
        ("url", "https://example.com/other"),
        ("series", "hourly"),
        ("format", "eestifloodrisk-stage-9"),
    ],
)
def test_load_record_bad_field(tmp_path, key, value):
    path = make_saved(tmp_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    data[key] = value
    rewrite(path, data)
    with pytest.raises(InputError):
        stage_source.load_record(path)


def test_load_record_extra_key(tmp_path):
    path = make_saved(tmp_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["extra"] = "x"
    rewrite(path, data)
    with pytest.raises(InputError):
        stage_source.load_record(path)


def test_load_record_missing_key(tmp_path):
    path = make_saved(tmp_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    del data["sha256"]
    rewrite(path, data)
    with pytest.raises(InputError):
        stage_source.load_record(path)


def test_load_record_repeated_key(tmp_path):
    path = make_saved(tmp_path)
    text = path.read_text(encoding="utf-8")
    marker = '"format": "eestifloodrisk-stage-1"'
    assert marker in text
    text = text.replace(marker, marker + ', "format": "eestifloodrisk-stage-1"', 1)
    path.write_text(text, encoding="utf-8")
    with pytest.raises(InputError):
        stage_source.load_record(path)


def test_load_record_broken_json(tmp_path):
    path = tmp_path / "broken.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(InputError):
        stage_source.load_record(path)


def test_load_record_missing_file(tmp_path):
    with pytest.raises(InputError):
        stage_source.load_record(tmp_path / "nope.json")


@pytest.mark.parametrize("stamp", ["2026-12-24T06:33:28", "2026-12-24T08:33:28+02:00"])
def test_load_record_retrieved_at_needs_utc_offset(tmp_path, stamp):
    path = make_saved(tmp_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["retrieved_at"] = stamp
    rewrite(path, data)
    with pytest.raises(InputError):
        stage_source.load_record(path)


class Handler(http.server.BaseHTTPRequestHandler):
    """Local stand-in for the source: each path answers in one way."""

    def do_GET(self):
        self.server.seen.append(self.path)
        body = b'[{"parameter": "H"}]'
        redirects = {"/moved": "/good", "/loop": "/back", "/back": "/loop"}
        status = {"/partial": 206, "/gone": 404}.get(self.path, 200)
        self.send_response(302 if self.path in redirects else status)
        if self.path in redirects:
            self.send_header("Location", redirects[self.path])
            body = b""
        if self.path != "/no-length":
            extra = 395 if self.path == "/cut" else 0
            self.send_header("Content-Length", f"{len(body) + extra:06d}")
        second = {"/two-lengths": "500", "/odd-length": "many"}.get(self.path)
        if second:
            self.send_header("Content-Length", second)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


@pytest.fixture
def source():
    with http.server.HTTPServer(("127.0.0.1", 0), Handler) as server:
        server.seen = []
        thread = threading.Thread(target=server.serve_forever, args=(0.01,))
        thread.start()
        yield server
        server.shutdown()
        thread.join()


def test_download_returns_the_bytes(source):
    url = f"http://127.0.0.1:{source.server_port}/good"
    assert stage_source.download(url) == b'[{"parameter": "H"}]'


@pytest.mark.parametrize(
    ("path", "message"),
    [
        ("/cut", "incomplete"),
        ("/two-lengths", "incomplete"),
        ("/odd-length", "incomplete"),
        ("/no-length", "incomplete"),
        ("/partial", "status 206"),
        ("/gone", "could not be read"),
        ("/moved", "could not be read"),
        ("/loop", "could not be read"),
    ],
)
def test_download_problems_are_refused(source, path, message):
    with pytest.raises(InputError, match=message):
        stage_source.download(f"http://127.0.0.1:{source.server_port}{path}")
    assert source.seen == [path]  # a redirect is never followed


def test_download_size_limit(source, monkeypatch):
    url = f"http://127.0.0.1:{source.server_port}/good"
    monkeypatch.setattr(stage_source, "MAX_BYTES", 20)
    assert len(stage_source.download(url)) == 20
    monkeypatch.setattr(stage_source, "MAX_BYTES", 19)
    with pytest.raises(InputError, match="larger"):
        stage_source.download(url)


def test_unreachable_source_is_refused():
    with socket.create_server(("127.0.0.1", 0)) as free:
        port = free.getsockname()[1]
    with pytest.raises(InputError, match="could not be read"):
        stage_source.download(f"http://127.0.0.1:{port}/good")


def test_overlong_integer_is_refused():
    rows = [hrow("2024-03-01T00:00:00", raw("1" * 5000))]
    with pytest.raises(InputError):
        stage.normalise(make_record("hourly", date(2024, 3, 1), date(2024, 3, 1), rows))


def test_negative_zero_is_shown_as_zero():
    rows = [hrow("2024-03-01T00:00:00", raw("-0.000"))]
    result = stage.normalise(make_record("hourly", date(2024, 3, 1), date(2024, 3, 1), rows))
    assert result["lowest"]["stage_cm"] == "0"
    assert result["observations"][0]["source_value"] == "-0.000"


def test_broken_unicode_in_a_saved_file_is_refused(tmp_path):
    path = tmp_path / "stage.json"
    rows = rows_text(BASE_D).encode("utf-8")
    stage_source.fetch(
        "daily",
        date(2024, 3, 1),
        date(2024, 3, 2),
        path,
        download=lambda url: rows,
        now=FIXED_NOW,
    )
    data = json.loads(path.read_text(encoding="utf-8"))
    data["response"] += "\ud800"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(InputError, match="was changed"):
        stage_source.load_record(path)


def test_station_code_must_be_a_whole_number():
    rows = [hrow("2024-03-01T00:00:00", 101, jaam_kood=raw("41025.0"))]
    with pytest.raises(InputError, match="station 41025"):
        stage.normalise(make_record("hourly", date(2024, 3, 1), date(2024, 3, 1), rows))


def test_row_covering_two_days_is_refused():
    rows = [drow("2024-03-01", 1.01, endDate="2024-03-02")]
    with pytest.raises(InputError, match="more than one day"):
        stage.normalise(make_record("daily", date(2024, 3, 1), date(2024, 3, 2), rows))


def test_half_past_the_hour_is_refused_even_when_both_stamps_agree():
    half = hrow("2024-03-01T01:30:00", 101)
    assert half["timeline_ts_local"] == "2024-03-01T03:30:00"
    with pytest.raises(InputError, match="minutes or seconds"):
        stage.normalise(
            make_record(
                "hourly",
                date(2024, 3, 1),
                date(2024, 3, 1),
                [hrow("2024-03-01T00:00:00", 101), half],
            )
        )


@pytest.mark.parametrize(
    ("value", "stage_cm"),
    [("-5.0000000001", "-500"), ("50.0000000001", "5000"), ("-5", "-500"), ("50", "5000")],
)
def test_daily_range_limits_are_accepted(value, stage_cm):
    rows = [drow("2024-03-01", raw(value))]
    result = stage.normalise(make_record("daily", date(2024, 3, 1), date(2024, 3, 1), rows))
    assert result["observations"][0]["stage_cm"] == stage_cm


@pytest.mark.parametrize("value", ["-5.01", "50.01"])
def test_daily_values_outside_the_range_are_refused(value):
    rows = [drow("2024-03-01", raw(value))]
    with pytest.raises(InputError, match="plausible range"):
        stage.normalise(make_record("daily", date(2024, 3, 1), date(2024, 3, 1), rows))


@pytest.mark.parametrize("utc", ["9999-12-31T23:00:00", "0001-01-01T00:00:00"])
def test_extreme_time_stamp_is_refused(utc):
    row = hrow("2024-03-01T00:00:00", 101, timeline_ts_utc=utc)
    with pytest.raises(InputError, match="Row 1 is on a day outside"):
        stage.normalise(make_record("hourly", date(2024, 3, 1), date(2024, 3, 1), [row]))


@pytest.mark.parametrize(
    ("series", "day"), [("daily", date(2025, 1, 1)), ("weekly", date(2024, 1, 1))]
)
def test_normalise_itself_checks_year_and_series(series, day):
    text = rows_text([drow(day.isoformat(), 1.01)])
    record = stage_source.Record(series, day, day, "", RETRIEVED, "", text)
    with pytest.raises(InputError, match=r"2023 and 2024|Unknown series"):
        stage.normalise(record)


def test_retrieval_time_has_whole_seconds(tmp_path):
    path = tmp_path / "stage.json"
    rows = rows_text(BASE_D).encode("utf-8")
    period = (date(2024, 3, 1), date(2024, 3, 2))
    stage_source.fetch("daily", *period, path, download=lambda url: rows, now=FIXED_NOW)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["retrieved_at"] = "2026-12-24T06:33:28.123456+00:00"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(InputError, match="retrieval time"):
        stage_source.load_record(path)


def fetch_daily(path, now=FIXED_NOW):
    rows = rows_text(BASE_D).encode("utf-8")
    period = (date(2024, 3, 1), date(2024, 3, 2))
    return stage_source.fetch("daily", *period, path, download=lambda url: rows, now=now)


class BadDisk(io.BytesIO):
    """Creates the file, then stops early: with an error, or silently."""

    def __init__(self, path, error):
        super().__init__()
        self.path, self.error = path, error

    def write(self, data):
        self.path.write_bytes(data[:3])
        if self.error:
            raise OSError("disk full")
        return 3


@pytest.mark.parametrize(("error", "message"), [(True, "disk full"), (False, "incomplete")])
def test_failed_write_leaves_no_file(tmp_path, monkeypatch, error, message):
    path = tmp_path / "stage.json"
    monkeypatch.setattr(stage_source, "open", lambda *_: BadDisk(path, error), raising=False)
    with pytest.raises(InputError, match=message) as refusal:
        fetch_daily(path)
    assert "was left" not in str(refusal.value)
    assert not path.exists()


def test_a_file_that_cannot_be_removed_is_named(tmp_path, monkeypatch):
    path = tmp_path / "stage.json"
    monkeypatch.setattr(stage_source, "open", lambda *_: BadDisk(path, True), raising=False)

    def refuse(self):
        raise PermissionError("in use")

    monkeypatch.setattr(type(path), "unlink", refuse)
    with pytest.raises(InputError, match="An unusable file was left there"):
        fetch_daily(path)


@pytest.mark.parametrize("check", ["exists", "is_dir"])
def test_denied_access_is_a_refusal(tmp_path, monkeypatch, check):
    def deny(self, **_):
        raise PermissionError("access denied")

    path = tmp_path / "stage.json"
    with monkeypatch.context() as patch:
        patch.setattr(type(path), check, deny)
        with pytest.raises(InputError, match="access denied"):
            fetch_daily(path)


def test_impossible_file_names_are_refused(tmp_path):
    path = tmp_path / "bad\0name"
    with pytest.raises(InputError):
        fetch_daily(path)
    with pytest.raises(InputError):
        stage_source.load_record(path)


@pytest.mark.parametrize(
    "now",
    [
        datetime.min.replace(tzinfo=timezone(timedelta(hours=2))),
        datetime.max.replace(tzinfo=timezone(timedelta(hours=-2))),
    ],
)
def test_impossible_retrieval_time_is_refused(tmp_path, now):
    path = tmp_path / "stage.json"
    with pytest.raises(InputError, match="retrieval time"):
        fetch_daily(path, now)
    assert not path.exists()


GOOD = b'[{"parameter": "H"}]'
CHUNKED = b"Transfer-Encoding: chunked\r\n"


def raw_answer(head, body, version=b"1.1"):
    """One exact HTTP answer from a local socket, for framing no server library sends."""
    listener = socket.create_server(("127.0.0.1", 0))

    def serve():
        with listener, listener.accept()[0] as connection:
            connection.recv(65536)
            connection.sendall(b"HTTP/" + version + b" 200 OK\r\n" + head + b"\r\n" + body)

    thread = threading.Thread(target=serve)
    thread.start()
    try:
        return stage_source.download(f"http://127.0.0.1:{listener.getsockname()[1]}/")
    finally:
        thread.join()


@pytest.mark.parametrize(
    ("head", "body"),
    [
        (b"Content-Length: 21\r\n", GOOD),
        (b"Content-Length: 19\r\n", GOOD),
        (b"Content-Length: +20\r\n", GOOD),
        (b"Content-Length:\r\n", b""),
        (b"Content-Length: 0\r\n", b""),
        (b": x\r\nContent-Length: 20\r\n", GOOD),
        (b"Content-Length: 20\r\nContent-Length: 20\r\n", GOOD),
        (b"Content-Length: 20\r\nbad\r\nContent-Length: 1\r\n", GOOD),
        (b"Content-Length: 20\r\nFrom x\r\n", GOOD),
        (b"From x\r\nContent-Length: 20\r\n", GOOD),
        (b"Content-Length: 31\r\n" + CHUNKED, b"14\r\n" + GOOD + b"\r\n0\r\n\r\n"),
        (CHUNKED + CHUNKED, b"14\r\n" + GOOD + b"\r\n0\r\n\r\n"),
        (b"Transfer-Encoding: gzip\r\n", b"14\r\n" + GOOD + b"\r\n0\r\n\r\n"),
        (CHUNKED, b"-" + b"F" * 25 + b"\r\n[]\r\n0\r\n\r\n"),
        (CHUNKED, b"F" * 5000 + b"\r\n[]\r\n0\r\n\r\n"),
        (CHUNKED, b"0x14\r\n" + GOOD + b"\r\n0\r\n\r\n"),
        (CHUNKED, b"14;a=b\r\n" + GOOD + b"\r\n0\r\n\r\n"),
        (CHUNKED, b"13\r\n" + GOOD + b"\r\n0\r\n\r\n"),
        (CHUNKED, b"14\r\n" + GOOD[:9]),
        (CHUNKED, b"14\r\n" + GOOD),
        (CHUNKED, b"14\r\n" + GOOD + b"XX0\r\n\r\n"),
        (CHUNKED, b"14\r\n" + GOOD + b"\r\n"),
        (CHUNKED, b"14\r\n" + GOOD + b"\r\n0\r\n"),
        (CHUNKED, b"14\r\n" + GOOD + b"\r\n0\r\nA: b\r\n\r\n"),
        (CHUNKED, b"14\r\n" + GOOD + b"\r\n0\r\n\r\n0"),
    ],
)
def test_answers_that_do_not_prove_they_are_complete_are_refused(head, body):
    with pytest.raises(InputError, match="incomplete or malformed"):
        raw_answer(head, body)


def test_chunks_in_http_1_0_are_refused():
    with pytest.raises(InputError, match="incomplete or malformed"):
        raw_answer(CHUNKED, b"14\r\n" + GOOD + b"\r\n0\r\n\r\n", version=b"1.0")


@pytest.mark.parametrize(
    ("head", "body"),
    [
        (b"Content-Length: " + b"0" * 5000 + b"20 \r\n", GOOD),
        (CHUNKED, b"14\r\n" + GOOD + b"\r\n0\r\n\r\n"),
        (
            b"transfer-encoding: Chunked \r\n",
            b"0A\r\n" + GOOD[:10] + b"\r\na\r\n" + GOOD[10:] + b"\r\n000\r\n\r\n",
        ),
    ],
)
def test_complete_answers_are_accepted(head, body):
    assert raw_answer(head, body) == GOOD


def test_chunk_marks_count_towards_the_size_limit(monkeypatch):
    body = b"14\r\n" + GOOD + b"\r\n0\r\n\r\n"
    monkeypatch.setattr(stage_source, "MAX_BYTES", len(body))
    assert raw_answer(CHUNKED, body) == GOOD
    monkeypatch.setattr(stage_source, "MAX_BYTES", len(body) - 1)
    with pytest.raises(InputError, match="larger"):
        raw_answer(CHUNKED, body)


class NoOffset(tzinfo):
    def utcoffset(self, _):
        return None


@pytest.mark.parametrize(
    "now",
    [
        datetime(2026, 12, 24),
        datetime(1900, 1, 1),
        datetime.min,
        datetime.max,
        datetime(2026, 12, 24, tzinfo=NoOffset()),
        datetime(2026, 12, 24, tzinfo=tzinfo()),
    ],
)
def test_retrieval_time_without_offset_is_refused_before_the_download(tmp_path, now):
    calls = []
    path = tmp_path / "stage.json"
    with pytest.raises(InputError, match="retrieval time"):
        stage_source.fetch(
            "daily", date(2024, 3, 1), date(2024, 3, 2), path, fake_download(b"[]", calls), now
        )
    assert not calls and not path.exists()
