"""RouteProvider over Amazon Location Service Routes v2 (`geo-routes` CalculateRoutes; AWS-MIGRATION §2 "Routes").

Request (botocore service model geo-routes 2020-11-19): Origin / Destination are `[longitude, latitude]`,
TravelMode "Car", MaxAlternatives, LegGeometryFormat "Simple" (so each leg's `Geometry.LineString` is a list of
`[lon, lat]`; with "FlexiblePolyline" it would be an encoded `Geometry.Polyline` instead).
Reply: `Routes[]` with `Summary.Distance` (m) / `Summary.Duration` (s), both optional, so the legs'
`VehicleLegDetails.Summary.Overview` are summed when the route summary is missing; `MajorRoadLabels[].RoadName.Value`
gives a "via" line. No route keys or API keys: the Lambda's IAM role carries `geo-routes:CalculateRoutes`.
Not run against the live service from the laptop (it is billed per request); tests use botocore's Stubber, which
validates the request against the service model.
"""
from __future__ import annotations


class RouteProviderError(Exception):
    pass


class LocationRoutes:
    source = "amazon-location"

    def __init__(self, region: str | None = None, client=None):
        if client is None:
            import boto3

            client = boto3.client("geo-routes", region_name=region)
        self.client = client

    def routes(self, origin: tuple[float, float], dest: tuple[float, float], max_alternatives: int = 2) -> list[dict]:
        (olat, olon), (dlat, dlon) = origin, dest
        try:
            r = self.client.calculate_routes(
                Origin=[float(olon), float(olat)], Destination=[float(dlon), float(dlat)], TravelMode="Car",
                MaxAlternatives=int(max_alternatives), LegGeometryFormat="Simple", DepartNow=True)
        except Exception as e:  # noqa: BLE001  (ClientError, endpoint errors: one clear error for the handler)
            code = getattr(e, "response", {}).get("Error", {}).get("Code", "") if hasattr(e, "response") else ""
            raise RouteProviderError(f"Amazon Location CalculateRoutes failed: {code or type(e).__name__}") from e
        out = []
        for rt in r.get("Routes") or []:
            line: list[list[float]] = []
            dist = dur = 0.0
            for leg in rt.get("Legs") or []:
                pts = (leg.get("Geometry") or {}).get("LineString") or []
                if line and pts and list(pts[0]) == line[-1]:
                    pts = pts[1:]
                line.extend([float(p[0]), float(p[1])] for p in pts)
                ov = (((leg.get("VehicleLegDetails") or {}).get("Summary") or {}).get("Overview") or {})
                dist += float(ov.get("Distance") or 0)
                dur += float(ov.get("Duration") or 0)
            sm = rt.get("Summary") or {}
            if sm.get("Distance") is not None:
                dist = float(sm["Distance"])
            if sm.get("Duration") is not None:
                dur = float(sm["Duration"])
            names = [((lb.get("RoadName") or {}).get("Value") or (lb.get("RouteNumber") or {}).get("Value"))
                     for lb in rt.get("MajorRoadLabels") or []]
            names = [n for n in names if n]
            if len(line) >= 2:
                out.append({"polyline": line, "distance_m": dist, "duration_s": dur,
                            "via": ", ".join(names[:2]) or None, "geometry": "amazon-location"})
        return out
