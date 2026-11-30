"""Install private ticket invalidations when Supabase Realtime is available."""

import sqlalchemy as sa
from alembic import op

revision = "0004_ticket_realtime"
down_revision = "0003_message_threads"
branch_labels = None
depends_on = None


def has_realtime_table():
    return op.get_bind().scalar(sa.text("SELECT to_regclass('realtime.messages') IS NOT NULL"))


def upgrade():
    if not has_realtime_table():
        return
    if not op.get_bind().scalar(sa.text("""
        SELECT relrowsecurity
               AND to_regprocedure('realtime.topic()') IS NOT NULL
               AND to_regprocedure('realtime.send(jsonb,text,text,boolean)') IS NOT NULL
        FROM pg_class WHERE oid = 'realtime.messages'::regclass
    """)):
        return

    op.execute("""
        CREATE FUNCTION public.helpdesk_can_receive_ticket_broadcast(channel_topic text) RETURNS boolean
        LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = '' AS $$
        DECLARE viewer uuid := auth.uid();
        BEGIN
            IF viewer IS NULL OR channel_topic IS NULL
               OR channel_topic !~ '^helpdesk:ticket:[1-9][0-9]{0,9}:[0-9a-f-]{36}$'
               OR split_part(channel_topic, ':', 4) <> viewer::text THEN
                RETURN false;
            END IF;
            RETURN EXISTS (
                SELECT 1 FROM public.tickets AS ticket
                JOIN public.ticket_assignments AS assignment ON assignment.ticket_id = ticket.id
                JOIN public.profiles AS technician ON technician.id = assignment.technician_id
                WHERE ticket.id = split_part(channel_topic, ':', 3)::bigint
                  AND technician.role = 'technician'
                  AND viewer IN (ticket.requester_id, technician.id)
            );
        END;
        $$
    """)
    op.execute("REVOKE ALL ON FUNCTION public.helpdesk_can_receive_ticket_broadcast(text) FROM PUBLIC, anon, authenticated")
    op.execute("GRANT EXECUTE ON FUNCTION public.helpdesk_can_receive_ticket_broadcast(text) TO authenticated")

    # Restrictive policies also protect these topics in projects with broader existing policies.
    read_allowed = """
        extension = 'broadcast' AND topic = (SELECT realtime.topic())
        AND (SELECT public.helpdesk_can_receive_ticket_broadcast(realtime.topic()))
    """
    unrelated_topic = """
        coalesce(topic, '') NOT LIKE 'helpdesk:ticket:%'
        AND coalesce((SELECT realtime.topic()), '') NOT LIKE 'helpdesk:ticket:%'
    """
    op.execute(f"""
        CREATE POLICY helpdesk_ticket_receive ON realtime.messages
        FOR SELECT TO authenticated USING ({read_allowed})
    """)
    op.execute(f"""
        CREATE POLICY helpdesk_ticket_receive_guard ON realtime.messages AS RESTRICTIVE
        FOR SELECT TO authenticated USING (({unrelated_topic}) OR ({read_allowed}))
    """)
    op.execute(f"""
        CREATE POLICY helpdesk_ticket_anon_guard ON realtime.messages AS RESTRICTIVE
        FOR SELECT TO anon USING ({unrelated_topic})
    """)
    op.execute(f"""
        CREATE POLICY helpdesk_ticket_publish_guard ON realtime.messages AS RESTRICTIVE
        FOR INSERT TO authenticated, anon WITH CHECK ({unrelated_topic})
    """)

    op.execute("""
        CREATE FUNCTION public.helpdesk_broadcast_ticket_change() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE
            changed_ticket integer;
            internal_note boolean := false;
            requester uuid;
            assigned uuid;
        BEGIN
            IF TG_TABLE_NAME = 'tickets' THEN
                changed_ticket := NEW.id;
            ELSE
                changed_ticket := NEW.ticket_id;
            END IF;
            IF TG_TABLE_NAME = 'ticket_messages' THEN
                internal_note := NEW.is_internal;
            END IF;

            SELECT ticket.requester_id, technician.id INTO requester, assigned
            FROM public.tickets AS ticket
            JOIN public.ticket_assignments AS assignment ON assignment.ticket_id = ticket.id
            JOIN public.profiles AS technician ON technician.id = assignment.technician_id
            WHERE ticket.id = changed_ticket AND technician.role = 'technician';
            IF assigned IS NOT NULL THEN
                PERFORM realtime.send('{}'::jsonb, 'conversation_changed',
                    format('helpdesk:ticket:%s:%s', changed_ticket, assigned), true);
                IF NOT internal_note AND requester IS NOT NULL THEN
                    PERFORM realtime.send('{}'::jsonb, 'conversation_changed',
                        format('helpdesk:ticket:%s:%s', changed_ticket, requester), true);
                END IF;
            END IF;
            RETURN NULL;
        EXCEPTION WHEN OTHERS THEN
            RAISE WARNING 'Help desk Realtime invalidation failed [%]', SQLSTATE;
            RETURN NULL;
        END;
        $$
    """)
    op.execute("REVOKE ALL ON FUNCTION public.helpdesk_broadcast_ticket_change() FROM PUBLIC, anon, authenticated")
    op.execute("""
        CREATE TRIGGER helpdesk_broadcast_message AFTER INSERT ON public.ticket_messages
        FOR EACH ROW EXECUTE FUNCTION public.helpdesk_broadcast_ticket_change()
    """)
    op.execute("""
        CREATE TRIGGER helpdesk_broadcast_assignment AFTER INSERT OR UPDATE OF technician_id ON public.ticket_assignments
        FOR EACH ROW EXECUTE FUNCTION public.helpdesk_broadcast_ticket_change()
    """)
    op.execute("""
        CREATE TRIGGER helpdesk_broadcast_ticket_status AFTER UPDATE OF status ON public.tickets
        FOR EACH ROW WHEN (OLD.status IS DISTINCT FROM NEW.status)
        EXECUTE FUNCTION public.helpdesk_broadcast_ticket_change()
    """)


def downgrade():
    for trigger, table in (
        ("helpdesk_broadcast_message", "ticket_messages"),
        ("helpdesk_broadcast_assignment", "ticket_assignments"),
        ("helpdesk_broadcast_ticket_status", "tickets"),
    ):
        op.execute(f"DROP TRIGGER IF EXISTS {trigger} ON public.{table}")
    if has_realtime_table():
        for policy in ("helpdesk_ticket_receive", "helpdesk_ticket_receive_guard",
                       "helpdesk_ticket_anon_guard", "helpdesk_ticket_publish_guard"):
            op.execute(f"DROP POLICY IF EXISTS {policy} ON realtime.messages")
    op.execute("DROP FUNCTION IF EXISTS public.helpdesk_broadcast_ticket_change()")
    op.execute("DROP FUNCTION IF EXISTS public.helpdesk_can_receive_ticket_broadcast(text)")
