import { mountInputControls } from "/keyboard-controls.js";
import { mountMouseRoutines } from "/mouse-routines.js";

const text = document.querySelector("#text");
const send = document.querySelector("#send");
const keys = document.querySelector("#keys");
const sendKeys = document.querySelector("#send-keys");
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
const query = document.querySelector("#browser-query");
const slot = document.querySelector("#browser-slot");
const draft = document.querySelector("#browser-draft");
const search = document.querySelector("#browser-search");
const feedback = document.querySelector("#search-status");
const preview = document.querySelector("#search-preview");
const follow = document.querySelector("#follow-input");
const detailStatus = document.querySelector("#native-status");
const detailButton = document.querySelector("#native-read");
let dimensions;

function detailRegion() {
  if (!dimensions || ![mouseX, mouseY].every(el => el.validity.valid && Number.isFinite(el.valueAsNumber))) return null;
  const [width, height] = dimensions;
  const w = Math.min(960, width), h = Math.min(480, height);
  const left = Math.round(mouseX.valueAsNumber * width / 100 - w / 2);
  const top = Math.round(mouseY.valueAsNumber * height / 100 - h / 2);
  return {x: Math.max(0, Math.min(left, width-w)), y: Math.max(0, Math.min(top, height-h)), w, h, unit:"px"};
}

async function renderDetail(reply) {
  const frame = document.querySelector("#native-frame");
  frame.hidden = true;
  if (!reply._image) {
    const sent = reply.completed ? "Acción enviada sin imagen de retorno." : "Acción sin confirmar.";
    throw new Error(sent + " Comprueba la pantalla antes de repetirla.");
  }
  const [x, y, w, h] = reply.region;
  dimensions = reply.picture;
  const image = document.querySelector("#native-image");
  image.src = "data:image/png;base64," + reply._image.data;
  await image.decode();
  frame.hidden = false;
  const selected = detailRegion() !== null;
  frame.scrollLeft = (selected ? mouseX.valueAsNumber * dimensions[0] / 100 - x : w / 2) - frame.clientWidth / 2;
  frame.scrollTop = (selected ? mouseY.valueAsNumber * dimensions[1] / 100 - y : h / 2) - frame.clientHeight / 2;
  detailStatus.textContent = w + " × " + h + " px" + (reply.elapsed_ms ? " · " + reply.elapsed_ms + " ms" : "");
}

detailButton.onclick = async () => {
  detailButton.disabled = true;
  document.querySelector("#native-frame").hidden = true;
  detailStatus.textContent = "Leyendo la pantalla…";
  try {
    await renderDetail(await post("/api/ui/call", {name:"copilot_inspect", arguments:{source:{mode:"hdmi"}, region:detailRegion()}}));
  } catch (error) {
    document.querySelector("#native-frame").hidden = true;
    detailStatus.textContent = error.message;
  } finally { detailButton.disabled = false; }
};

async function actAndRead(step) {
  if (detailButton.disabled) throw new Error("Espera a que termine la lectura de la pantalla.");
  detailButton.disabled = true;
  document.querySelector("#native-view").open = true;
  document.querySelector("#native-frame").hidden = true;
  detailStatus.textContent = "Esperando la imagen…";
  try {
    const reply = await post("/api/keyboard/act", {actions:[step], region:detailRegion()});
    await renderDetail(reply);
  } catch (error) {
    detailStatus.textContent = error.message;
    throw error;
  } finally { detailButton.disabled = false; }
}

function update() {
  draft.disabled = search.disabled = !paired || !query.value.trim() || !slot.validity.valid || refresh.disabled;
  send.disabled = !paired || !text.value || refresh.disabled;
  sendKeys.disabled = !paired || !keys.value.trim() || refresh.disabled;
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
    (status.usb_resets ? " · reinicios por falta de USB: " + status.usb_resets : "") +
    (status.fault ? " · último error: " + status.fault : "");
}

