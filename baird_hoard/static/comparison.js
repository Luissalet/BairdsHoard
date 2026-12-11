'use strict';

// The server owns the pin. Tabs and assistants share its lifetime and only keep pixels while comparing.
const comparisonState = (() => {
  const button = $('btn-compare');
  const dialog = $('comparison');
  const status = $('compare-status');
  const result = $('compare-result');
  const expected = $('compare-expected');
  const read = $('compare-text');
  let reference = null;
  let busy = false;

  function reset() {
    $('compare-before').removeAttribute('src');
    $('compare-after').removeAttribute('src');
    result.textContent = status.textContent = '';
    result.hidden = true;
  }
  function sync(state) {
    if (reference !== state.reference) {
      reference = state.reference;
      reset();
      expected.value = '';
      read.checked = false;
      if (dialog.open) dialog.close();
    }
    button.hidden = !state.enabled;
    button.textContent = reference ? 'Comparar' : 'Fijar vista';
    button.title = reference ? 'Ver qué ha cambiado desde la vista fijada' : 'Recordar esta imagen hasta que cambie la fuente';
  }
  function describe(out) {
    const age = Math.round(out.elapsed_s);
    status.textContent = out.changed
      ? `${out.percent.toLocaleString('es')} % de la imagen ha cambiado en ${age} s · ${out.count} zonas (se marcan hasta 12).`
      : `Sin cambios apreciables en ${age} s.`;
    const lines = [];
    const text = out.text;
    if (out.text_error) lines.push('No se pudo leer el texto. ' + out.text_error);
    if (text?.expected) {
      const match = text.visible ? (text.was_visible ? 'Sigue visible' : 'Ha aparecido') : 'No se ha leído';
      lines.push(`${match} · «${text.expected}»`);
    }
    if (text) {
      for (const line of text.appeared) lines.push('+ ' + line);
      for (const line of text.disappeared) lines.push('− ' + line);
      if (!lines.length) lines.push('Sin cambios en el texto leído.');
    }
    result.textContent = lines.join('\n');
    result.hidden = !lines.length;
  }
  async function run(action) {
    if (busy) return;
    busy = true;
    button.dataset.busy = 'yes';
    button.disabled = true;
    const id = reference;
    const controls = [read, expected, $('compare-update'), $('compare-replace'), $('compare-forget')];
    controls.forEach(c => { c.disabled = true; });
    try {
      if (action === 'pin') {
        const pin = await api('/copilot/compare', {method: 'POST', body: {image: false}});
        sync(await api('/copilot/state'));
        if (reference === pin.reference) toast('Vista fijada. Pulsa Comparar cuando quieras comprobar los cambios.');
      } else if (action === 'forget') {
        await api('/copilot/forget', {method: 'POST', body: {reference: id}});
        sync(await api('/copilot/state'));
      } else {
        reset();
        if (!dialog.open) dialog.showModal();
        status.textContent = 'Comparando con la imagen actual…';
        $('compare-before').src = `/copilot/look/${encodeURIComponent(id)}.jpg`;
        const body = {reference: id, text: read.checked, expected: expected.value.trim()};
        const out = await api('/copilot/compare', {method: 'POST', body});
        if (!dialog.open || id !== reference) return;
        $('compare-after').src = 'data:image/jpeg;base64,' + out._image.data;
        describe(out);
      }
    } catch (err) {
      if (dialog.open) status.textContent = err.message;
      else fail(err);
      try { sync(await api('/copilot/state')); } catch { reset(); dialog.close(); }
    } finally {
      busy = false;
      delete button.dataset.busy;
      button.disabled = $('btn-shot').disabled;
      controls.forEach(c => { c.disabled = false; });
    }
  }
  button.onclick = () => run(reference ? 'compare' : 'pin');
  $('compare-update').onclick = () => run('compare');
  expected.onkeydown = e => { if (e.key === 'Enter') run('compare'); };
  $('compare-replace').onclick = () => run('pin');
  $('compare-forget').onclick = () => run('forget');
  $('compare-close').onclick = () => dialog.close();
  dialog.onclose = reset;
  return sync;
})();
