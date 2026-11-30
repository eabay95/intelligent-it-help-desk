import os
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

import app.database
import main
from app.services import classifier, message_email

ADMIN_URL = os.getenv("TEST_MIGRATION_DATABASE_URL")
pytestmark = pytest.mark.skipif(not ADMIN_URL, reason="Requires disposable PostgreSQL with CREATEDB")


@pytest.fixture
def migration_database(monkeypatch):
    url = make_url(ADMIN_URL)
    assert url.host in {"127.0.0.1", "localhost", "::1"}, "Migration tests require a local PostgreSQL instance."
    admin = create_engine(url, isolation_level="AUTOCOMMIT")
    name = f"helpdesk_migration_{uuid4().hex}"
    with admin.connect() as db:
        db.exec_driver_sql(f'CREATE DATABASE "{name}"')
    engine = create_engine(url.set(database=name))
    try:
        with engine.begin() as db:
            db.exec_driver_sql("CREATE SCHEMA auth")
            db.exec_driver_sql("""
                CREATE TABLE auth.users (
                    id uuid PRIMARY KEY, raw_user_meta_data jsonb, email text, email_confirmed_at timestamptz
                )
            """)
            db.exec_driver_sql("""
                CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql STABLE AS
                $$ SELECT NULLIF(current_setting('request.jwt.claim.sub', true), '')::uuid $$
            """)
            db.exec_driver_sql("GRANT USAGE ON SCHEMA auth TO authenticated")
            db.exec_driver_sql("GRANT USAGE ON SCHEMA public TO authenticated, anon")
        monkeypatch.setattr(app.database, "engine", engine)
        monkeypatch.setenv("DATABASE_URL", "postgresql://127.0.0.1/test")
        yield engine
    finally:
        engine.dispose()
        with admin.connect() as db:
            db.exec_driver_sql(f'DROP DATABASE "{name}"')
        admin.dispose()


def apply_migration(revision="head"):
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    command.upgrade(config, revision)
    command.upgrade(config, revision)


def seed_user(db, user_id):
    db.execute(text("""
        INSERT INTO auth.users (id, raw_user_meta_data, email, email_confirmed_at)
        VALUES (:id, '{"full_name": "Test User", "role": "technician"}'::jsonb, :email, now())
    """), {"id": user_id, "email": f"{user_id}@example.test"})


def seed_ticket(db, owner):
    return db.execute(text("""
        INSERT INTO tickets (
            title, description, requester_id, category, priority, recommended_team,
            status, classification_source, created_at, updated_at
        )
        VALUES ('Existing ticket', 'Problem', :owner, 'Other', 'Medium', 'General Support',
                'Open', 'fallback', now(), now())
        RETURNING id
    """), {"owner": owner}).scalar_one()


def authenticate(db, user_id):
    db.exec_driver_sql("SET LOCAL ROLE authenticated")
    db.execute(text("SELECT set_config('request.jwt.claim.sub', :id, true)"), {"id": str(user_id)})


def test_fresh_migration_enforces_rls_and_safe_role_provisioning(migration_database):
    apply_migration()
    employee, other, tech = uuid4(), uuid4(), uuid4()
    with migration_database.begin() as db:
        for user_id in (employee, other, tech):
            seed_user(db, user_id)
        assert db.execute(text("SELECT DISTINCT role FROM profiles")).scalars().all() == ["employee"]
        db.execute(text("UPDATE profiles SET role = 'technician' WHERE id = :id"), {"id": tech})
        own_ticket = seed_ticket(db, employee)
        other_ticket = seed_ticket(db, other)
    with migration_database.begin() as db:
        authenticate(db, employee)
        assert db.execute(text("SELECT id FROM profiles")).scalars().all() == [employee]
        assert db.execute(text("SELECT id FROM tickets")).scalars().all() == [own_ticket]
    with pytest.raises(DBAPIError, match="permission denied"), migration_database.begin() as db:
        authenticate(db, employee)
        db.execute(text("UPDATE profiles SET role = 'technician'"))
    with pytest.raises(DBAPIError, match="permission denied"), migration_database.begin() as db:
        authenticate(db, employee)
        db.execute(text("UPDATE tickets SET status = 'Resolved'"))
    with migration_database.begin() as db:
        authenticate(db, tech)
        assert set(db.execute(text("SELECT id FROM tickets")).scalars()) == {own_ticket, other_ticket}
    with pytest.raises(DBAPIError, match="permission denied"), migration_database.begin() as db:
        db.exec_driver_sql("SET LOCAL ROLE anon")
        db.execute(text("SELECT id FROM tickets"))
    with pytest.raises(DBAPIError, match="permission denied"), migration_database.begin() as db:
        authenticate(db, tech)
        db.execute(text("SELECT version_num FROM helpdesk_alembic_version"))
    for table in ("ticket_assignments", "ticket_messages", "ticket_message_emails"):
        with pytest.raises(DBAPIError, match="permission denied"), migration_database.begin() as db:
            authenticate(db, tech)
            db.execute(text(f"SELECT * FROM {table}"))
    with pytest.raises(DBAPIError, match="fk_tickets_requester"), migration_database.begin() as db:
        seed_ticket(db, uuid4())


