const text = document.querySelector("#text");
const send = document.querySelector("#send");
const refresh = document.querySelector("#refresh");
const state = document.querySelector("#state");
const result = document.querySelector("#result");
let paired = false;

function update() {
  send.disabled = !paired || !text.value || refresh.disabled;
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
check();
