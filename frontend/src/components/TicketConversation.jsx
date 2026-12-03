import { useEffect, useId, useRef, useState } from "react";
import { apiRequest } from "../services/api";
import { useTicketConversation } from "./useTicketConversation";

const messageLimit = 5000;
const sendingMessage = "Sending message…";

export default function TicketConversation({ ticketId, ticketStatus }) {
  const headingId = useId();
  const messageList = useRef(null);
  const draft = useRef(null);
  const lastTicketStatus = useRef(ticketStatus);
  const { conversation, messages, loadError, hasOlder, loadOlder, refresh, addMessages, catchingUp, live } = useTicketConversation(ticketId);
  const [actionError, setActionError] = useState("");
  const [pending, setPending] = useState("");
  const sending = pending === sendingMessage;
  const [attachments, setAttachments] = useState([]);
  const ticketPath = `/tickets/${ticketId}`;
  const latestMessage = messages.at(-1)?.id;

  useEffect(() => {
    apiRequest(`${ticketPath}/attachments`)
      .then(setAttachments)
      .catch(() => setAttachments([]));
  }, [ticketPath]);

  useEffect(() => {
    if (messageList.current) messageList.current.scrollTop = messageList.current.scrollHeight;
  }, [latestMessage]);

  useEffect(() => {
    if (lastTicketStatus.current !== ticketStatus) {
      lastTicketStatus.current = ticketStatus;
      refresh();
    }
  }, [refresh, ticketStatus]);

  async function perform(action, pendingMessage) {
    setPending(pendingMessage);
    setActionError("");
    try {
      await action();
      return true;
    } catch (error) {
      setActionError(error.message);
      return false;
    } finally {
      setPending("");
    }
  }

  async function uploadAttachment(event) {
    const file = event.target.files?.[0];
    if (!file) return;

    const form = new FormData();
    form.append("file", file);

    await perform(async () => {
      const saved = await apiRequest(`${ticketPath}/attachments`, {
        method: "POST",
        body: form,
      });

      setAttachments((current) => [...current, saved]);
      event.target.value = "";
    }, "Uploading attachment…");
  }

  async function downloadAttachment(attachment) {
    await perform(async () => {
      const result = await apiRequest(attachment.download_url);
      window.open(result.url, "_blank", "noopener,noreferrer");
    }, "Preparing download…");
  }

  async function send(event) {
    event.preventDefault();
    if (pending || conversation.read_only) return;
    const form = event.currentTarget;
    const values = new FormData(form);
    const message = values.get("message").trim();
    const isInternal = values.get("visibility") === "internal" || !conversation.can_send;
    if (!message || message.length > messageLimit) {
      setActionError("Enter a message of 1–5,000 characters.");
      return;
    }
    if (draft.current?.message !== message || draft.current?.is_internal !== isInternal) {
      draft.current = { request_id: crypto.randomUUID(), message, is_internal: isInternal };
    }
    const sent = await perform(async () => {
      const saved = await apiRequest(`${ticketPath}/messages`, { method: "POST", body: JSON.stringify(draft.current) });
      addMessages([saved]);
      refresh();
    }, sendingMessage);
    if (sent) {
      form.reset();
      draft.current = null;
    } else {
      refresh();
    }
  }

  return (
    <section className="ticket-conversation" aria-labelledby={headingId}>
      <div className="section-heading">
        <h3 id={headingId}>Conversation</h3>
        {conversation?.can_claim && (
          <button
            type="button"
            className="secondary-button"
            disabled={Boolean(pending)}
            onClick={() => perform(async () => {
              try {
                await apiRequest(`${ticketPath}/assignment`, { method: "PUT" });
              } finally {
                refresh();
              }
            }, "Assigning ticket…")}
          >
            Assign to me
          </button>
        )}
      </div>
      {!conversation && !loadError && <p role="status">Loading conversation…</p>}
      {loadError && <p role="alert">Could not load the conversation. {loadError}</p>}
      {conversation && (
        <>
          <p className="conversation-assignment">
            {conversation.assigned_technician ? `Assigned technician: ${conversation.assigned_technician}` : "Awaiting technician assignment"}
            {live && <span className="conversation-live">Live updates</span>}
          </p>
          {conversation.can_read && (
            <>
          <div className="ticket-attachments">
            <h4>Attachments</h4>

            {attachments.length === 0 && <p>No attachments.</p>}

            <ul>
              {attachments.map((attachment) => (
                <li key={attachment.id}>
                  <button
                    type="button"
                    className="link-button"
                    onClick={() => downloadAttachment(attachment)}
                  >
                    {attachment.filename}
                  </button>
                  <small>
                    {" "}({Math.ceil(attachment.size_bytes / 1024)} KB)
                  </small>
                </li>
              ))}
            </ul>

            {!conversation.read_only && (
              <label className="secondary-button attachment-upload">
                Add file
                <input
                  type="file"
                  accept="image/png,image/jpeg,image/gif,image/webp,application/pdf,text/plain"
                  onChange={uploadAttachment}
                  hidden
                />
              </label>
            )}
          </div>
              {hasOlder && (
                <button type="button" className="secondary-button" disabled={Boolean(pending)}
                  onClick={() => perform(loadOlder, "Loading older messages…")}>
                  Load older messages
                </button>
              )}
              <ul className="conversation-messages" role="log" aria-label="Ticket messages" ref={messageList}>
                {messages.map((message) => (
                  <li key={message.id} className={`${message.sender_role}-message${message.sent_by_you ? " own-message" : ""}${message.is_internal ? " internal-note" : ""}`}>
                    <div className="message-heading">
                      <strong>{message.sent_by_you ? "You" : message.sender_name}</strong>
                      {message.is_internal && <span className="message-note-label">Internal note</span>}
                      <time dateTime={message.created_at}>{new Date(message.created_at).toLocaleString()}</time>
                    </div>
                    <p>{message.message}</p>
                  </li>
                ))}
                {messages.length === 0 && <li className="conversation-empty">No messages yet.</li>}
              </ul>
            </>
          )}
          {conversation.read_only && <p>This conversation is read-only until a technician reopens the ticket.</p>}
          {(conversation.can_send || conversation.can_note || (conversation.read_only && conversation.can_read && conversation.assigned_technician)) && (
              <form onSubmit={send}>
                <fieldset disabled={sending || conversation.read_only}>
                  {conversation.can_note && conversation.can_send && (
                    <label>Message type
                      <select name="visibility">
                        <option value="public">Public reply</option>
                        <option value="internal">Internal note</option>
                      </select>
                    </label>
                  )}
                  {conversation.can_note && !conversation.can_send && <p className="message-note-label">Internal note</p>}
                  <label>Message<textarea name="message" required maxLength={messageLimit} rows={3} /></label>
                  <button disabled={Boolean(pending)}>{sending ? "Sending…" : "Send message"}</button>
                </fieldset>
              </form>
          )}
          {!conversation.read_only && !conversation.can_send && !conversation.can_note && (
            <p>{!conversation.has_requester
              ? "This ticket has no requester account for replies."
              : conversation.assigned_technician
                ? "The requester and assigned technician can read and reply here."
                : "You can send messages when a technician claims this ticket."}</p>
          )}
        </>
      )}
      {actionError && <p role="alert">{actionError}</p>}
      <div role="status">{pending && <p>{pending}</p>}</div>
      <div role="status">{catchingUp && <p>Catching up on messages…</p>}</div>
    </section>
  );
}
