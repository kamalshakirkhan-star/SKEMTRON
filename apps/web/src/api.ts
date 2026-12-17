const DEFAULT_API = "http://127.0.0.1:8000";
const configuredApi = new URLSearchParams(window.location.search).get("api");

function isLocalApiUrl(value: string | null): value is string {
  if (!value) return false;
  try {
    const url = new URL(value);
    return (
      url.protocol === "http:" &&
      url.hostname === "127.0.0.1" &&
      url.port !== "" &&
      Number(url.port) > 0 &&
      Number(url.port) <= 65535
    );
  } catch {
    return false;
  }
}

const API = isLocalApiUrl(configuredApi) ? new URL(configuredApi).origin : DEFAULT_API;

export default API;
