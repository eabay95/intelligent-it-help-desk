export default function TicketMetadata({ ticket, showTeam = false, showPriorityReview = false }) {
  return (
    <dl className="ticket-metadata">
      <div><dt>Status</dt><dd>{ticket.status}</dd></div>
      <div><dt>Category</dt><dd>{ticket.category}</dd></div>
      <div>
        <dt>Priority</dt>
        <dd>
          {ticket.priority}
          {showPriorityReview && ticket.needs_priority_review && (
            <span className="priority-review-badge">Needs priority review</span>
          )}
        </dd>
      </div>
      {showTeam && <div><dt>Recommended team</dt><dd>{ticket.recommended_team}</dd></div>}
    </dl>
  );
}
