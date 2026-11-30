# Ticket conversation architecture

```mermaid
flowchart LR
    Browser[Employee or technician] -->|Supabase access token| API[FastAPI message endpoints]
    API -->|Verified identity and ticket permission| Store[PostgreSQL ticket messages]
    Store -->|Private invalidation| Realtime[Supabase Broadcast]
    Realtime -->|Empty event| Browser
    API -->|Public replies| Queue[Email outbox]
    Queue --> SMTP[SMTP worker]
```

FastAPI checks the current profile and assignment on every history and message request. The requester can read public messages. The assigned technician can read both public messages and notes. The same scope applies to pagination cursor lookup. New rows receive a server UUID and an application-generated UTC timestamp. The `(ticket_id, created_at, id)` index supports cursor pagination. A ticket row lock serializes claims and message writes with resolution. The retry key avoids duplicate messages and emails when a client repeats a request.

The application uses a privileged database connection and enforces access in FastAPI. RLS and revoked client grants keep `ticket_assignments`, `ticket_messages`, and the email outbox accessible through the application API. The frontend renders message bodies as plain text. Ticket conversations are for troubleshooting details. Passwords and access tokens belong in an approved credential-sharing channel.

## Realtime authorization

Each channel is private and scoped to both ticket ID and viewer UUID. The `realtime.messages` policy matches the signed-in UUID to the topic and looks up the current requester or assigned technician in PostgreSQL. Restrictive policies protect the help desk topic namespace when a project already has permissive policies. The topic helper uses a fixed search path and returns a boolean about the current authenticated account. The browser uses its Supabase Auth session and the publishable key. [Supabase Realtime authorization](https://supabase.com/docs/guides/realtime/authorization)

The trigger resolves recipients from the current assignment and sends an empty invalidation to the appropriate topic. Public replies emit events for both participants. Internal notes emit an event only for the assigned technician, even if the requester is connected. Assignment and status changes also invalidate the authorized views. The browser fetches messages and permissions from FastAPI after each event. This protects message contents and handles Realtime's cached authorizations when an assignment or role changes. [Supabase database Broadcast](https://supabase.com/docs/guides/realtime/broadcast)

The browser reconciles after a subscription joins or rejoins, pages forward from the last confirmed message, and merges by server ID. It removes its channel on ticket change or sign-out. Foreground polling is a fallback for missing or disconnected Realtime. A less frequent API check reconciles dropped events during a live connection. Email delivery runs independently for public replies.

## Verification and limitations

Disposable PostgreSQL tests exercise the actual project migrations, restrictive SQL policies, and recipient-specific triggers against a test Realtime schema. Frontend tests use mocked subscription events to check private-channel configuration, reconnect catch-up, deduplication, and cleanup. A hosted Supabase WebSocket smoke test requires a separate development project with the policies installed and two test accounts. Unread counters and email-to-ticket replies are future enhancements. [Setup and manual walkthrough](../backend/README.md#private-realtime)
