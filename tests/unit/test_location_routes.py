"""The Amazon Location Routes v2 adapter against botocore's Stubber (validates the request against the geo-routes
service model; no network, no AWS account). The reply below is a hand-made SIMULATED response in the documented shape."""
import pytest

boto3 = pytest.importorskip("boto3")
from botocore.stub import Stubber  # noqa: E402

from sba.adapters.aws.location_routes import LocationRoutes, RouteProviderError  # noqa: E402


def client(monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test")
    return boto3.client("geo-routes", region_name="ap-south-1")


def leg(points, dist, dur):
    return {"Geometry": {"LineString": points}, "TravelMode": "Car", "Type": "Vehicle",
            "VehicleLegDetails": {"AfterTravelSteps": [], "Arrival": {"Place": {"Position": points[-1]}},
                                  "Departure": {"Place": {"Position": points[0]}}, "Incidents": [], "Notices": [],
                                  "PassThroughWaypoints": [], "Spans": [], "Tolls": [], "TollSystems": [],
                                  "TravelSteps": [], "TruckRoadTypes": ["none"], "Zones": [],
                                  "Summary": {"Overview": {"Distance": dist, "Duration": dur}}}}


def test_request_shape_and_parse(monkeypatch):
    c = client(monkeypatch)
    reply = {"LegGeometryFormat": "Simple", "Notices": [], "PricingBucket": "test",
             "Routes": [
                 {"Legs": [leg([[77.70, 12.95], [77.69, 12.955]], 1200, 200),
                           leg([[77.69, 12.955], [77.68, 12.958]], 1300, 260)],
                  "MajorRoadLabels": [{"RoadName": {"Value": "Old Airport Road"}}],
                  "Summary": {"Distance": 2510, "Duration": 470}},
                 {"Legs": [leg([[77.70, 12.95], [77.68, 12.958]], 2600, 500)], "MajorRoadLabels": []},
             ]}
    with Stubber(c) as stub:
        stub.add_response("calculate_routes", reply, {
            "Origin": [77.70, 12.95], "Destination": [77.68, 12.958], "TravelMode": "Car", "MaxAlternatives": 2,
            "LegGeometryFormat": "Simple", "DepartNow": True})
        out = LocationRoutes(client=c).routes((12.95, 77.70), (12.958, 77.68), 2)
    assert len(out) == 2
    assert out[0]["polyline"] == [[77.70, 12.95], [77.69, 12.955], [77.68, 12.958]]  # legs joined, shared point once
    assert (out[0]["distance_m"], out[0]["duration_s"], out[0]["via"]) == (2510.0, 470.0, "Old Airport Road")
    assert (out[1]["distance_m"], out[1]["duration_s"], out[1]["via"]) == (2600.0, 500.0, None)  # from the legs
    assert all(r["geometry"] == "amazon-location" for r in out)


def test_service_error_becomes_provider_error(monkeypatch):
    c = client(monkeypatch)
    with Stubber(c) as stub:
        stub.add_client_error("calculate_routes", service_error_code="AccessDeniedException", http_status_code=403)
        with pytest.raises(RouteProviderError, match="AccessDeniedException"):
            LocationRoutes(client=c).routes((12.95, 77.70), (12.958, 77.68), 2)
