import { useEffect, useState } from "react";
import { apiRequest } from "../services/api";

export default function TicketTroubleshooting({ ticketId }) {
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();

    async function loadGuide() {
      try {
        const data = await apiRequest(`/tickets/${ticketId}/troubleshooting`, {
          signal: controller.signal,
        });
        if (!controller.signal.aborted) setResult(data);
      } catch (err) {
        if (!controller.signal.aborted) setError(err.message);
      }
    }

    loadGuide();
    return () => controller.abort();
  }, [ticketId]);

  return (
    <section aria-label="Troubleshooting guidance">
      <h3>Troubleshooting guidance</h3>
      {error && <p role="alert">Could not load guidance. {error}</p>}
      {!error && !result && <p role="status">Finding a matching guide…</p>}
      {result && !result.article && <p>No matching guide found.</p>}
      {result?.article && (
        <>
          <h4>AI-ranked troubleshooting suggestions</h4>

          {result.suggestions == null ? (
            <p>The recommendation service is unavailable. You can still read the source guide below.</p>
          ) : result.suggestions.length === 0 ? (
            <p>No individual steps matched this ticket.</p>
          ) : (
            <ol>
              {result.suggestions.map((step) => (
                <SuggestionRow
                  key={step}
                  ticketId={ticketId}
                  step={step}
                  review={result.reviews[step]}
                />
              ))}
            </ol>
          )}

          <details>
            <summary>Source: {result.article.source_title}</summary>
            <div style={{ whiteSpace: "pre-line" }}>{result.article.guidance}</div>
          </details>
        </>
      )}
    </section>
  );
}

function SuggestionRow({ ticketId, step, review }) {
  const [accepted, setAccepted] = useState(review.accepted);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  async function save(choice) {
    setSaving(true);
    setError("");
    try {
      const decision = await apiRequest(`/tickets/${ticketId}/troubleshooting/${review.id}`, {
        method: "PUT",
        body: JSON.stringify({ accepted: choice }),
      });
      setAccepted(decision.accepted);
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <li>
      <p>{step}</p>
      <button type="button" disabled={saving || accepted === true} onClick={() => save(true)}>
        Accept
      </button>
      <button type="button" disabled={saving || accepted === false} onClick={() => save(false)}>
        Reject
      </button>
      <span role="status">
        {saving ? " Saving…" : accepted === true ? " Accepted" : accepted === false ? " Rejected" : ""}
      </span>
      {error && <p role="alert">{error}</p>}
    </li>
  );
}
