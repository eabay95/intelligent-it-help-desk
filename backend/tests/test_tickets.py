import os
import smtplib
from contextlib import contextmanager
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateSchema, DropSchema

import main
from app.api.auth import verified_user_id
from app.database import get_db
from app.models.conversation import (
    ClassificationFeedback,
    TicketMessage,
    TicketMessageEmail,
)
from app.models.profile import Profile
from app.models.ticket import Base, utc_now
from app.services import classifier, message_email
from app.services.routing import initial_priority

TICKET = {"title": " VPN keeps dropping ", "description": "Connection drops every few minutes."}
VALID_PREDICTION = {"category": "Network", "confidence": 0.85, "model_version": "v1"}
EMPLOYEE_ID = UUID("0e98bd2f-f7fe-4a4c-b7c0-84252c2477d0")
OTHER_ID = UUID("b717e982-7336-4896-ad93-5d9866a9920e")
TECHNICIAN_ID = UUID("93beb6ba-a431-4e8c-b036-724f14b8ddf5")
SECOND_TECHNICIAN_ID = UUID("ae57f683-c463-4b34-b2d3-4fd04627641e")
PROFILES = {
    "employee": EMPLOYEE_ID, "other-employee": OTHER_ID,
    "technician": TECHNICIAN_ID, "technician-two": SECOND_TECHNICIAN_ID,
}
TECH = {"Authorization": "Bearer technician"}
SECOND_TECH = {"Authorization": "Bearer technician-two"}
OTHER = {"Authorization": "Bearer other-employee"}


@pytest.fixture
def database(tmp_path, monkeypatch):
    url = os.getenv("TEST_DATABASE_URL")
    engine = create_engine(url or f"sqlite:///{tmp_path / 'tickets.db'}")
    schema = None
    if url:
        schema = f"helpdesk_test_{uuid4().hex}"
        with engine.begin() as connection:
            connection.execute(CreateSchema(schema))
        engine = engine.execution_options(schema_translate_map={None: schema})

    def get_test_db():
        with Session(engine) as db:
            yield db

    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add_all(Profile(
            id=user_id, full_name=f"Test {token}", role="technician" if token.startswith("technician") else "employee",
            created_at=utc_now(), updated_at=utc_now(),
        ) for token, user_id in PROFILES.items())
        db.commit()
    monkeypatch.setitem(main.api.dependency_overrides, get_db, get_test_db)
    yield engine
    if schema:
        with engine.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True))
    engine.dispose()


