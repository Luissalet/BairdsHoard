import { mountInputControls } from "/keyboard-controls.js";
import { mountMouseRoutines } from "/mouse-routines.js";

const text = document.querySelector("#text");
const send = document.querySelector("#send");
const refresh = document.querySelector("#refresh");
const state = document.querySelector("#state");
const result = document.querySelector("#result");
let paired = false;
let mousePaired = false;
const mouseState = document.querySelector("#mouse-state");
const mouseResult = document.querySelector("#mouse-result");
const picture = document.querySelector("#picture");
const mouseX = document.querySelector("#mouse-x");
const mouseY = document.querySelector("#mouse-y");
const move = document.querySelector("#move");
const click = document.querySelector("#click");

function update() {
  send.disabled = !paired || !text.value || refresh.disabled;
  const validPoint = [mouseX, mouseY].every(input => Number.isFinite(input.valueAsNumber) && input.validity.valid);
  move.disabled = click.disabled = !mousePaired || !validPoint || refresh.disabled;
  document.querySelector("#add-point").disabled = !validPoint;
}

async function post(path, body) {
  const response = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const reply = await response.json();
  if (!response.ok) throw new Error(reply.error || "Baird no responde.");
  return reply;
}

function health(status) {
  if (!status?.firmware) return "";
  const hours = status.uptime_s / 3600;
  const running = hours >= 1 ? hours.toFixed(1).replace(".", ",") + " h" : Math.round(status.uptime_s / 60) + " min";
  return " Firmware " + status.firmware + " · encendida hace " + running + " · cortes de Bluetooth: " + status.drops +
    (status.fault ? " · último error: " + status.fault : "");
}

const check = mountInputControls(document.querySelector("#input-switches"), {
  onChange(role, status, error) {
    const ready = Boolean(status?.usb && status.enabled !== false && status.paired);
    const message = error || (!status?.usb ? "Conecta la placa por USB al PC de Baird." :
      status.enabled === false ? "Bluetooth desactivado." :
      ready ? "Conectado al equipo de destino." : "Placa USB lista. Esperando conexión Bluetooth.") + (error ? "" : health(status));
    if (role === "mouse") {
      mousePaired = ready;
      mouseState.textContent = message;
    } else {
      paired = ready;
      state.textContent = message;
    }
    update();
  }
});

send.onclick = async () => {
  refresh.disabled = true;
  text.readOnly = true;
  update();
  result.textContent = "Enviando…";
  try {
    const reply = await post("/api/keyboard/text", { text: text.value });
    result.textContent = "Caracteres enviados al teclado: " + reply.sent + ".";
    text.value = "";
  } catch (error) {
    result.textContent = error.message;
  } finally {
    text.readOnly = false;
    refresh.disabled = false;
    update();
    await check();
  }
};
const restart = document.querySelector("#restart-boards");
const restartResult = document.querySelector("#restart-result");
restart.onclick = async () => {
  restart.disabled = true;
  restartResult.textContent = "Reiniciando…";
  const failures = [];
  for (const [role, name] of [["mouse", "ratón"], ["keyboard", "teclado"]]) {
    try { await post("/api/input/" + role + "/restart", {}); } catch (error) { failures.push(name + ": " + error.message); }
  }
  restartResult.textContent = failures.length ? failures.join(" ") : "Placas reiniciadas. El enlace Bluetooth vuelve en unos segundos.";
  restart.disabled = false;
  setTimeout(check, 4000);
};
text.addEventListener("input", update);
refresh.onclick = check;
for (const input of [mouseX, mouseY]) input.addEventListener("input", update);
async function snapshot() {
  try {
    const shot = await post("/api/ui/call", { name: "screen_look", arguments: { source: { mode: "hdmi" }, save: false, max_side: 1280 } });
    picture.src = "data:" + shot._image.mime + ";base64," + shot._image.data;
    await picture.decode();
    picture.hidden = false;
    mouseResult.textContent = "Selecciona un punto en la imagen.";
    return true;
  } catch (error) {
    picture.hidden = true;
    mouseResult.textContent = error.message;
    return false;
  }
}
document.querySelector("#snapshot").onclick = snapshot;
const routines = mountMouseRoutines({
  call: (name, args) => post("/api/ui/call", { name: "input_macro_" + name, arguments: args }),
  snapshot, point: () => ({ x: mouseX.valueAsNumber / 100, y: mouseY.valueAsNumber / 100 })
});
picture.onclick = event => {
  const rect = picture.getBoundingClientRect();
  mouseX.value = (100 * (event.clientX - rect.left) / rect.width).toFixed(3);
  mouseY.value = (100 * (event.clientY - rect.top) / rect.height).toFixed(3);
  mouseResult.textContent = "Punto seleccionado.";
  routines.pointSelected();
  update();
};
async function controlMouse(action) {
  refresh.disabled = true;
  update();
  try {
    await post("/api/ui/call", { name: "mouse_" + action, arguments: { x: mouseX.valueAsNumber / 100, y: mouseY.valueAsNumber / 100 } });
    mouseResult.textContent = action === "click" ? "Clic enviado." : "Movimiento enviado.";
  } catch (error) {
    mouseResult.textContent = error.message;
  } finally {
    refresh.disabled = false;
    update();
    await check();
  }
}
move.onclick = () => controlMouse("move");
click.onclick = () => controlMouse("click");
