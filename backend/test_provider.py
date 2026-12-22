import json

import httpx
import pytest

from .routing_provider import GoogleRoutingProvider, Point, RoutingError


def test_provider():
    calls = []

    def handler(request):
        b = json.loads(request.content)
        calls.append(b)
        assert request.headers["x-goog-fieldmask"]
        leg = {"duration": "80.3s", "distanceMeters": 43, "staticDuration": "56s"}
        if "Matrix" in request.url.path:
            return httpx.Response(
                200, json=[dict(leg, destinationIndex=0, condition="ROUTE_EXISTS")]
            )
        return httpx.Response(
            200,
            json={
                "routes": [
                    dict(
                        leg,
                        polyline={"encodedPolyline": "abc"},
                        legs=[leg] * (1 + len(b["intermediates"])),
                    )
                ]
            },
        )

    g = GoogleRoutingProvider("fixture", httpx.MockTransport(handler))
    p = {"latitude": 17, "longitude": 83}
    assert g.evaluate(p, [p], [p])[0][1]["seconds"] == 81
    assert g.directions([p, p], "DRIVE")["static"] == 56
    assert "routingPreference" not in calls[1] and calls[1]["travelMode"] == "WALK"
    assert all(
        c["routingPreference"] == "TRAFFIC_AWARE"
        for c in calls
        if c["travelMode"] == "DRIVE"
    )
    with pytest.raises(RoutingError):
        GoogleRoutingProvider("").driving(p, [p])
    with pytest.raises(ValueError):
        Point(latitude=91, longitude=0)
    with pytest.raises(ValueError):
        Point(latitude=0, longitude=float("nan"))


@pytest.mark.parametrize("status", [403, 429, 503])
def test_network_error(status):
    provider = GoogleRoutingProvider(
        "fixture", httpx.MockTransport(lambda request: httpx.Response(status))
    )
    p = {"latitude": 17, "longitude": 83}
    with pytest.raises(RoutingError):
        provider.driving(p, [p])


def test_traffic_fallback():
    provider = GoogleRoutingProvider(
        "fixture",
        httpx.MockTransport(
            lambda request: httpx.Response(200, json=[{"fallbackInfo": {}}])
        ),
    )
    p = {"latitude": 17, "longitude": 83}
    with pytest.raises(RoutingError, match="Traffic-aware"):
        provider.driving(p, [p])
