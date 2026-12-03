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
}

async function post(path, body) {
  const response = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const reply = await response.json();
  if (!response.ok) throw new Error(reply.error || "Baird no responde.");
  return reply;
}

async function check() {
  refresh.disabled = true;
  update();
  try {
    const status = await post("/api/ui/call", { name: "keyboard_status" });
    paired = status.paired;
    state.textContent = !status.usb ? "Conecta la placa por USB al PC de Baird." :
      paired ? "Teclado conectado al equipo de destino." : "Placa USB lista. Esperando conexión Bluetooth.";
  } catch (error) {
    paired = false;
    state.textContent = error.message;
  }
  try {
    const status = await post("/api/ui/call", { name: "mouse_status" });
    mousePaired = status.paired;
    mouseState.textContent = !status.usb ? "Conecta la placa del ratón por USB." :
      mousePaired ? "Ratón conectado al equipo de destino." : "Placa USB lista. Empareja Bluetooth-Mouse B en el equipo de destino.";
  } catch (error) {
    mousePaired = false;
    mouseState.textContent = error.message;
  } finally {
    refresh.disabled = false;
    update();
  }
}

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
    await check();
  }
};
text.addEventListener("input", update);
refresh.onclick = check;
for (const input of [mouseX, mouseY]) input.addEventListener("input", update);
document.querySelector("#snapshot").onclick = async () => {
  try {
    const response = await fetch("/api/status");
    const status = await response.json();
    if (status.source?.mode !== "hdmi") throw new Error("Selecciona la capturadora HDMI en Baird.");
    picture.onload = () => { picture.hidden = false; mouseResult.textContent = "Selecciona un punto en la imagen."; };
    picture.onerror = () => { picture.hidden = true; mouseResult.textContent = "Imagen HDMI no disponible."; };
    picture.src = "/copilot/look.jpg?w=1280&t=" + Date.now();
  } catch (error) {
    picture.hidden = true;
    mouseResult.textContent = error.message;
  }
};
picture.onclick = event => {
  const rect = picture.getBoundingClientRect();
  mouseX.value = (100 * (event.clientX - rect.left) / rect.width).toFixed(3);
  mouseY.value = (100 * (event.clientY - rect.top) / rect.height).toFixed(3);
  mouseResult.textContent = "Punto seleccionado.";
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
    await check();
  }
}
move.onclick = () => controlMouse("move");
click.onclick = () => controlMouse("click");
check();
