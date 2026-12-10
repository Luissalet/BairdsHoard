// The toolbar and the input panel use the same switches and the same board-reported state.
export function mountInputControls(container, { english = false, onChange = () => {} } = {}) {
  const language = english ? {
    mouse: "Mouse", keyboard: "Keyboard", off: "Off", waiting: "Waiting for Bluetooth",
    ready: "Connected", pairing: "Pairing", missing: "USB disconnected", old: "Update firmware",
    unknown: "Unavailable", loading: "Checking…", toggle: "Bluetooth", stuck: "USB not answering",
    replug: "The board has power but its USB port does not answer. It restarts itself within a minute. If it stays like this, unplug it and plug it in again.",
    deaf: "The board's serial port does not answer. Baird restarts the board by itself within seconds; Reconnect asks again.",
    reconnect: "Reconnect", reconnecting: "Reconnecting…", reconnected: "Boards restarted. Bluetooth returns in a few seconds.",
    reconnectHint: "Restart both boards over USB"
  } : {
    mouse: "Ratón", keyboard: "Teclado", off: "Desactivado", waiting: "Esperando Bluetooth",
    ready: "Conectado", pairing: "Emparejando", missing: "Sin USB", old: "Actualizar firmware",
    unknown: "Sin respuesta", loading: "Comprobando…", toggle: "Bluetooth", stuck: "USB bloqueado",
    replug: "La placa tiene corriente pero su USB no responde. Se reinicia sola en menos de un minuto. Si sigue así, desenchúfala y vuelve a enchufarla.",
    deaf: "El puerto serie de la placa no responde. Baird la reinicia solo en unos segundos; Reconectar lo vuelve a pedir.",
    reconnect: "Reconectar", reconnecting: "Reconectando…", reconnected: "Placas reiniciadas. El Bluetooth vuelve en unos segundos.",
    reconnectHint: "Reinicia las dos placas por USB"
  };
  const roles = ["mouse", "keyboard"];
  const controls = {};
  const MISSES = 2;  // One unanswered read keeps the last known state on screen.
  async function post(url, body) {
    const response = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || language.unknown);
    return data;
  }

  function render(role, status, error = "") {
    const c = controls[role];
    c.status = status;
    const state = !status ? "unknown" : status.stuck ? "stuck" : !status.usb ? "missing" : status.enabled === false ? "off" :
      status.paired ? "ready" : status.connected ? "pairing" : "waiting";
    c.button.dataset.state = state;
    c.label.textContent = language[state];
    c.button.title = error || (state === "stuck" ? (status.deaf ? language.deaf : language.replug) :
      status?.usb && typeof status.enabled !== "boolean" ? language.old : language[role] + " Bluetooth");
    c.button.setAttribute("aria-checked", String(status?.enabled === true));
    c.button.disabled = c.writing || typeof status?.enabled !== "boolean";
    onChange(role, status, error);
  }
  for (const role of roles) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "btn ghost hid-switch";
    button.setAttribute("role", "switch");
    button.setAttribute("aria-label", language[role] + " " + language.toggle);
    button.setAttribute("aria-checked", "false");
    button.disabled = true;
    const track = document.createElement("span");
    track.className = "hid-track";
    track.setAttribute("aria-hidden", "true");
    const label = document.createElement("small");
    label.id = "hid-" + role + "-state";
    label.textContent = language.loading;
    button.setAttribute("aria-describedby", label.id);
    button.append(track, language[role], label);
    container.append(button);
    const c = controls[role] = { button, label, status: null, version: 0, writing: false, misses: 0 };
    button.onclick = async () => {
      if (c.writing || typeof c.status?.enabled !== "boolean") return;
      c.writing = true;
      c.version++;
      button.disabled = true;
      try {
        const updated = await post("/api/input/" + role + "/enabled", { enabled: !c.status.enabled });
        c.writing = false;
        render(role, updated);
      } catch (error) {
        c.writing = false;
        render(role, null, error.message);
      }
    };
  }
  let reading = false;
  let settling = 0;  // While restarted boards come back, the switches keep what they showed.
  async function refresh() {
    if (reading || document.hidden || Date.now() < settling) return;
    reading = true;
    const versions = roles.map(role => controls[role].version);
    const apply = (states, error = "") => {
      roles.forEach((role, i) => {
        const c = controls[role];
        if (c.writing || c.version !== versions[i]) return;
        const status = states?.[role];
        const failure = status?.error || error;
        if (!failure) c.misses = 0;
        else if (c.status && ++c.misses < MISSES) return;
        render(role, failure ? null : status, failure);
      });
    };
    try {
      const response = await fetch("/api/input/status", { cache: "no-store" });
      const states = await response.json();
      if (!response.ok) throw new Error(states.error || language.unknown);
      apply(states);
    } catch (error) {
      apply(null, error.message);
    } finally { reading = false; }
  }
  // One button for every board: it restarts the ones that answer and says what the others need.
  const reconnect = document.createElement("button");
  reconnect.type = "button";
  reconnect.className = "btn ghost hid-reconnect";
  reconnect.textContent = language.reconnect;
  reconnect.title = language.reconnectHint;
  const outcome = document.createElement("small");
  outcome.className = "hid-outcome";
  outcome.setAttribute("role", "status");
  container.append(reconnect, outcome);
  reconnect.onclick = async () => {
    reconnect.disabled = true;
    outcome.textContent = language.reconnecting;
    const failures = [];
    try {
      // One request for both boards: no port is opened while the other board is starting.
      const outcomes = await post("/api/input/restart", {});
      for (const role of roles) if (outcomes[role]?.error) failures.push(language[role] + ": " + outcomes[role].error);
    } catch (error) {
      for (const role of roles) failures.push(language[role] + ": " + error.message);
    }
    outcome.textContent = failures.length ? failures.join(" ") : language.reconnected;
    if (failures.length < roles.length) settling = Date.now() + 10500;
    window.setTimeout(() => {
      reconnect.disabled = false;
      if (!failures.length) outcome.textContent = "";
      refresh();
    }, failures.length < roles.length ? 10600 : 0);
  };
  document.addEventListener("visibilitychange", refresh);
  window.setInterval(refresh, 5000);
  refresh();
  return refresh;
}
