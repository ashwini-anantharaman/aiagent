export function renderUser(data) {
  const id = data.user_id;
  const name = data.name;
  return { id, name, label: `${name} (${id})` };
}

export function mountProfile(root, payload) {
  const view = renderUser(payload);
  root.textContent = view.label;
  return view;
}
