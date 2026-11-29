import { useEffect, useRef, useState } from "react";
import TicketMetadata from "../components/TicketMetadata";
import { apiRequest } from "../services/api";
import { useTickets } from "./useTickets";

const titleLimit = 160;
const descriptionLimit = 5000;
const ticketTextError = "Enter a title (1–160 characters) and a description (1–5,000 characters).";

function readTicketText(values) {
  const title = values.get("title").trim();
  const description = values.get("description").trim();
  if (!title || !description || title.length > titleLimit || description.length > descriptionLimit) return null;
  return { title, description };
}

function TicketTextFields({ ticket, titleRef }) {
  return (
    <>
      <label>Title
        <input ref={titleRef} name="title" required maxLength={titleLimit} defaultValue={ticket?.title} />
      </label>
      <label>Description
        <textarea name="description" required maxLength={descriptionLimit} rows={5} defaultValue={ticket?.description} />
      </label>
    </>
  );
}

function EmployeeTicketDialog({ ticket, onClose, onUpdated }) {
  const dialogRef = useRef(null);
  const closeRef = useRef(null);
  const titleRef = useRef(null);
  const [editing, setEditing] = useState(false);
  const [pending, setPending] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const resolved = ticket.status === "Resolved";

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog.open) dialog.showModal();
  }, []);

  useEffect(() => {
    if (editing) titleRef.current?.focus();
  }, [editing]);

  useEffect(() => {
    if (notice && !pending) closeRef.current?.focus();
  }, [notice, pending]);

  async function updateTicket(action, options) {
    const reopening = action === "reopen";
    setPending(reopening ? "Reopening ticket…" : "Saving changes…");
    setError("");
    setNotice("");
    try {
      const updated = await apiRequest(`/tickets/${ticket.id}/${action}`, options);
      onUpdated(updated);
      setEditing(false);
      const message = reopening ? `Ticket #${ticket.id} was reopened.` : `Ticket #${ticket.id} was updated.`;
      const teamChanged = !reopening && updated.recommended_team !== ticket.recommended_team;
      setNotice(teamChanged ? `${message} Recommended team is now ${updated.recommended_team}.` : message);
    } catch (error) {
      setError(error.message);
    } finally {
      setPending("");
    }
  }

  function saveDetails(event) {
    event.preventDefault();
    if (pending) return;
    const details = readTicketText(new FormData(event.currentTarget));
    if (!details) {
      setError(ticketTextError);
      return;
    }
    updateTicket("details", { method: "PUT", body: JSON.stringify(details) });
  }

  return (
    <dialog
      ref={dialogRef}
      className="ticket-dialog"
      aria-labelledby="employee-ticket-heading"
      onClose={onClose}
      onCancel={(event) => { if (pending) event.preventDefault(); }}
    >
      <div className="section-heading">
        <h2 id="employee-ticket-heading">Ticket #{ticket.id} · {ticket.title}</h2>
        <button
          ref={closeRef}
          type="button"
          className="secondary-button"
          disabled={Boolean(pending)}
          onClick={() => dialogRef.current.close()}
        >
          Close
        </button>
      </div>
      <TicketMetadata ticket={ticket} showTeam />
      <dl className="ticket-metadata">
        <div><dt>Submitted</dt><dd>{new Date(ticket.created_at).toLocaleString()}</dd></div>
        <div><dt>Last updated</dt><dd>{new Date(ticket.updated_at).toLocaleString()}</dd></div>
      </dl>

      {editing && !resolved ? (
        <form onSubmit={saveDetails}>
          <fieldset disabled={Boolean(pending)}>
            <TicketTextFields ticket={ticket} titleRef={titleRef} />
            <div className="control-row">
              <button>Save changes</button>
              <button type="button" className="secondary-button" onClick={() => {
                setEditing(false);
                setError("");
                closeRef.current.focus();
              }}>
                Cancel edit
              </button>
            </div>
          </fieldset>
        </form>
      ) : (
        <>
          <h3>Description</h3>
          <p className="ticket-description">{ticket.description}</p>
          {resolved ? (
            <button type="button" disabled={Boolean(pending)} onClick={() => updateTicket("reopen", { method: "POST" })}>
              Reopen ticket
            </button>
          ) : (
            <button type="button" disabled={Boolean(pending)} onClick={() => {
              setEditing(true);
              setNotice("");
            }}>
              Edit ticket
            </button>
          )}
        </>
      )}
      {error && <p role="alert">{error}</p>}
      <div role="status">{(pending || notice) && <p>{pending || notice}</p>}</div>
    </dialog>
  );
}

export default function EmployeePortal() {
  const { tickets, loading, error, refresh } = useTickets();
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState("");
  const [ticketId, setTicketId] = useState(null);
  const [selectedId, setSelectedId] = useState(null);
  const selected = tickets.find((ticket) => ticket.id === selectedId);

  async function submit(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = new FormData(form);
    const details = readTicketText(values);
    setTicketId(null);
    if (!details) {
      setSubmitError(ticketTextError);
      return;
    }
    setSubmitting(true);
    setSubmitError("");
    try {
      const ticket = await apiRequest("/tickets", {
        method: "POST",
        body: JSON.stringify({
          ...details,
          impact: values.get("impact") || null,
          urgency: values.get("urgency") || null,
        }),
      });
      form.reset();
      setTicketId(ticket.id);
      refresh(ticket);
    } catch (error) {
      setSubmitError(error.message);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="page">
      <h1>Employee Portal</h1>
      <p>Submit and track your IT support requests.</p>

      <section className="panel">
        <h2>Submit a ticket</h2>
        <form onSubmit={submit}>
          <fieldset disabled={submitting}>
            <TicketTextFields />
            <div className="control-row">
              <label>Impact (optional)
                <select name="impact">
                  <option value="">Not specified</option>
                  <option value="Individual">Individual (only me)</option>
                  <option value="Team">Team (multiple people)</option>
                  <option value="Organization">Organization (company-wide)</option>
                </select>
              </label>
              <label>Urgency (optional)
                <select name="urgency">
                  <option value="">Not specified</option>
                  <option value="Routine">Routine (work can continue)</option>
                  <option value="Blocked">Blocked (work cannot continue)</option>
                </select>
              </label>
            </div>
            <button>{submitting ? "Submitting…" : "Submit ticket"}</button>
          </fieldset>
        </form>
        {submitError && <p role="alert">{submitError}</p>}
        {ticketId !== null && <p role="status">Ticket #{ticketId} was submitted.</p>}
      </section>

      <section className="panel">
        <div className="section-heading">
          <h2>Your tickets</h2>
          <button type="button" onClick={() => refresh()} disabled={loading}>Refresh tickets</button>
        </div>
        {loading && <p role="status">Loading tickets…</p>}
        {error && <p role="alert">Could not load tickets. {error}</p>}
        {!loading && !error && tickets.length === 0 && <p>No tickets submitted yet.</p>}
        <ul className="ticket-list">
          {tickets.map((ticket) => (
            <li key={ticket.id}>
              <h3>
                <button type="button" className="ticket-link" aria-haspopup="dialog" onClick={() => setSelectedId(ticket.id)}>
                  #{ticket.id} {ticket.title}
                </button>
              </h3>
              <TicketMetadata ticket={ticket} showTeam />
            </li>
          ))}
        </ul>
      </section>
      {selected && (
        <EmployeeTicketDialog
          key={selected.id}
          ticket={selected}
          onClose={() => setSelectedId(null)}
          onUpdated={refresh}
        />
      )}
    </main>
  );
}
