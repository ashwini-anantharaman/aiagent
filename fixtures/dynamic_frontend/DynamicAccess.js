"""Failure-mode fixtures for dynamic field access (grep should miss)."""

export function renderDynamic(data, field = "user_id") {
  return data[field];
}

export function renderDestructure(data) {
  const { user_id: id } = data;
  return id;
}

export function renderComputed(data) {
  const key = "user" + "_id";
  return data[key];
}
