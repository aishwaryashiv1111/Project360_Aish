// The one place the UI compares roles and titles. It only decides what to show:
// the server enforces every permission with require(...), whatever the UI shows.
export function hasRole(user, ...roles) {
  return Boolean(user) && roles.includes(user.role)
}

export function hasTitle(user, ...titles) {
  return Boolean(user) && titles.includes(user.title)
}
