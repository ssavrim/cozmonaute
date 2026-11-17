(() => {
  const $ = id => document.getElementById(id);
  let data = null, current = 'fr', connected = false, timer = null, busy = false;
  async function api(path, body) {
    const response = await fetch(path, body === undefined ? {} : {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || 'Opération impossible.');
    return result;
  }
  const say = text => { $('voice-status').textContent = text || ''; };
  const option = (value, label) => Object.assign(document.createElement('option'), {value, textContent:label});
  const installed = data => data.catalog.filter(voice => voice.installed);
  function parse(id) {
    const piper = /^piper:([a-z]+):([a-z]+)$/.exec(id || '');
    if (piper) return {engine:'piper', voice:piper[1], preset:piper[2]};
    return {engine:'espeak', variant:(id || 'fr').replace(/^espeak:/, '')};
  }
  function compose() {
    return $('voice-engine').value === 'piper'
      ? `piper:${$('voice-piper').value}:${$('voice-preset').value}` : 'espeak:' + $('voice-espeak').value;
  }
  function fillStudio() {
    const select = $('voice-variant');
    if (!select || !data) return;
    select.replaceChildren(...data.espeak.map(v => option(v.id, 'eSpeak · ' + v.name)),
      ...installed(data).flatMap(voice => data.presets.map(p => option(`piper:${voice.id}:${p.id}`, `${voice.name} · ${p.name}`))));
    select.value = current;
  }
  function render() {
    if (!data) return;
    const state = parse(current), hasPiper = data.engines.piper.available, voices = installed(data);
    $('voice-engine').querySelector('[value=piper]').disabled = !hasPiper || !voices.length;
    $('voice-engine').querySelector('[value=espeak]').disabled = !data.engines.espeak.available;
    const engine = state.engine === 'piper' && hasPiper && voices.length ? 'piper' : 'espeak';
    if (document.activeElement !== $('voice-engine')) $('voice-engine').value = engine;
    $('voice-espeak').replaceChildren(...data.espeak.map(v => option(v.id.replace('espeak:', ''), v.name)));
    $('voice-espeak').value = state.engine === 'espeak' ? state.variant : 'fr';
    $('voice-piper').replaceChildren(...voices.map(v => option(v.id, `${v.name} · ${v.detail}`)));
    $('voice-preset').replaceChildren(...data.presets.map(p => option(p.id, p.name)));
    if (state.engine === 'piper') { $('voice-piper').value = state.voice; $('voice-preset').value = state.preset; }
    $('voice-espeak-field').hidden = $('voice-engine').value !== 'espeak';
    $('voice-piper-fields').hidden = $('voice-engine').value !== 'piper';
    $('voice-engine-status').textContent =
      (data.engines.espeak.available ? 'eSpeak NG : disponible. ' : 'eSpeak NG : non installé sur cet ordinateur. ')
      + (!hasPiper ? 'Piper : module absent, réinstalle Cozmonaute pour l’obtenir.'
        : voices.length ? 'Piper : disponible.' : 'Piper : disponible, aucune voix téléchargée.');
    $('voice-test').disabled = !connected || busy;
    $('voice-catalog').replaceChildren(...data.catalog.map(voice => {
      const row = document.createElement('li'), name = document.createElement('span'), action = document.createElement('span');
      row.className = 'voice-row';
      name.innerHTML = '<strong></strong> <small></small>';
      name.querySelector('strong').textContent = voice.name;
      name.querySelector('small').textContent = voice.detail;
      const d = voice.download || {};
      if (d.state === 'downloading') {
        const bar = Object.assign(document.createElement('progress'), {max:d.total || 1, value:d.done || 0});
        bar.setAttribute('aria-label', 'Téléchargement de ' + voice.name);
        action.append(bar);
      } else if (voice.installed) {
        action.textContent = 'Installée';
      } else {
        const button = Object.assign(document.createElement('button'), {type:'button', className:'btn btn-sm', textContent:d.state === 'error' ? 'Réessayer' : 'Télécharger'});
        button.disabled = data.catalog.some(v => v.download?.state === 'downloading');
        button.onclick = () => install(voice.id);
        action.append(button);
        if (d.state === 'error') { const err = document.createElement('small'); err.textContent = ' ' + d.error; action.append(err); }
      }
      row.append(name, action);
      return row;
    }));
    fillStudio();
  }
  async function refresh() {
    try {
      data = await api('/api/voices');
      const status = await api('/api/status');
      current = status.voice_variant || current;
      connected = status.phase === 'connected';
      render();
      const downloading = data.catalog.some(v => v.download?.state === 'downloading');
      clearTimeout(timer);
      if (downloading) timer = setTimeout(refresh, 1000);
    } catch (error) { say(error.message); }
  }
  async function install(id) {
    say('Téléchargement lancé…');
    try { await api('/api/voices/install', {voice:id}); } catch (error) { say(error.message); }
    refresh();
  }
  async function choose() {
    const id = compose();
    try { await api('/api/voices/select', {voice:id}); current = id; say('Voix enregistrée.'); }
    catch (error) { say(error.message); }
    refresh();
  }
  for (const id of ['voice-espeak', 'voice-piper', 'voice-preset']) $(id).onchange = choose;
  $('voice-engine').onchange = () => {
    if ($('voice-engine').value === 'piper' && !installed(data).length) return;
    $('voice-espeak-field').hidden = $('voice-engine').value !== 'espeak';
    $('voice-piper-fields').hidden = $('voice-engine').value !== 'piper';
    choose();
  };
  $('voice-test').onclick = async () => {
    busy = true; $('voice-test').disabled = true; say('Cozmo prépare sa voix…');
    try { await api('/api/command/speech', {text:'Coucou ! Je suis Cozmo. Tu veux jouer avec moi ?'}); say(''); }
    catch (error) { say(error.message); }
    busy = false; refresh();
  };
  document.querySelectorAll('[data-settings-tab=voice]').forEach(tab => tab.addEventListener('click', refresh));
  refresh();
})();
