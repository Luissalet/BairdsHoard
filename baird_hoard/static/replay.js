'use strict';

// Review a saved clip independently of the live player and any copilot session.
function openReplay(item) {
  const dialog = $('replay');
  const player = $('replay-video');
  const list = $('replay-list');
  const question = $('replay-question');
  const title = $('guide-title');
  const link = $('guide-link');
  const selected = new Map();
  const times = () => [...selected.keys()].sort((a, b) => a - b);
  const steps = () => times().map(seconds => ({seconds, note: selected.get(seconds).querySelector('input').value.trim()}));
  let busy = false;
  let closed = false;

  function stamp(t) {
    const ms = Math.round(t * 1000);
    return `${Math.floor(ms / 60000)}:${((ms % 60000) / 1000).toFixed(3).padStart(6, '0')}`;
  }
  function note(text, error = false) {
    $('replay-status').textContent = text;
    $('replay-status').classList.toggle('error', error);
  }
  function update() {
    const ready = Number.isFinite(player.duration) && player.duration > 0;
    $('replay-count').textContent = `Instantes elegidos (${selected.size})`;
    $('replay-empty').hidden = selected.size > 0;
    $('guide-save').disabled = $('replay-send').disabled = busy || !selected.size;
    title.disabled = busy;
    $('replay-three').disabled = $('replay-mark').disabled = busy || !ready;
    $('replay-next').disabled = $('replay-back').disabled = !ready;
    question.disabled = busy;
    list.querySelectorAll('.danger, input').forEach(control => { control.disabled = busy; });
  }
  function lastTime() {
    return Math.max(0, Math.min(player.duration, item.duration || Infinity) - 0.001);
  }
  function jump(t) {
    if (!Number.isFinite(player.duration)) return;
    player.pause();
    player.currentTime = Math.max(0, Math.min(t, lastTime()));
  }
  function add(t, image) {
    const row = document.createElement('li');
    const go = document.createElement('button');
    go.className = 'btn jump';
    go.onclick = () => jump(t);
    const thumb = document.createElement('img');
    thumb.src = `data:${image.mime};base64,${image.data}`;
    thumb.alt = '';
    go.append(thumb, stamp(t));
    const remove = document.createElement('button');
    remove.className = 'btn small danger';
    remove.textContent = 'Quitar';
    remove.setAttribute('aria-label', `Quitar ${stamp(t)}`);
    remove.onclick = () => {
      selected.delete(t);
      row.remove();
      if (!selected.size) note('El vídeo se conserva en Recientes.');
      update();
    };
    const caption = document.createElement('input');
    caption.maxLength = 1000;
    caption.placeholder = 'Nota para este paso';
    caption.setAttribute('aria-label', `Nota de ${stamp(t)}`);
    row.append(go, remove, caption);
    selected.set(t, row);
    list.replaceChildren(...times().map(time => selected.get(time)));
    row.scrollIntoView({block: 'nearest'});
  }
  async function mark(points) {
    player.pause();
    busy = true;
    update();
    try {
      for (const point of points) {
        const t = Math.floor(Math.min(lastTime(), point) * 1000) / 1000;
        if (selected.has(t)) continue;
        if (selected.size >= 60) throw new Error('Puedes marcar hasta 60 instantes por borrador.');
        note(`Leyendo ${stamp(t)}…`);
        const frame = await callTool('media_look', {name: item.name, at_seconds: t, max_side: 320});
        if (closed) return;
        add(t, frame._image);
      }
      note('Las imágenes y sus notas irán en orden en la guía o en el borrador.');
    } catch (err) {
      if (!closed) note(err.message, true);
    } finally {
      busy = false;
      if (!closed) update();
    }
  }

  $('replay-name').textContent = item.name;
  title.value = '';
  link.hidden = true;
  link.removeAttribute('href');
  $('guide-save').onclick = async () => {
    busy = true;
    update();
    note('Guardando la guía en Recientes…');
    try {
      const guide = await callTool('media_guide', {name: item.name, title: title.value, steps: steps()});
      refreshList(true);
      if (closed) return;
      link.href = guide.url;
      link.hidden = false;
      note('Guía guardada. Puedes abrirla, imprimirla o buscar las notas en Recientes.');
    } catch (err) {
      if (!closed) note(err.message, true);
      else fail(err);
    } finally {
      busy = false;
      if (!closed) update();
    }
  };
  question.value = '';
  list.replaceChildren();
  const hits = $('replay-hits');
  hits.hidden = !item.moments?.length;
  hits.replaceChildren('Coincidencias');
  for (const hit of item.moments || []) {
    const button = document.createElement('button');
    button.className = 'btn small';
    button.textContent = stamp(hit.seconds);
    button.title = hit.snippet;
    button.setAttribute('aria-label', `Ir a ${stamp(hit.seconds)} · ${hit.snippet}`);
    button.onclick = () => jump(hit.seconds);
    hits.append(button);
  }
  $('replay-close').onclick = () => dialog.close();
  $('replay-back').onclick = () => jump(player.currentTime - 1);
  $('replay-next').onclick = () => jump(player.currentTime + 1);
  $('replay-mark').onclick = () => mark([player.currentTime]);
  $('replay-three').onclick = () => mark([0, player.duration / 2, lastTime()]);
  $('replay-send').onclick = async () => {
    busy = true;
    update();
    note('Preparando el borrador en Faustus…');
    try {
      const notes = steps().filter(p => p.note).map(p => `[${stamp(p.seconds)}] ${p.note}`);
      const message = [question.value.trim(), ...notes].filter(Boolean).join('\n');
      if (message.length > 4000) throw new Error('La pregunta y las notas superan 4000 caracteres. Acórtalas o guarda la guía completa.');
      const draft = await callTool('send_to_faustus', {name: item.name, moments: times(), message});
      if (!closed) dialog.close();
      showFaustusDraft(draft, 'Borrador con los instantes elegidos.');
    } catch (err) {
      busy = false;
      if (closed) { fail(err); return; }
      note(err.hint ? `${err.message} ${err.hint}` : err.message, true);
      update();
    }
  };
  dialog.onclose = () => {
    closed = true;
    player.pause();
    player.removeAttribute('src');
    player.load();
    list.replaceChildren();
    selected.clear();
    title.value = '';
    question.value = '';
  };
  player.ontimeupdate = () => { $('replay-time').textContent = stamp(player.currentTime); };
  player.onloadedmetadata = update;
  player.onerror = () => note('El navegador no ha podido reproducir este vídeo. Prueba con una copia ligera.', true);
  player.src = item.url;
  $('replay-time').textContent = stamp(0);
  note('El vídeo se conserva en Recientes.');
  update();
  dialog.showModal();
}
