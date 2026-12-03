export function mountMouseRoutines({ call, snapshot, point }) {
  const el = id => document.getElementById(id);
  const saved = el("routine-saved"), name = el("routine-name"), interval = el("routine-interval");
  const list = el("routine-steps"), points = el("points"), teach = el("teach");
  const message = el("routine-message"), state = el("routine-state");
  let routines = [], steps = [], active = false, teaching = false, busy = false, revision = 0;

  function draft() {
    return { name: name.value.trim(), interval_s: interval.valueAsNumber, steps };
  }
  function controls() {
    const data = draft();
    const valid = data.name && data.interval_s > 0 && steps.length &&
      steps.every(step => Number.isFinite(step.delay_s) && step.delay_s >= 0 &&
        (step.action !== "text" || step.text.length > 0));
    const original = routines.find(item => item.name === data.name);
    const matches = original && original.interval_s === data.interval_s && original.steps.length === steps.length &&
      steps.every((step, i) => Object.keys(step).every(key => step[key] === original.steps[i][key]));
    el("routine-save").disabled = busy || !valid || matches;
    el("routine-start").disabled = el("routine-once").disabled = busy || active || !matches;
    el("routine-stop").disabled = busy || !active;
  }
  function button(caption, click) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "btn small ghost";
    b.textContent = caption;
    b.onclick = click;
    return b;
  }
  function textField(row, step) {
    const label = document.createElement("label"), input = document.createElement("input");
    label.textContent = "Texto ";
    input.type = "text";
    input.maxLength = 240;
    input.value = step.text;
    input.oninput = () => { step.text = input.value; controls(); };
    label.append(input);
    row.append(label);
  }
  function mouseFields(row, step, i) {
    const marker = document.createElement("span");
    marker.textContent = i + 1;
    marker.style.left = (step.x * 100) + "%";
    marker.style.top = (step.y * 100) + "%";
    points.append(marker);
    const action = document.createElement("select");
    action.setAttribute("aria-label", "Acción del paso " + (i + 1));
    action.add(new Option("Hacer clic", "click"));
    action.add(new Option("Mover puntero", "move"));
    action.value = step.action;
    action.onchange = () => { step.action = action.value; controls(); };
    row.append(action, (100 * step.x).toFixed(1) + "%, " + (100 * step.y).toFixed(1) + "% ");
  }
  function renderSteps() {
    list.replaceChildren();
    points.replaceChildren();
    steps.forEach((step, i) => {
      const row = document.createElement("li");
      if (step.action === "text") textField(row, step);
      else mouseFields(row, step, i);
      const label = document.createElement("label"), delay = document.createElement("input");
      delay.type = "number";
      delay.min = "0";
      delay.step = "any";
      delay.value = step.delay_s;
      delay.oninput = () => { step.delay_s = delay.valueAsNumber; controls(); };
      label.append("Esperar ", delay, " s antes");
      const earlier = button("Subir", () => {
        [steps[i - 1], steps[i]] = [steps[i], steps[i - 1]];
        renderSteps();
      });
      earlier.disabled = i === 0;
      earlier.setAttribute("aria-label", "Subir paso " + (i + 1));
      const remove = button("Quitar", () => { steps.splice(i, 1); renderSteps(); });
      remove.setAttribute("aria-label", "Quitar paso " + (i + 1));
      row.append(label, earlier, remove);
      list.append(row);
    });
    controls();
  }
  function setTeaching(enabled) {
    teaching = enabled;
    teach.setAttribute("aria-pressed", String(enabled));
    teach.textContent = enabled ? "Terminar de enseñar" : "Enseñar puntos";
    el("teach-hint").hidden = !enabled;
  }
  teach.onclick = async () => {
    if (teaching) return setTeaching(false);
    teach.disabled = true;
    const ready = await snapshot();
    teach.disabled = false;
    setTeaching(ready);
    if (ready) el("picture").scrollIntoView({ block: "nearest" });
  };
  function addPoint() {
    steps.push({ ...point(), action: "click", delay_s: 0 });
    message.textContent = "Paso " + steps.length + " añadido.";
    renderSteps();
  }
  el("add-point").onclick = addPoint;
  el("add-text").onclick = () => {
    steps.push({ action: "text", text: "", delay_s: 0 });
    renderSteps();
    list.lastElementChild.querySelector("input").focus();
  };
  saved.onchange = () => {
    const item = routines.find(item => item.name === saved.value);
    name.value = item?.name || "";
    interval.value = item?.interval_s ?? 10;
    steps = (item?.steps || []).map(step => ({ ...step }));
    setTeaching(false);
    message.textContent = "";
    renderSteps();
  };
  name.oninput = interval.oninput = controls;

  function sync(reply) {
    const previous = saved.value;
    routines = reply.routines;
    if (routines.length !== saved.options.length - 1 ||
        routines.some((item, i) => item.name !== saved.options[i + 1]?.value)) {
      saved.replaceChildren(new Option("Nueva secuencia", ""));
      for (const item of routines) saved.add(new Option(item.name, item.name));
      saved.value = previous;
    }
    const run = reply.run;
    active = ["running", "stopping"].includes(run.state);
    const labels = { running: "En marcha", stopping: "Deteniendo", completed: "Completada", stopped: "Detenida", error: "Interrumpida" };
    state.textContent = run.name ? run.name + " · " + labels[run.state] + " · paso " + run.step + " · vueltas completas: " + run.cycles +
      (run.error ? " · " + run.error : "") : "";
    controls();
  }
  async function command(op, args) {
    revision++;
    busy = true;
    controls();
    try {
      sync(await call(op, args));
      setTeaching(false);
      message.textContent = op === "save" ? "Secuencia guardada." : "";
      if (op === "save") saved.value = args.name;
    } catch (error) {
      message.textContent = error.message;
    } finally {
      busy = false;
      controls();
    }
  }
  el("routine-save").onclick = () => command("save", draft());
  el("routine-once").onclick = () => command("start", { name: name.value.trim(), repeat: false });
  el("routine-start").onclick = () => command("start", { name: name.value.trim(), repeat: true });
  el("routine-stop").onclick = () => command("stop", {});
  async function poll() {
    const seen = revision;
    if (!busy && !document.hidden) {
      try {
        const reply = await call("status", {});
        if (seen === revision) sync(reply);
      } catch (error) {
        if (seen === revision) state.textContent = error.message;
      }
    }
    window.setTimeout(poll, active ? 800 : 2500);
  }
  poll();
  return { pointSelected() { if (teaching) addPoint(); } };
}