def test_migration_preserves_existing_tickets_and_requires_reviewed_owner_mapping(migration_database):
    employee = uuid4()
    with migration_database.begin() as db:
        seed_user(db, employee)
        db.exec_driver_sql("""
            CREATE TABLE tickets (
                id SERIAL PRIMARY KEY, title VARCHAR(160) NOT NULL, description TEXT NOT NULL,
                requester_id VARCHAR(64) NOT NULL, category VARCHAR(40) NOT NULL,
                priority VARCHAR(12) NOT NULL, recommended_team VARCHAR(120) NOT NULL,
                status VARCHAR(20) NOT NULL, classification_source VARCHAR(12) NOT NULL,
                created_at TIMESTAMPTZ NOT NULL, updated_at TIMESTAMPTZ NOT NULL
            )
        """)
        db.exec_driver_sql("CREATE INDEX ix_tickets_requester_id ON tickets (requester_id)")
        legacy_ticket = seed_ticket(db, "demo-employee")
        uuid_ticket = seed_ticket(db, str(employee))
    apply_migration()
    with migration_database.begin() as db:
        rows = db.execute(text(
            "SELECT id, requester_id, legacy_requester_id, title FROM tickets ORDER BY id"
        )).all()
        assert rows == [
            (legacy_ticket, None, "demo-employee", "Existing ticket"),
            (uuid_ticket, None, str(employee), "Existing ticket"),
        ]
        assert db.execute(text("SELECT role FROM profiles")).scalar_one() == "employee"
    with migration_database.begin() as db:
        authenticate(db, employee)
        assert db.execute(text("SELECT id FROM tickets")).all() == []
    with migration_database.begin() as db:
        db.execute(text("UPDATE tickets SET requester_id = :owner WHERE id = :id"),
                   {"owner": employee, "id": legacy_ticket})
    with migration_database.begin() as db:
        authenticate(db, employee)
        assert db.execute(text("SELECT id FROM tickets")).scalars().all() == [legacy_ticket]


def test_authenticated_ticket_api_on_migrated_database(migration_database, monkeypatch):
    apply_migration()
    employee, technician = uuid4(), uuid4()
    with migration_database.begin() as db:
        seed_user(db, employee)
        seed_user(db, technician)
        db.execute(text("UPDATE profiles SET role = 'technician' WHERE id = :id"), {"id": technician})

    monkeypatch.setenv("SUPABASE_URL", "https://auth.example.test")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "test-publishable")
    if os.getenv("TEST_ML_SERVICE_URL"):
        monkeypatch.setattr(classifier, "ML_URL", os.environ["TEST_ML_SERVICE_URL"])
    else:
        monkeypatch.setattr(classifier.httpx, "post", lambda url, **kwargs: httpx.Response(
            200, request=httpx.Request("POST", url),
            json={"category": "Network", "confidence": 0.8, "model_version": "test-model"},
        ))

    def auth_provider(request):
        accounts = {"Bearer employee": employee, "Bearer technician": technician}
        user_id = accounts.get(request.headers.get("Authorization"))
        return httpx.Response(200, json={"id": str(user_id)}) if user_id else httpx.Response(401)

    employee_headers = {"Authorization": "Bearer employee"}
    technician_headers = {"Authorization": "Bearer technician"}
    with TestClient(main.app) as client, httpx.Client(transport=httpx.MockTransport(auth_provider)) as auth:
        main.api.state.auth_http = auth
        created = client.post("/tickets", headers=employee_headers, json={
            "title": "File Share Access", "description": "Please grant access to the shared folders."
        }).raise_for_status().json()
        assert created["requester_id"] == str(employee)
        assert created["classification_source"] == "model"
        assert created["classification_confidence"] is not None
        response = client.patch(
            f"/tickets/{created['id']}", headers=technician_headers, json={"status": "Resolved"},
        ).raise_for_status()
        assert response.json()["status"] == "Resolved"
        assert client.get("/tickets", headers=employee_headers).json()[0]["status"] == "Resolved"
        path = f"/tickets/{created['id']}"
        client.put(f"{path}/assignment", headers=technician_headers).raise_for_status()
        client.post(f"{path}/reopen", headers=technician_headers).raise_for_status()
        for headers, body in ((employee_headers, "Does this include the payroll folder?"),
                              (technician_headers, "Yes, I will check the folder permissions.")):
            client.post(f"{path}/messages", headers=headers, json={"message": body}).raise_for_status()
        conversation = client.get(f"{path}/messages", headers=employee_headers).raise_for_status().json()
        assert [message["sent_by_you"] for message in conversation["messages"]] == [True, False]

    delivered = []

    def capture_email(settings, to, ticket, message, sender):
        delivered.append((to, message.body))

    monkeypatch.setattr(message_email, "send_email", capture_email)
    settings = message_email.SmtpSettings("localhost", 1025, "helpdesk@example.test", "none")
    assert message_email.deliver_one_email(migration_database, settings) is True
    assert message_email.deliver_one_email(migration_database, settings) is True
    assert message_email.deliver_one_email(migration_database, settings) is False
    assert set(delivered) == {
        (f"{technician}@example.test", "Does this include the payroll folder?"),
        (f"{employee}@example.test", "Yes, I will check the folder permissions."),
    }