const check = mountInputControls(document.querySelector("#input-switches"), {
  onChange(role, status, error) {
    const ready = Boolean(status?.usb && status.enabled !== false && status.paired);
    const message = error || (status?.deaf ? "El puerto serie de la placa no responde. Baird la reinicia solo en unos segundos; Reconectar lo vuelve a pedir." :
      status?.stuck ? "La placa tiene corriente pero su USB no responde. Se reinicia sola en menos de un minuto. Si sigue así, desenchúfala y vuelve a enchufarla." :
      !status?.usb ? "Conecta la placa por USB al PC de Baird." :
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

query.oninput = slot.oninput = update;
draft.onclick = () => searchBrowser(false);
search.onclick = () => searchBrowser(true);
async function searchBrowser(submit) {
  const words = query.value.trim().replace(/ +/g, " ");
  if (!/^[a-zA-Z0-9áéíóúüñÁÉÍÓÚÜÑ ]+$/.test(words)) {
    feedback.textContent = "Escribe solo palabras o números separados por espacios.";
    return;
  }
  refresh.disabled = query.readOnly = slot.readOnly = true;
  preview.hidden = true;
  preview.removeAttribute("src");
  update();
  feedback.textContent = "Abriendo la pestaña y comprobando la pantalla…";
  try {
    const reply = await post("/api/keyboard/search", {
      query: words, submit, taskbar_slot: slot.value ? slot.valueAsNumber : null
    });
    const states = {
      window_unverified: "No se reconoció la ventana nueva. Comprueba la barra de tareas.",
      tab_unverified: "No se reconoció la barra vacía de una pestaña nueva. No se ha escrito nada.",
      draft_unverified: "No se pudo confirmar el texto. Comprueba la barra. No se ha pulsado Intro.",
      draft_ready: "Texto verificado. Se ha dejado escrito sin pulsar Intro.",
      page_unverified: "Se pulsó Intro. Comprueba si la página ha terminado de cargar antes de repetir.",
      page_visible: "La consulta aparece en la página."
    };
    const message = reply.interrupted ? "Acción interrumpida. Comprueba la pantalla antes de continuar." : states[reply.state];
    feedback.textContent = message + " · " + Math.max(...Object.values(reply.timings_ms), 0) + " ms";
    if (reply._image) {
      preview.src = "data:image/jpeg;base64," + reply._image.data;
      preview.hidden = false;
    }
  } catch (error) {
    feedback.textContent = error.message + " Comprueba la pantalla antes de repetir.";
  } finally {
    refresh.disabled = query.readOnly = slot.readOnly = false;
    update();
  }
}

send.onclick = async () => {
  refresh.disabled = true;
  text.readOnly = true;
  update();
  result.textContent = "Enviando…";
  try {
    if (follow.checked) {
      await actAndRead({action:"text", text:text.value});
      result.textContent = "Texto enviado. Comprueba el detalle.";
    } else {
      const reply = await post("/api/keyboard/text", { text: text.value });
      result.textContent = "Caracteres enviados al teclado: " + reply.sent + ".";
    }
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
sendKeys.onclick = async () => {
  refresh.disabled = true;
  keys.readOnly = true;
  update();
  result.textContent = "Enviando…";
  try {
    if (follow.checked) {
      await actAndRead({action:"keys", keys:keys.value});
      result.textContent = "Atajo enviado. Comprueba el detalle.";
    } else {
      const reply = await post("/api/keyboard/keys", { keys: keys.value });
      result.textContent = "Atajos pulsados: " + reply.keys.join(" ") + ".";
    }
  } catch (error) {
    result.textContent = error.message;
  } finally {
    keys.readOnly = false;
    refresh.disabled = false;
    update();
    await check();
  }
};
keys.addEventListener("input", update);
keys.addEventListener("keydown", event => { if (event.key === "Enter" && !sendKeys.disabled) sendKeys.click(); });
text.addEventListener("input", update);
refresh.onclick = check;
for (const input of [mouseX, mouseY]) input.addEventListener("input", update);
async function snapshot() {
  try {
    const shot = await post("/api/ui/call", { name: "screen_look", arguments: { source: { mode: "hdmi" }, save: false, max_side: 1280 } });
    dimensions = [shot.width, shot.height];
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
    const point = {x: mouseX.valueAsNumber / 100, y: mouseY.valueAsNumber / 100};
    if (follow.checked) await actAndRead({action, ...point});
    else await post("/api/ui/call", { name: "mouse_" + action, arguments: point });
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
