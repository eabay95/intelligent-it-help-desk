import { useCallback, useEffect, useRef, useState } from "react";
import { apiRequest } from "../services/api";
import { getSupabase } from "../services/supabase";

const pollInterval = 5000;
const connectedPollInterval = 30000;

function mergeMessages(current, incoming) {
  const byId = new Map(current.map((message) => [message.id, message]));
  for (const message of incoming) byId.set(message.id, message);
  return [...byId.values()].sort((left, right) => (
    left.created_at.localeCompare(right.created_at) || left.id.localeCompare(right.id)
  ));
}

export function useTicketConversation(ticketId) {
  const ticketPath = `/tickets/${ticketId}`;
  const [conversation, setConversation] = useState(null);
  const [messages, setMessages] = useState([]);
  const [hasOlder, setHasOlder] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [live, setLive] = useState(false);
  const [catchingUp, setCatchingUp] = useState(false);
  const connected = useRef(false);
  const runner = useRef(null);
  const scope = useRef(null);

  const refresh = useCallback(() => { runner.current?.(); }, []);
  const addMessages = useCallback((incoming) => {
    if (incoming.length) setMessages((current) => mergeMessages(current, incoming));
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    scope.current = controller.signal;
    const options = { signal: controller.signal };
    let cursor = null;
    let loading = false;
    let queued = false;
    let lastSync = 0;
    let catchUpTimer;

    async function readMessages() {
      let more;
      do {
        const initialPage = cursor === null;
        const query = initialPage ? "" : `?after=${encodeURIComponent(cursor)}`;
        const page = await apiRequest(`${ticketPath}/messages${query}`, options);
        if (controller.signal.aborted) return;
        addMessages(page.messages);
        if (initialPage) setHasOlder(page.has_more);
        cursor = page.messages.at(-1)?.id ?? cursor;
        more = !initialPage && page.has_more;
      } while (more);
    }

    async function sync({ afterReconnect = false } = {}) {
      if (controller.signal.aborted) return;
      if (afterReconnect && catchUpTimer === undefined) {
        catchUpTimer = window.setTimeout(() => setCatchingUp(true), 200);
      }
      if (loading) {
        queued = true;
        return;
      }
      loading = true;
      try {
        do {
          queued = false;
          const details = await apiRequest(`${ticketPath}/conversation`, options);
          if (controller.signal.aborted) return;
          if (details.can_read) {
            await readMessages();
          } else {
            cursor = null;
            setMessages([]);
            setHasOlder(false);
          }
          if (controller.signal.aborted) return;
          setConversation(details);
          setLoadError("");
          lastSync = Date.now();
        } while (queued);
      } catch (error) {
        if (!controller.signal.aborted) {
          if (error.status === 403 || error.status === 404) {
            cursor = null;
            setConversation(null);
            setMessages([]);
            setHasOlder(false);
          }
          setLoadError(error.message);
        }
      } finally {
        loading = false;
        window.clearTimeout(catchUpTimer);
        catchUpTimer = undefined;
        if (!controller.signal.aborted) setCatchingUp(false);
      }
    }

    runner.current = sync;
    sync();
    const timer = window.setInterval(() => {
      if (document.visibilityState !== "hidden" && (!connected.current || Date.now() - lastSync >= connectedPollInterval)) sync();
    }, pollInterval);
    window.addEventListener("online", sync);
    function onVisibility() {
      if (document.visibilityState === "visible") sync();
    }
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      controller.abort();
      window.clearTimeout(catchUpTimer);
      setCatchingUp(false);
      runner.current = null;
      window.clearInterval(timer);
      window.removeEventListener("online", sync);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [ticketPath, addMessages]);

  const topic = conversation?.realtime_topic;
  useEffect(() => {
    if (import.meta.env.VITE_TICKET_REALTIME !== "true" || !topic) return;
    const supabase = getSupabase();
    let disposed = false;
    let retry;
    let channel;
    let hasSubscribed = false;

    function retrySubscription() {
      if (!retry && !disposed) retry = window.setTimeout(subscribe, pollInterval);
    }

    async function subscribe() {
      retry = undefined;
      try {
        if (channel) {
          const previous = channel;
          channel = null;
          await supabase.removeChannel(previous);
        }
        await supabase.realtime.setAuth();
        if (disposed) return;
        const subscription = supabase.channel(topic, { config: { private: true } });
        channel = subscription;
        subscription.on("broadcast", { event: "conversation_changed" }, refresh).subscribe((status) => {
          if (disposed || channel !== subscription) return;
          const wasConnected = connected.current;
          connected.current = status === "SUBSCRIBED";
          const afterReconnect = hasSubscribed && !wasConnected && connected.current;
          hasSubscribed ||= connected.current;
          setLive(connected.current);
          runner.current?.({ afterReconnect });
          if (status === "CLOSED") retrySubscription();
        });
      } catch {
        retrySubscription();
      }
    }

    subscribe();
    return () => {
      disposed = true;
      connected.current = false;
      window.clearTimeout(retry);
      if (channel) void supabase.removeChannel(channel);
    };
  }, [topic, refresh]);

  async function loadOlder() {
    const before = messages[0]?.id;
    const signal = scope.current;
    if (!before || !signal || signal.aborted) return;
    const page = await apiRequest(`${ticketPath}/messages?before=${encodeURIComponent(before)}`, { signal });
    if (!signal.aborted) {
      addMessages(page.messages);
      setHasOlder(page.has_more);
    }
  }

  return { conversation, messages, loadError, hasOlder, loadOlder, refresh, addMessages, catchingUp, live: Boolean(topic && live) };
}
