"""Deprecated routes: the board's headers become a warning at the caller's line."""

import json
import warnings

import pytest
from conftest import FakeResponse, FakeSerial, FakeSession, FakeTransport

import warpedpinball
from warpedpinball import DeprecatedRouteWarning, Machine, UnsupportedFirmwareError
from warpedpinball.transports.http import HttpTransport
from warpedpinball.transports.usb import RESPONSE_PREFIX, UsbTransport

OLD = "/api/game/status"
HEADERS = {"Deprecation": "true", "Link": '</api/game/live>; rel="successor-version"'}


def http_machine(*headers, **response) -> Machine:
    session = FakeSession()
    response.setdefault("text", '{"GameActive": true}')
    session.responses = [FakeResponse(headers=h, **response) for h in headers]
    return Machine(HttpTransport("192.168.1.42", session=session))


def usb_machine(*headers) -> Machine:
    lines = [
        (
            RESPONSE_PREFIX
            + json.dumps(
                {"route": OLD, "status": 200, "headers": h, "body": '{"GameActive": true}'}
            )
            + "\n"
        ).encode()
        for h in headers
    ]
    return Machine(UsbTransport("/dev/fake", timeout=0.5, _serial=FakeSerial(lines)))


@pytest.mark.parametrize("make", [http_machine, usb_machine])
def test_warns_once_at_the_callers_line_and_still_answers(make):
    machine = make(HEADERS, HEADERS)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        assert machine.game_status() == {"GameActive": True}
        assert machine.game_status() == {"GameActive": True}

    assert len(caught) == 1
    assert caught[0].filename == __file__
    warning = caught[0].message
    assert isinstance(warning, DeprecatedRouteWarning)
    assert (warning.path, warning.successor) == (OLD, "/api/game/live")
    assert warning.target == machine.transport.description
    assert "Use /api/game/live instead (Machine.game_live())." in str(warning)


def test_shown_by_default():
    # Python's default filters hide DeprecationWarning, but not FutureWarning.
    assert issubclass(warpedpinball.DeprecatedRouteWarning, FutureWarning)
    assert not issubclass(warpedpinball.DeprecatedRouteWarning, DeprecationWarning)


def test_each_route_warns_and_the_query_is_left_out():
    machine = http_machine(HEADERS, HEADERS, HEADERS)
    with pytest.warns(DeprecatedRouteWarning) as caught:
        machine.call("/api/a?x=1")
        machine.call("/api/a?x=2")
        machine.call("/api/b")
    assert [w.message.path for w in caught] == ["/api/a", "/api/b"]


@pytest.mark.parametrize("link", [None, '</docs>; rel="deprecation"'])
def test_date_value_lowercase_names_and_no_successor(link):
    headers = {"deprecation": "@1798675200"}
    if link:
        headers["link"] = link
    with pytest.warns(DeprecatedRouteWarning) as caught:
        http_machine(headers).call("/api/a")
    assert caught[0].message.successor is None
    assert "instead" not in str(caught[0].message)


def test_streamed_route_warns_at_the_consumers_line():
    machine = http_machine(HEADERS, chunks=[b"ab", b"cd"])
    with pytest.warns(DeprecatedRouteWarning) as caught:
        assert machine.memory_snapshot() == b"abcd"
    assert caught[0].filename == __file__


def test_a_failing_deprecated_route_warns_and_raises():
    machine = http_machine(HEADERS, status_code=404)
    with pytest.warns(DeprecatedRouteWarning), pytest.raises(UnsupportedFirmwareError):
        machine.game_status()


def test_no_headers_no_warning():
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        http_machine({}).game_status()
        usb_machine({}).game_status()


def test_game_live_falls_back_on_older_firmware_and_rechecks_after_version():
    transport = FakeTransport(
        {"/api/game/live": UnsupportedFirmwareError("/api/game/live"), OLD: {"GameActive": True}}
    )
    machine = Machine(transport)
    assert machine.game_live() == {"GameActive": True}
    assert machine.game_live() == {"GameActive": True}
    assert [call[0] for call in transport.calls] == ["/api/game/live", OLD, OLD]

    transport.responses["/api/game/live"] = {"GameActive": True, "Live": {"Goals": 3}}
    machine.version()  # what wait_until_reachable() calls after an update
    assert machine.game_live()["Live"] == {"Goals": 3}
