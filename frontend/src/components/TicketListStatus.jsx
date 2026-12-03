export default function TicketListStatus({ loading, hasTickets }) {
  return (
    <div role="status">
      {loading && <p>{hasTickets ? "Refreshing tickets…" : "Loading tickets…"}</p>}
    </div>
  );
}
