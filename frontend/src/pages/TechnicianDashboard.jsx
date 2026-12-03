import TicketListStatus from "../components/TicketListStatus";
import { useEffect, useRef, useState } from "react";
import TicketConversation from "../components/TicketConversation";
import TicketMetadata from "../components/TicketMetadata";
import { apiRequest } from "../services/api";
import { CATEGORIES, PRIORITIES, STATUSES, useTickets } from "./useTickets";

const fields = [
  { key: "status", label: "Status", options: STATUSES },
  { key: "category", label: "Category", options: CATEGORIES },
  { key: "priority", label: "Priority", options: PRIORITIES },
];

function TicketEditor({ ticket, saving, onSave }) {
  function save(event) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const changes = Object.fromEntries(
      fields.map(({ key }) => [key, form.get(key)]).filter(([key, value]) => value !== ticket[key]),
    );
    if (Object.keys(changes).length > 0) onSave(changes);
  }

  return (
    <form onSubmit={save}>
      <fieldset disabled={saving}>
        <legend>Edit ticket</legend>
        <div className="control-row">
          {fields.map(({ key, label, options }) => (
            <label key={key}>{label}
              <select key={ticket[key]} name={key} defaultValue={ticket[key]}>
                {options.map((value) => <option key={value}>{value}</option>)}
              </select>
            </label>
          ))}
        </div>
        <button>Save changes</button>
      </fieldset>
    </form>
  );
}

export default function TechnicianDashboard() {
  const { tickets, loading, error, refresh } = useTickets();
  const [filters, setFilters] = useState({});
  const [selectedId, setSelectedId] = useState(null);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState("");
  const [savedMessage, setSavedMessage] = useState("");
  const queueHeading = useRef(null);
  const detailHeading = useRef(null);
  const openedFrom = useRef(null);
  const hasFilters = Object.values(filters).some(Boolean);
  const visibleTickets = tickets.filter((ticket) => (
    (!filters.needsReview || ticket.needs_priority_review) &&
    fields.every(({ key }) => !filters[key] || filters[key] === ticket[key])
  ));
  const selected = tickets.find((ticket) => ticket.id === selectedId);

  useEffect(() => {
    if (selectedId !== null) detailHeading.current?.focus();
  }, [selectedId]);

  function openTicket(id, button) {
    if (id === selectedId) {
      detailHeading.current?.focus();
      return;
    }
    openedFrom.current = button;
    setSelectedId(id);
    setSaveError("");
    setSavedMessage("");
  }

  function closeTicket() {
    setSelectedId(null);
    const target = openedFrom.current?.isConnected ? openedFrom.current : queueHeading.current;
    target?.focus();
  }

  async function saveTicket(changes) {
    if (saving) return;
    setSaving(true);
    setSaveError("");
    setSavedMessage("");
    try {
      const updated = await apiRequest(`/tickets/${selected.id}`, {
        method: "PATCH",
        body: JSON.stringify(changes),
      });
      refresh(updated);
      setSavedMessage(changes.status
        ? `Ticket #${updated.id} was updated to ${updated.status}.`
        : `Ticket #${updated.id} was updated.`);
    } catch (error) {
      setSaveError(error.message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <main className="page technician-dashboard">
      <h1>Technician Dashboard</h1>
      <div className={selected ? "technician-workspace has-ticket-details" : "technician-workspace"}>
        <section className="panel" aria-labelledby="ticket-queue-heading">
          <div className="section-heading">
            <h2 id="ticket-queue-heading" ref={queueHeading} tabIndex={-1}>Support tickets</h2>
            <button type="button" className="secondary-button" onClick={() => refresh()} disabled={loading || saving}>
              Refresh tickets
            </button>
          </div>
          <div className="control-row ticket-filters">
            {fields.map(({ key, label, options }) => (
              <label key={key}>Filter by {label.toLowerCase()}
                <select value={filters[key] || ""} onChange={(event) => {
                  setFilters({ ...filters, [key]: event.target.value });
                }}>
                  <option value="">All</option>
                  {options.map((value) => <option key={value}>{value}</option>)}
                </select>
              </label>
            ))}
            <label className="priority-review-filter">
              <input
                type="checkbox"
                checked={Boolean(filters.needsReview)}
                onChange={(event) => setFilters({ ...filters, needsReview: event.target.checked })}
              />
              Needs priority review
            </label>
          </div>
          <div className="section-heading ticket-results">
            <p aria-live="polite">
              {tickets.length > 0 && `${visibleTickets.length} of ${tickets.length} ${tickets.length === 1 ? "ticket" : "tickets"}`}
            </p>
            <button type="button" className="secondary-button" onClick={() => setFilters({})} disabled={!hasFilters}>
              Clear filters
            </button>
          </div>
          <TicketListStatus loading={loading} hasTickets={tickets.length > 0} />
          {error && <p role="alert">Could not load tickets. {error}</p>}
          {!loading && !error && visibleTickets.length === 0 && (
            <p>{tickets.length > 0 ? "No matching tickets." : "No tickets submitted yet."}</p>
          )}
          {visibleTickets.length > 0 && (
            <ul className="ticket-list">
              {visibleTickets.map((ticket) => (
                <li key={ticket.id} className={ticket.id === selectedId ? "selected-ticket" : undefined}>
                  <button
                    type="button"
                    className="ticket-link"
                    aria-current={ticket.id === selectedId || undefined}
                    disabled={saving}
                    onClick={(event) => openTicket(ticket.id, event.currentTarget)}
                  >
                    #{ticket.id} {ticket.title}
                  </button>
                  <p className="ticket-preview">{ticket.description}</p>
                  <TicketMetadata ticket={ticket} showTeam showPriorityReview />
                </li>
              ))}
            </ul>
          )}
        </section>
        {selected && (
          <section className="panel ticket-details" aria-labelledby="ticket-detail-heading">
            <div className="section-heading">
              <h2 id="ticket-detail-heading" ref={detailHeading} tabIndex={-1}>Ticket #{selected.id} · {selected.title}</h2>
              <button type="button" className="secondary-button" onClick={closeTicket} disabled={saving}>Close details</button>
            </div>
            <p className="ticket-description">{selected.description}</p>
            <TicketMetadata ticket={selected} showTeam showPriorityReview />
            <p>Requester {selected.requester_id ?? "Unassigned historical ticket"} · Classification {selected.classification_source}</p>
            {selected.classification_confidence != null && (
              <p>Model confidence {Math.round(selected.classification_confidence * 100)}%</p>
            )}
            <div className="control-row ticket-status-actions">
              <button
                type="button"
                className="secondary-button"
                disabled={saving || selected.status === "In Progress"}
                onClick={() => saveTicket({ status: "In Progress" })}
              >
                Mark in progress
              </button>
              <button
                type="button"
                disabled={saving}
                onClick={() => saveTicket({ status: selected.status === "Resolved" ? "Open" : "Resolved" })}
              >
                {selected.status === "Resolved" ? "Reopen ticket" : "Resolve ticket"}
              </button>
            </div>
            {saveError && <p role="alert">Could not update ticket. {saveError}</p>}
            <div role="status">
              {saving && <p>Saving ticket…</p>}
              {savedMessage && <p className="ticket-save-success">{savedMessage}</p>}
            </div>
            <TicketEditor key={selected.id} ticket={selected} saving={saving} onSave={saveTicket} />
            <TicketConversation key={`conversation-${selected.id}`} ticketId={selected.id} ticketStatus={selected.status} />
          </section>
        )}
      </div>
    </main>
  );
}
