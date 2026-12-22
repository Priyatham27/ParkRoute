"""Separate coordinate domains. No Google content is cached here."""

import math
import os
from concurrent.futures import Future, ThreadPoolExecutor
from threading import Lock

import httpx
from pydantic import Field

from .domain import Model, dist, path


class Point(Model):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class RoutingError(Exception):
    pass


class SyntheticRoutingProvider:
    """Adapter used only by the grid planner."""

    path = staticmethod(path)
    distance = staticmethod(dist)


def seconds(value):
    if not isinstance(value, str) or not value.endswith("s"):
        raise RoutingError("Missing route duration")
    try:
        n = float(value[:-1])
    except ValueError:
        raise RoutingError("Invalid route duration") from None
    if not math.isfinite(n) or n < 0:
        raise RoutingError("Invalid route duration")
    return math.ceil(n)


def waypoint(point):
    return {
        "location": {
            "latLng": {"latitude": point["latitude"], "longitude": point["longitude"]}
        }
    }


def parse_leg(row):
    distance = row.get("distanceMeters", 0)
    if type(distance) != int or distance < 0:
        raise RoutingError("Invalid route distance")
    return {"seconds": seconds(row["duration"]), "meters": distance}


class GoogleRoutingProvider:
    def __init__(self, key=None, transport=None):
        self.key = (
            os.getenv("GOOGLE_ROUTES_API_KEY", "").strip() if key is None else key
        )
        self.transport = transport
        self.lock = Lock()
        self.pending = {}

    def post(self, endpoint, body, mask):
        if not self.key:
            raise RoutingError("Google Routes is not configured.")
        # Concurrent identical lookups share one response only until it completes.
        key = (endpoint, repr(body), mask)
        with self.lock:
            future = self.pending.get(key)
            if future is None:
                future = self.pending[key] = Future()
                owner = True
            else:
                owner = False
        if not owner:
            return future.result()
        try:
            with httpx.Client(
                timeout=httpx.Timeout(7, connect=3), transport=self.transport
            ) as client:
                response = client.post(
                    "https://routes.googleapis.com/" + endpoint,
                    json=body,
                    headers={"X-Goog-Api-Key": self.key, "X-Goog-FieldMask": mask},
                )
                response.raise_for_status()
                result = response.json()
        except (httpx.HTTPError, ValueError) as e:
            code = e.response.status_code if isinstance(e, httpx.HTTPStatusError) else 0
            message = {
                429: "Google routing quota reached.",
                401: "Google routing authorization failed.",
                403: "Google routing authorization failed.",
            }.get(code, "Road routing unavailable. Retry when connected.")
            future.set_exception(RoutingError(message))
        except Exception as e:  # noqa: BLE001 - propagate the same exception to every waiter
            future.set_exception(e)
        else:
            future.set_result(result)
        finally:
            with self.lock:
                self.pending.pop(key, None)
        return future.result()

    def driving(self, origin, bays):
        result = self.post(
            "distanceMatrix/v2:computeRouteMatrix",
            {
                "origins": [{"waypoint": waypoint(origin)}],
                "destinations": [{"waypoint": waypoint(b)} for b in bays],
                "travelMode": "DRIVE",
                "routingPreference": "TRAFFIC_AWARE",
            },
            "originIndex,destinationIndex,status,fallbackInfo,condition,duration,staticDuration,distanceMeters",
        )
        matrix = {}
        try:
            if not isinstance(result, list) or len(result) != len(bays):
                raise ValueError()
            for row in result:
                if row.get("status", {}).get("code", 0):
                    raise ValueError()
                if "fallbackInfo" in row:
                    raise RoutingError("Traffic-aware comparison unavailable.")
                index = row.get("destinationIndex", 0)
                if type(index) != int or not 0 <= index < len(bays) or index in matrix:
                    raise ValueError()
                cond = row.get("condition", "ROUTE_EXISTS" if "duration" in row else "ROUTE_NOT_FOUND")
                matrix[index] = (
                    parse_leg(row) if cond == "ROUTE_EXISTS" else None
                )
        except (KeyError, TypeError, ValueError, AttributeError):
            raise RoutingError("Incomplete traffic estimates.") from None
        return matrix

    def directions(self, points, mode):
        body = {
            "origin": waypoint(points[0]),
            "destination": waypoint(points[-1]),
            "travelMode": mode,
            "intermediates": [waypoint(x) for x in points[1:-1]],
        }
        if mode == "DRIVE":
            body["routingPreference"] = "TRAFFIC_AWARE"
        response = self.post(
            "directions/v2:computeRoutes",
            body,
            "fallbackInfo,routes.duration,routes.staticDuration,routes.distanceMeters,routes.polyline.encodedPolyline,routes.legs.duration,routes.legs.distanceMeters",
        )
        try:
            if response == {} or response.get("routes") == []:
                return None
            if "fallbackInfo" in response:
                raise RoutingError("Requested route preferences unavailable.")
            r = response["routes"][0]
            legs = [parse_leg(x) for x in r["legs"]]
            poly = r["polyline"]["encodedPolyline"]
            if len(legs) != len(points) - 1 or not isinstance(poly, str) or not poly:
                raise ValueError()
            return dict(
                **parse_leg(r),
                static=seconds(r.get("staticDuration") or r["duration"]),
                polyline=poly,
                legs=legs,
            )
        except (KeyError, TypeError, IndexError, ValueError, AttributeError):
            raise RoutingError("Incomplete road directions.") from None

    def evaluate(self, origin, bays, stops):
        drive = self.driving(origin, bays)
        with ThreadPoolExecutor(max_workers=5) as pool:
            tasks = {
                i: pool.submit(self.directions, [b, *stops, b], "WALK")
                for i, b in enumerate(bays)
                if drive[i]
            }
            return [(bays[i], drive[i], task.result()) for i, task in tasks.items()]