def test_realtime_broadcast_rls_and_internal_note_isolation(migration_database):
    apply_migration("0002_ticket_conversations")
    employee, other, tech, former = (uuid4() for _ in range(4))
    old_message = uuid4()
    with migration_database.begin() as db:
        for user in (employee, other, tech, former):
            seed_user(db, user)
        db.execute(text("UPDATE profiles SET role = 'technician' WHERE id IN (:tech, :former)"), {"tech": tech, "former": former})
        ticket_id = seed_ticket(db, employee)
        db.execute(text("INSERT INTO ticket_assignments VALUES (:ticket, :tech)"), {"ticket": ticket_id, "tech": tech})
        db.execute(text("INSERT INTO ticket_messages (id, ticket_id, sender_id, body, created_at) VALUES (:id, :ticket, :sender, 'Existing message', now())"),
                   {"id": old_message, "ticket": ticket_id, "sender": employee})
        db.exec_driver_sql("CREATE SCHEMA realtime")
        db.exec_driver_sql("""
            CREATE TABLE realtime.messages (topic text, extension text, event text, payload jsonb, private boolean)
        """)
        db.exec_driver_sql("ALTER TABLE realtime.messages ENABLE ROW LEVEL SECURITY")
        db.exec_driver_sql("GRANT USAGE ON SCHEMA realtime TO authenticated, anon")
        db.exec_driver_sql("GRANT SELECT, INSERT ON realtime.messages TO authenticated, anon")
        db.exec_driver_sql("CREATE POLICY existing_read ON realtime.messages FOR SELECT USING (true)")
        db.exec_driver_sql("CREATE POLICY existing_write ON realtime.messages FOR INSERT WITH CHECK (true)")
        db.exec_driver_sql("""
            CREATE FUNCTION realtime.topic() RETURNS text LANGUAGE sql STABLE
            AS $$ SELECT current_setting('realtime.topic', true) $$
        """)
        db.exec_driver_sql("""
            CREATE FUNCTION realtime.send(jsonb, text, text, boolean) RETURNS void LANGUAGE sql
            AS $$ INSERT INTO realtime.messages VALUES ($3, 'broadcast', $2, $1, $4) $$
        """)
    apply_migration()
    employee_topic = f"helpdesk:ticket:{ticket_id}:{employee}"
    tech_topic = f"helpdesk:ticket:{ticket_id}:{tech}"
    other_topic = f"helpdesk:ticket:{ticket_id}:{other}"
    formerly_assigned_topic = f"helpdesk:ticket:{ticket_id}:{former}"
    with migration_database.begin() as db:
        historical = db.execute(text("SELECT body, is_internal FROM ticket_messages WHERE id = :id"), {"id": old_message}).one()
        assert historical == ("Existing message", False)
        for internal in (False, True):
            db.execute(text("""
                INSERT INTO ticket_messages (id, ticket_id, sender_id, body, is_internal, created_at)
                VALUES (:id, :ticket, :sender, 'Message contents', :internal, now())
            """), {"id": uuid4(), "ticket": ticket_id, "sender": tech, "internal": internal})
        messages = db.execute(text("SELECT topic, event, payload, private FROM realtime.messages ORDER BY topic")).all()
        assert [row.topic for row in messages].count(employee_topic) == 1
        assert [row.topic for row in messages].count(tech_topic) == 2
        assert all(row.event == "conversation_changed" and row.payload == {} and row.private for row in messages)
        for topic in (other_topic, formerly_assigned_topic, "unrelated:topic"):
            db.execute(text("INSERT INTO realtime.messages VALUES (:topic, 'broadcast', 'probe', '{}', true)"), {"topic": topic})

    for viewer, topic, expected in ((employee, employee_topic, 1), (tech, tech_topic, 2),
                                    (employee, tech_topic, 0), (other, employee_topic, 0),
                                    (other, other_topic, 0), (former, formerly_assigned_topic, 0),
                                    (employee, "unrelated:topic", 1)):
        with migration_database.begin() as db:
            authenticate(db, viewer)
            db.execute(text("SELECT set_config('realtime.topic', :topic, true)"), {"topic": topic})
            assert db.execute(text("SELECT count(*) FROM realtime.messages WHERE topic = :topic"), {"topic": topic}).scalar_one() == expected
    with migration_database.begin() as db:
        db.exec_driver_sql("SET LOCAL ROLE anon")
        db.execute(text("SELECT set_config('realtime.topic', :topic, true)"), {"topic": employee_topic})
        assert db.execute(text("SELECT count(*) FROM realtime.messages")).scalar_one() == 0
    with pytest.raises(DBAPIError, match="row-level security"), migration_database.begin() as db:
        authenticate(db, employee)
        db.execute(text("SELECT set_config('realtime.topic', :topic, true)"), {"topic": employee_topic})
        db.execute(text("INSERT INTO realtime.messages VALUES (:topic, 'broadcast', 'forged', '{}', true)"), {"topic": employee_topic})