@pytest.fixture
def new_client(database, monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://auth.example.test")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "test-publishable")

    def auth_server(request):
        assert str(request.url) == "https://auth.example.test/auth/v1/user"
        assert request.headers["apikey"] == "test-publishable"
        token = request.headers["Authorization"].removeprefix("Bearer ")
        if token == "offline":
            raise httpx.ConnectError("Auth provider offline")
        if token not in PROFILES:
            return httpx.Response(401, json={"message": token})
        return httpx.Response(200, json={
            "id": str(PROFILES[token]), "user_metadata": {"role": "technician"}
        })

    @contextmanager
    def connected_client(token="employee"):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        with TestClient(main.app, headers=headers) as test_client:
            with httpx.Client(transport=httpx.MockTransport(auth_server)) as auth_http:
                main.api.state.auth_http = auth_http
                yield test_client

    return connected_client


@pytest.fixture
def client(new_client):
    with new_client() as test_client:
        yield test_client


def mock_classifier(monkeypatch, payload, status=200):
    seen = []

    def post(url, *, json, timeout):
        seen.append((url, json, timeout))
        return httpx.Response(status, request=httpx.Request("POST", url), json=payload)

    monkeypatch.setattr(classifier.httpx, "post", post)
    return seen


def test_health(client):
    assert client.get("/health").json()["status"] == "ok"


def test_create_retrieve_and_filter_ticket(client, monkeypatch):
    seen = mock_classifier(monkeypatch, VALID_PREDICTION)
    response = client.post("/tickets", json=TICKET)
    assert response.status_code == 201
    ticket = response.json()
    assert ticket["title"] == TICKET["title"].strip()
    assert ticket["description"] == TICKET["description"]
    assert ticket["requester_id"] == str(EMPLOYEE_ID)
    assert ticket["status"] == "Open"
    assert ticket["category"] == "Network"
    assert ticket["recommended_team"] == "Network Support"
    assert ticket["priority"] == "Medium"
    assert ticket["classification_source"] == "model"
    assert ticket["classification_confidence"] == 0.85
    assert ticket["classification_model_version"] == "v1"
    assert seen == [(f"{classifier.ML_URL}/predict", {
        "title": TICKET["title"].strip(), "description": TICKET["description"]
    }, classifier.ML_TIMEOUT)]
    assert client.get(f"/tickets/{ticket['id']}").json() == ticket
    assert client.get("/tickets", params={
        "category": "Network", "status": "Open", "priority": "Medium"
    }).json() == [ticket]
    assert client.get("/tickets", params={"status": "Resolved"}).json() == []


def test_ticket_updates_visible_to_employee(client, monkeypatch):
    mock_classifier(monkeypatch, VALID_PREDICTION)
    ticket = client.post("/tickets", json=TICKET).json()
    path = f"/tickets/{ticket['id']}"
    updated = client.patch(path, headers=TECH, json={"status": "In Progress"}).json()
    assert updated["classification_source"] == "model"
    assert updated["updated_at"] > ticket["updated_at"]
    response = client.patch(path, headers=TECH, json={
        "status": "Resolved", "category": "Account Access", "priority": "High"
    })
    assert response.status_code == 200
    updated = response.json()
    assert updated["recommended_team"] == "Identity & Access Support"
    assert updated["classification_source"] == "manual"
    assert updated["priority"] == "High"
    assert updated["classification_confidence"] is None
    employee_tickets = client.get("/tickets").json()
    assert employee_tickets[0]["status"] == "Resolved"


def test_employee_can_edit_active_ticket_and_technician_can_reopen_after_resolution(client, monkeypatch):
    seen = mock_classifier(monkeypatch, VALID_PREDICTION)
    ticket = client.post("/tickets", json=TICKET).raise_for_status().json()
    path = f"/tickets/{ticket['id']}"
    details = {"title": " VPN drops on calls ", "description": " The problem also affects video calls. "}
    client.patch(path, headers=TECH, json={
        "status": "In Progress", "category": "Hardware", "priority": "High",
    }).raise_for_status()
    assert client.post(f"{path}/reopen", headers=TECH).status_code == 409
    updated = client.put(f"{path}/details", json=details).raise_for_status().json()
    assert updated["title"] == "VPN drops on calls"
    assert updated["description"] == "The problem also affects video calls."
    assert updated["status"] == "In Progress"
    assert updated["category"] == "Hardware"
    assert updated["priority"] == "High"
    assert updated["recommended_team"] == "Hardware Support"
    assert updated["classification_source"] == "manual"
    assert updated["created_at"] == ticket["created_at"]
    assert updated["updated_at"] > ticket["updated_at"]
    assert len(seen) == 1

    client.patch(path, headers=TECH, json={"status": "Resolved"}).raise_for_status()
    assert client.put(f"{path}/details", json=TICKET).status_code == 409
    assert client.post(f"{path}/reopen").status_code == 403
    reopened = client.post(f"{path}/reopen", headers=TECH).raise_for_status().json()
    assert reopened["id"] == ticket["id"]
    assert reopened["status"] == "Open"
    assert reopened["description"] == updated["description"]
    assert reopened["needs_priority_review"] is True
    assert client.get("/tickets", headers=TECH, params={"status": "Open"}).json() == [reopened]
    assert client.post(f"{path}/reopen", headers=TECH).status_code == 409


def test_employee_ticket_changes_enforce_owner_and_editable_fields(client, monkeypatch):
    mock_classifier(monkeypatch, VALID_PREDICTION)
    ticket = client.post("/tickets", json=TICKET).raise_for_status().json()
    path = f"/tickets/{ticket['id']}"
    assert client.put(f"{path}/details", json={**TICKET, "priority": "Critical"}).status_code == 422
    assert client.put(f"{path}/details", json={**TICKET, "description": "   "}).status_code == 422
    client.patch(path, headers=TECH, json={"status": "Resolved"}).raise_for_status()
    for headers in (OTHER, TECH):
        assert client.put(f"{path}/details", headers=headers, json=TICKET).status_code == 403
    assert client.post(f"{path}/reopen", headers=OTHER).status_code == 403
    assert client.get(path).json()["status"] == "Resolved"


@pytest.mark.parametrize("original_prediction", [VALID_PREDICTION, {"classification_source": "fallback"}])
def test_employee_edit_refreshes_automatic_category_and_team(client, monkeypatch, original_prediction):
    mock_classifier(monkeypatch, original_prediction)
    ticket = client.post("/tickets", json=TICKET).raise_for_status().json()
    path = f"/tickets/{ticket['id']}"
    client.patch(path, headers=TECH, json={"status": "In Progress", "priority": "High"}).raise_for_status()
    details = {"title": "Printer jams", "description": "It stops on the second page."}
    new_prediction = {"category": "Hardware", "confidence": 0.91, "model_version": "v2"}
    seen = mock_classifier(monkeypatch, new_prediction)

    updated = client.put(f"{path}/details", json=details).raise_for_status().json()
    assert seen == [(f"{classifier.ML_URL}/predict", details, classifier.ML_TIMEOUT)]
    assert updated["id"] == ticket["id"]
    assert updated["category"] == "Hardware"
    assert updated["recommended_team"] == "Hardware Support"
    assert updated["classification_source"] == "model"
    assert updated["classification_confidence"] == 0.91
    assert updated["classification_model_version"] == "v2"
    assert updated["status"] == "In Progress"
    assert updated["priority"] == "High"
    assert client.get("/tickets", headers=TECH, params={"category": "Hardware"}).json() == [updated]


def test_employee_edit_survives_unavailable_classifier(client, monkeypatch):
    mock_classifier(monkeypatch, VALID_PREDICTION)
    ticket = client.post("/tickets", json=TICKET).raise_for_status().json()
    details = {"title": "Printer jams", "description": "It stops on the second page."}
    mock_classifier(monkeypatch, {"detail": "Classifier offline"}, status=503)

    updated = client.put(f"/tickets/{ticket['id']}/details", json=details).raise_for_status().json()
    assert updated["title"] == details["title"]
    assert updated["description"] == details["description"]
    assert updated["category"] == ticket["category"]
    assert updated["recommended_team"] == ticket["recommended_team"]


@pytest.mark.parametrize("payload", [
    {"title": "", "description": "A problem"},
    {"title": " ", "description": "A problem"},
    {"title": "hello"},
    {**TICKET, "title": "x" * 161},
    {**TICKET, "description": "x" * 5001},
    {**TICKET, "description": "contains\u0000null"},
    {**TICKET, "impact": "everywhere"},
    {**TICKET, "requester_id": "someone-else"},
])
def test_invalid_creation(client, payload):
    assert client.post("/tickets", json=payload).status_code == 422
    assert client.get("/tickets").json() == []


@pytest.mark.parametrize("payload", [
    {}, {"status": None}, {"status": "Closed"}, {"category": "Unknown"}, {"title": "Rewrite"}
])
def test_invalid_update(client, payload):
    assert client.patch("/tickets/1", headers=TECH, json=payload).status_code == 422


def test_missing_ticket(client):
    assert client.get("/tickets/1").status_code == 404
    assert client.patch("/tickets/1", headers=TECH, json={"status": "Resolved"}).status_code == 404


@pytest.mark.parametrize("impact,urgency,expected", [
    ("Individual", "Routine", "Low"),
    ("Team", "Routine", "Medium"),
    ("Team", "Blocked", "High"),
    ("Organization", None, "High"),
    ("Organization", "Blocked", "Critical"),
])
def test_priority_rules(client, monkeypatch, impact, urgency, expected):
    mock_classifier(monkeypatch, VALID_PREDICTION)
    result = client.post("/tickets", json={**TICKET, "impact": impact, "urgency": urgency}).json()
    assert result["priority"] == expected


@pytest.mark.parametrize("description,impact,urgency,expected", [
    ("Please install the PDF viewer whenever convenient.", None, None, "Low"),
    ("My VPN disconnects every few minutes.", None, None, "Medium"),
    ("We're unable to work while the invoicing app is unavailable.", "Team", "Routine", "High"),
    ("I can no longer log in to my account.", None, None, "High"),
    ("The invoice is due today and the export fails.", None, None, "High"),
    ("Multiple users are unable to access the shared drive.", None, None, "High"),
    ("The production system is down.", None, None, "High"),
    ("The checkout is down.", "Organization", None, "Critical"),
    ("VPN down for all employees.", None, None, "Critical"),
    ("The connection is intermittent across the company.", None, None, "High"),
    ("All employees need access to the new knowledge base.", None, None, "Medium"),
    ("Company-wide outage drill this Friday.", None, None, "Medium"),
    ("There is no company-wide outage.", None, None, "Medium"),
    ("Production service has been restored after the outage.", None, None, "Medium"),
    ("There is no company-wide outage, but I can’t work right now.", None, None, "High"),
    ("No rush on updating the docs. We cannot process payments.", None, None, "High"),
])
def test_priority_from_description(description, impact, urgency, expected):
    assert initial_priority(impact, urgency, description) == expected


def test_priority_review_flag_tracks_saved_priority_and_status(client, monkeypatch):
    mock_classifier(monkeypatch, {"detail": "Classifier offline"}, status=503)
    created = client.post("/tickets", json={**TICKET, "description": "Email is down for all employees."})
    assert created.status_code == 201
    ticket = created.json()
    assert ticket["priority"] == "Critical"
    assert ticket["needs_priority_review"] is True
    assert ticket["category"] == "Unclassified"
    assert client.get("/tickets", headers=TECH, params={"priority": "Critical"}).json() == [ticket]

    path = f"/tickets/{ticket['id']}"
    response = client.patch(path, headers=TECH, json={"priority": "Medium"})
    assert response.status_code == 200
    assert response.json()["needs_priority_review"] is False

    response = client.patch(path, headers=TECH, json={"priority": "High", "status": "In Progress"})
    assert response.status_code == 200
    assert response.json()["needs_priority_review"] is True

    response = client.patch(path, headers=TECH, json={"status": "Resolved"})
    assert response.status_code == 200
    assert response.json()["needs_priority_review"] is False
    assert client.get(path, headers=TECH).json()["priority"] == "High"


def test_ticket_title_supplies_priority_evidence(client, monkeypatch):
    mock_classifier(monkeypatch, VALID_PREDICTION)
    response = client.post("/tickets", json={"title": "Company-wide outage", "description": TICKET["description"]})
    assert response.status_code == 201
    assert response.json()["priority"] == "Critical"
    assert response.json()["needs_priority_review"] is True


def test_ml_timeout_keeps_persisted_ticket(client, monkeypatch):
    def timeout(*_args, **_kwargs):
        raise httpx.ReadTimeout("Classifier timed out")

    monkeypatch.setattr(classifier.httpx, "post", timeout)
    response = client.post("/tickets", json=TICKET)
    assert response.status_code == 201
    ticket = response.json()
    assert ticket["category"] == "Unclassified"
    assert ticket["classification_source"] == "fallback"
    assert ticket["recommended_team"] == "General Support"
    assert client.get(f"/tickets/{ticket['id']}").json() == ticket


@pytest.mark.parametrize("payload,status", [
    ({"classification_source": "fallback", "category": "Unclassified"}, 200),
    ({**VALID_PREDICTION, "category": "Unexpected"}, 200),
    ({**VALID_PREDICTION, "confidence": 1.8}, 200),
    ({**VALID_PREDICTION, "confidence": "0.8"}, 200),
    (["invalid"], 200),
    ({}, 503),
])
def test_invalid_or_fallback_predictions(client, monkeypatch, payload, status):
    mock_classifier(monkeypatch, payload, status)
    response = client.post("/tickets", json=TICKET)
    assert response.status_code == 201
    assert response.json()["classification_source"] == "fallback"


def test_persistence_across_fresh_api_lifespans(new_client, monkeypatch):
    mock_classifier(monkeypatch, VALID_PREDICTION)
    with new_client() as app:
        ticket = app.post("/tickets", json=TICKET).json()
        app.put(f"/tickets/{ticket['id']}/assignment", headers=TECH).raise_for_status()
        sent = app.post(f"/tickets/{ticket['id']}/messages", json={"message": "This still happens."}).raise_for_status().json()
        app.patch(f"/tickets/{ticket['id']}", headers=TECH, json={"status": "Resolved"}).raise_for_status()
    with new_client() as restarted_app:
        response = restarted_app.get(f"/tickets/{ticket['id']}")
        assert response.json()["status"] == "Resolved"
        assert restarted_app.get(f"/tickets/{ticket['id']}/messages").json() == {"messages": [sent], "has_more": False}


def test_model_does_not_replace_manual_classification(client, monkeypatch):
    def classify_after_manual_edit(url, **_kwargs):
        persisted = client.get("/tickets").json()
        assert len(persisted) == 1
        client.patch(f"/tickets/{persisted[0]['id']}", headers=TECH, json={"category": "Hardware"}).raise_for_status()
        return httpx.Response(200, request=httpx.Request("POST", url), json=VALID_PREDICTION)

    monkeypatch.setattr(classifier.httpx, "post", classify_after_manual_edit)
    ticket = client.post("/tickets", json=TICKET).json()
    assert ticket["category"] == "Hardware"
    assert ticket["recommended_team"] == "Hardware Support"
    assert ticket["classification_source"] == "manual"


def test_delayed_prediction_cannot_classify_ticket_after_employee_changes_text(client, monkeypatch):
    new_details = {"title": "Printer jams", "description": "It stops on the second page."}

    def classify_after_text_edit(url, *, json, timeout):
        if json == new_details:
            return httpx.Response(503, request=httpx.Request("POST", url))
        persisted = client.get("/tickets").raise_for_status().json()[0]
        client.put(f"/tickets/{persisted['id']}/details", json=new_details).raise_for_status()
        return httpx.Response(200, request=httpx.Request("POST", url), json=VALID_PREDICTION)

    monkeypatch.setattr(classifier.httpx, "post", classify_after_text_edit)
    ticket = client.post("/tickets", json=TICKET).raise_for_status().json()
    assert ticket["title"] == new_details["title"]
    assert ticket["category"] == "Unclassified"
    assert ticket["classification_source"] == "fallback"


@pytest.mark.parametrize("method", ["PATCH", "PUT"])
def test_cross_origin_ticket_update_preflight(client, method):
    path = "/tickets/1/details" if method == "PUT" else "/tickets/1"
    response = client.options(path, headers={
        "Origin": "http://localhost:5173",
        "Access-Control-Request-Method": method,
        "Access-Control-Request-Headers": "content-type,authorization",
    })
    assert response.status_code == 200
    assert method in response.headers["access-control-allow-methods"]


@pytest.mark.parametrize("origin", ["http://localhost:5173", "http://127.0.0.1:5173"])
def test_auth_preflight_allows_bearer_header(client, origin):
    response = client.options("/auth/me", headers={
        "Origin": origin,
        "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "authorization",
    })
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin
    assert "authorization" in response.headers["access-control-allow-headers"].lower()


def test_auth_preflight_rejects_unlisted_origin(client):
    response = client.options("/auth/me", headers={
        "Origin": "https://unlisted.example.test",
        "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "authorization",
    })
    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers


def test_unexpected_profile_error_preserves_cors_and_hides_details(monkeypatch):
    def unexpected():
        raise RuntimeError("private error details")

    monkeypatch.setitem(main.api.dependency_overrides, verified_user_id, unexpected)
    origin = "http://localhost:5173"
    with TestClient(main.app, raise_server_exceptions=False) as app:
        response = app.get("/auth/me", headers={"Origin": origin})
    assert response.status_code == 500
    assert response.headers["access-control-allow-origin"] == origin
    assert "private error details" not in response.text


@pytest.mark.parametrize("method,path", [
    ("GET", "/auth/me"), ("GET", "/tickets"), ("POST", "/tickets"),
    ("GET", "/tickets/1"), ("PATCH", "/tickets/1"),
    ("GET", "/tickets/1/messages"), ("POST", "/tickets/1/messages"),
    ("GET", "/tickets/1/conversation"), ("PUT", "/tickets/1/assignment"),
])
def test_missing_bearer_is_rejected(new_client, method, path):
    with new_client(token=None) as anonymous:
        response = anonymous.request(method, path, json=TICKET if method == "POST" else None)
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize("token", ["expired access token", "invalid JWT signature"])
def test_provider_rejects_invalid_tokens(new_client, token):
    with new_client(token=token) as connection:
        assert connection.get("/auth/me").status_code == 401


def test_auth_provider_outage_fails_closed(new_client):
    with new_client(token="offline") as connection:
        assert connection.get("/tickets").status_code == 503


def test_role_and_ownership_are_server_enforced(client, monkeypatch):
    mock_classifier(monkeypatch, VALID_PREDICTION)
    ticket = client.post("/tickets", json=TICKET).raise_for_status().json()
    other = client.post("/tickets", headers=OTHER, json=TICKET).raise_for_status().json()
    path = f"/tickets/{ticket['id']}"
    identity = client.get("/auth/me").json()
    assert identity["role"] == "employee"
    assert identity["id"] == str(EMPLOYEE_ID)
    assert client.patch("/auth/me", json={"role": "technician"}).status_code == 405
    assert client.get("/tickets", params={"requester_id": str(OTHER_ID)}).json() == [ticket]
    assert client.get("/tickets", headers=OTHER).json() == [other]
    assert client.get(path, headers=OTHER).status_code == 403
    assert client.patch(path, json={"status": "Resolved"}).status_code == 403
    assert client.get("/auth/me", headers=TECH).json()["role"] == "technician"
    assert client.get("/tickets", headers=TECH).json() == [other, ticket]
    assert client.get(path, headers=TECH).json() == ticket
    assert client.post("/tickets", headers=TECH, json=TICKET).status_code == 403


@pytest.mark.skipif(not os.getenv("TEST_ML_SERVICE_URL"), reason="Requires a trained local R service")
def test_live_classifier_with_authenticated_ticket(client, monkeypatch):
    monkeypatch.setattr(classifier, "ML_URL", os.environ["TEST_ML_SERVICE_URL"])
    ticket = client.post("/tickets", json={
        "title": "File Share Access", "description": "Please grant access to the shared folders."
    }).raise_for_status().json()
    assert ticket["requester_id"] == str(EMPLOYEE_ID)
    assert ticket["classification_source"] == "model"
    assert 0 <= ticket["classification_confidence"] <= 1
    assert ticket["recommended_team"]
    assert client.get(f"/tickets/{ticket['id']}").json() == ticket

def test_ticket_claim_and_conversation_keep_messages_between_participants(client, database, monkeypatch):
    mock_classifier(monkeypatch, VALID_PREDICTION)
    ticket = client.post("/tickets", json=TICKET).raise_for_status().json()
    path = f"/tickets/{ticket['id']}"
    employee_message = {"request_id": str(uuid4()), "message": " The VPN dropped during the handoff. "}
    technician_message = {"message": "Can you send the time it happened?"}

    waiting = client.get(f"{path}/conversation").raise_for_status().json()
    assert waiting == {
        "assigned_technician": None, "has_requester": True, "can_claim": False, "can_read": True,
        "can_send": False, "can_note": False, "read_only": False, "realtime_topic": None,
    }
    assert client.get(f"{path}/conversation", headers=OTHER).status_code == 403
    assert client.get(f"{path}/messages", headers=OTHER).status_code == 403
    assert client.post(f"{path}/messages", json=employee_message).status_code == 409
    assert client.put(f"{path}/assignment").status_code == 403
    assert client.get(f"{path}/conversation", headers=TECH).json()["can_claim"] is True
    claimed = client.put(f"{path}/assignment", headers=TECH).raise_for_status().json()
    assert claimed["assigned_technician"] == "Test technician"
    assert claimed["can_send"] is True
    assert claimed["realtime_topic"] == f"helpdesk:ticket:{ticket['id']}:{TECHNICIAN_ID}"
    assert client.put(f"{path}/assignment", headers=TECH).json() == claimed
    assert client.put(f"{path}/assignment", headers=SECOND_TECH).status_code == 409
    assert client.post(f"{path}/messages", headers=OTHER, json=employee_message).status_code == 403
    assert client.post(f"{path}/messages", headers=SECOND_TECH, json=technician_message).status_code == 403
    for invalid in ({"message": " "}, {"message": "a" * 5001}, {"message": "\0"},
                    {"message": "fake sender", "sender_id": str(TECHNICIAN_ID)}, {"message": "fake ID", "id": str(uuid4())}):
        assert client.post(f"{path}/messages", json=invalid).status_code == 422
    assert client.post(f"{path}/messages", json={"message": "Private", "is_internal": True}).status_code == 403

    sent = client.post(f"{path}/messages", json=employee_message).raise_for_status().json()
    assert sent["message"] == employee_message["message"].strip()
    assert sent["sent_by_you"] is True
    assert sent["id"] != employee_message["request_id"]
    assert client.post(f"{path}/messages", json=employee_message).json() == sent
    assert client.post(f"{path}/messages", json={**employee_message, "message": "Different message"}).status_code == 409
    internal = client.post(f"{path}/messages", headers=TECH, json={"message": "Check with IT.", "is_internal": True}).raise_for_status().json()
    reply = client.post(f"{path}/messages", headers=TECH, json=technician_message).raise_for_status().json()
    replies = client.get(f"{path}/messages", headers=TECH).raise_for_status().json()
    assert [message["sent_by_you"] for message in replies["messages"]] == [False, True, True]
    assert [message["is_internal"] for message in replies["messages"]] == [False, True, False]
    owner_view = client.get(f"{path}/messages").raise_for_status().json()
    assert [message["sent_by_you"] for message in owner_view["messages"]] == [True, False]
    assert owner_view["messages"][1]["message"] == technician_message["message"]
    assert client.get(f"{path}/messages", params={"before": internal["id"]}).status_code == 404
    assert client.get(f"{path}/messages", params={"after": internal["id"]}).status_code == 404
    other_tech_view = client.get(f"{path}/conversation", headers=SECOND_TECH).raise_for_status().json()
    assert other_tech_view["can_send"] is False
    assert other_tech_view["realtime_topic"] is None
    assert client.get(f"{path}/messages", headers=SECOND_TECH).status_code == 403
    with Session(database) as db:
        recipients = {str(row.message_id): row.recipient_id for row in db.scalars(select(TicketMessageEmail))}
    assert recipients == {sent["id"]: TECHNICIAN_ID, reply["id"]: EMPLOYEE_ID}

    client.patch(path, headers=TECH, json={"status": "Resolved"}).raise_for_status()
    assert client.get(f"{path}/conversation").json()["read_only"] is True
    assert client.get(f"{path}/messages").json() == owner_view
    assert client.post(f"{path}/messages", json={"message": "Will this send?"}).status_code == 409
    assert client.post(f"{path}/messages", headers=TECH, json={"message": "Closed note", "is_internal": True}).status_code == 409
    client.post(f"{path}/reopen", headers=TECH).raise_for_status()
    assert client.post(f"{path}/messages", json={"message": "It dropped again."}).status_code == 201


def test_message_cursor_pages_use_stable_timestamp_and_id_order(client, database, monkeypatch):
    mock_classifier(monkeypatch, VALID_PREDICTION)
    ticket = client.post("/tickets", json=TICKET).raise_for_status().json()
    path = f"/tickets/{ticket['id']}"
    client.put(f"{path}/assignment", headers=TECH).raise_for_status()
    ids = []
    for index in range(5):
        result = client.post(f"{path}/messages", json={"message": f"Message {index}"}).raise_for_status().json()
        ids.append(result["id"])
    timestamp = utc_now()
    with Session(database) as db, db.begin():
        for message in db.scalars(select(TicketMessage).where(TicketMessage.ticket_id == ticket["id"])):
            message.created_at = timestamp
    ids.sort()
    for query, expected, more in (
        ({"limit": 2}, ids[3:], True),
        ({"limit": 2, "before": ids[3]}, ids[1:3], True),
        ({"limit": 2, "before": ids[1]}, ids[:1], False),
        ({"limit": 2, "after": ids[0]}, ids[1:3], True),
        ({"limit": 2, "after": ids[3]}, ids[4:], False),
    ):
        page = client.get(f"{path}/messages", params=query).raise_for_status().json()
        assert [message["id"] for message in page["messages"]] == expected
        assert page["has_more"] is more


def test_message_email_retries_and_delivers_ticket_and_message_to_other_account(client, database, monkeypatch):
    mock_classifier(monkeypatch, VALID_PREDICTION)
    ticket = client.post("/tickets", json=TICKET).raise_for_status().json()
    path = f"/tickets/{ticket['id']}"
    client.put(f"{path}/assignment", headers=TECH).raise_for_status()
    body = "The connection dropped at noon.\nIt is still intermittent."
    sent_message = client.post(f"{path}/messages", json={"message": body}).raise_for_status().json()
    message_id = UUID(sent_message["id"])
    monkeypatch.setattr(message_email, "confirmed_email", lambda db, user_id: {
        TECHNICIAN_ID: "technician@example.test", EMPLOYEE_ID: "employee@example.test",
    }[user_id])
    sent = []

    class SmtpRelay:
        def __init__(self, host, port, *, timeout):
            assert (host, port, timeout) == ("localhost", 1025, 10)

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def send_message(self, email):
            sent.append(email)
            if len(sent) == 1:
                raise smtplib.SMTPServerDisconnected("Simulated relay outage")

    monkeypatch.setattr(message_email.smtplib, "SMTP", SmtpRelay)
    settings = message_email.SmtpSettings("localhost", 1025, "helpdesk@example.test", "none")
    assert message_email.deliver_one_email(database, settings) is True
    assert message_email.deliver_one_email(database, settings) is False
    with Session(database) as db, db.begin():
        queued = db.get(TicketMessageEmail, message_id)
        assert queued.sent_at is None
        assert queued.attempts == 1
        queued.next_attempt_at = utc_now()

    assert message_email.deliver_one_email(database, settings) is True
    assert message_email.deliver_one_email(database, settings) is False
    assert sent[0]["Message-ID"] == sent[1]["Message-ID"]
    assert sent[1]["To"] == "technician@example.test"
    assert str(ticket["id"]) in sent[1]["Subject"]
    for expected in (
        ticket["title"],
        "Status: Open",
        "Sender: Test employee",
        "Sender role: Employee",
    ):
        assert expected in sent[1].get_content()

    assert body not in sent[1].get_content()
    with Session(database) as db:
        assert db.get(TicketMessageEmail, message_id).sent_at is not None


def test_only_technicians_can_delete_tickets(client, monkeypatch):
    mock_classifier(monkeypatch, VALID_PREDICTION)
    ticket = client.post("/tickets", json=TICKET).raise_for_status().json()
    other = client.post(
        "/tickets", headers=OTHER, json=TICKET
    ).raise_for_status().json()
    path = f"/tickets/{ticket['id']}"

    assert client.delete(path).status_code == 403
    assert client.get(path).json() == ticket
    assert client.delete("/tickets/0", headers=TECH).status_code == 422

    response = client.delete(path, headers=TECH)
    assert response.status_code == 204
    assert response.content == b""
    assert client.get(path).status_code == 404
    assert client.get("/tickets", headers=TECH).json() == [other]
    assert client.delete(path, headers=TECH).status_code == 404

def test_technician_category_correction_records_feedback(
    client,
    database,
    monkeypatch,
):
    mock_classifier(
        monkeypatch,
        {
            "category": "Other",
            "confidence": 0.72,
            "model_version": "tfidf-nb-v1",
        },
    )

    ticket = client.post(
        "/tickets",
        json={
            "title": "VPN connection issue",
            "description": "The VPN disconnects frequently.",
        },
    ).raise_for_status().json()

    response = client.patch(
        f"/tickets/{ticket['id']}",
        headers=TECH,
        json={"category": "Network"},
    )

    assert response.status_code == 200
    assert response.json()["category"] == "Network"

    with Session(database) as db:
        feedback = db.scalar(
            select(ClassificationFeedback).where(
                ClassificationFeedback.ticket_id == ticket["id"]
            )
        )

    assert feedback is not None
    assert feedback.original_category == "Other"
    assert feedback.corrected_category == "Network"
    assert feedback.original_model_version == "tfidf-nb-v1"
    assert feedback.reviewer_id == TECHNICIAN_ID
    assert feedback.approved is False


def test_feedback_api_approves_and_exports_corrections(client, database, monkeypatch):
    assert client.get("/feedback/summary").status_code == 403

    mock_classifier(
        monkeypatch,
        {
            "category": "Other",
            "confidence": 0.72,
            "model_version": "tfidf-nb-v1",
        },
    )
    ticket = client.post("/tickets", json=TICKET).raise_for_status().json()
    client.patch(
        f"/tickets/{ticket['id']}",
        headers=TECH,
        json={"category": "Network"},
    ).raise_for_status()

    pending_export = client.get("/feedback/export", headers=TECH)
    assert pending_export.status_code == 200
    assert pending_export.text.count("\n") == 1

    feedback = client.get("/feedback", headers=TECH).raise_for_status().json()[0]
    approved = client.patch(
        f"/feedback/{feedback['id']}/approve",
        headers=TECH,
    ).raise_for_status().json()
    assert approved == {"id": feedback["id"], "approved": True}

    exported = client.get("/feedback/export", headers=TECH)
    assert exported.status_code == 200
    assert "Other" in exported.text
    assert "Network" in exported.text

    with Session(database) as db:
        saved = db.get(ClassificationFeedback, UUID(feedback["id"]))
        assert saved.exported_at is not None


def test_feedback_summary_tracks_correct_model_reviews(client, monkeypatch):
    mock_classifier(monkeypatch, VALID_PREDICTION)
    ticket = client.post("/tickets", json=TICKET).raise_for_status().json()

    response = client.post(
        f"/feedback/tickets/{ticket['id']}/review",
        headers=TECH,
        json={"correct": True},
    )

    assert response.status_code == 200
    summary = client.get("/feedback/summary", headers=TECH).raise_for_status().json()
    assert summary["reviewed_count"] == 1
    assert summary["correct_predictions"] == 1
    assert summary["accuracy"] == 1.0


def test_troubleshooting_article_is_technician_only(client, monkeypatch):
    mock_classifier(monkeypatch, VALID_PREDICTION)
    created = client.post("/tickets", json=TICKET)
    assert created.status_code == 201
    path = f"/tickets/{created.json()['id']}/troubleshooting"

    assert client.get(path).status_code == 403

    result = client.get(path, headers=TECH)
    assert result.status_code == 200
    article = result.json()["article"]
    assert article["source_id"] == "vpn-connection"
    assert article["source_title"] == "VPN connection troubleshooting"
    assert article["guidance"].strip()


def test_technician_can_save_and_change_troubleshooting_decision(client, monkeypatch):
    mock_classifier(monkeypatch, VALID_PREDICTION)

    def rank_first_step(title, description, guidance):
        return [next(line[3:] for line in guidance.splitlines() if line.startswith("1. "))]

    monkeypatch.setattr("app.api.tickets.recommend_steps", rank_first_step)

    created = client.post("/tickets", json=TICKET)
    assert created.status_code == 201
    path = f"/tickets/{created.json()['id']}/troubleshooting"

    initial = client.get(path, headers=TECH).json()
    step = initial["suggestions"][0]
    review = initial["reviews"][step]
    assert review["accepted"] is None
    decision_path = f"{path}/{review['id']}"

    assert client.put(decision_path, json={"accepted": True}).status_code == 403

    for accepted in (True, False):
        saved = client.put(decision_path, headers=TECH, json={"accepted": accepted})
        assert saved.status_code == 200
        reopened = client.get(path, headers=TECH).json()
        assert reopened["reviews"][step] == {"id": review["id"], "accepted": accepted}
