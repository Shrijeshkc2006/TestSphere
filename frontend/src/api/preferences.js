export const defaultPreferences = {
  browser: "chromium",
  viewport: "1280x720",
  timeout_ms: 30000,
  retry_count: 2,
};
function key() {
  return (
    "testsphere.preferences." + (localStorage.getItem("ts_user_id") || "local")
  );
}
export function readPreferences() {
  try {
    return {
      ...defaultPreferences,
      ...JSON.parse(localStorage.getItem(key()) || "{}"),
    };
  } catch {
    return { ...defaultPreferences };
  }
}
export function savePreferences(value) {
  localStorage.setItem(key(), JSON.stringify(value));
}
export function runDefaults() {
  const { browser, viewport } = readPreferences();
  const [viewport_width, viewport_height] = viewport.split("x").map(Number);
  return { browser, viewport_width, viewport_height };
}
