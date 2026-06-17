export function formatEvent(event) {
  const when = event.created_at;
  return `${event.id} @ ${when}`;
}
