(() => {
  interface Download {
    state?: string;
    total?: number;
    done?: number;
    error?: string;
  }
  interface PiperVoice {
    id: string;
    name: string;
    detail: string;
    installed: boolean;
    download?: Download;
    shared_with?: string[];
  }
  interface Voices {
    catalog: PiperVoice[];
    espeak: {id: string; name: string}[];
    presets: {id: string; name: string}[];
    engines: {piper: {available: boolean}; espeak: {available: boolean}};
  }
  type Choice = {engine: 'piper'; voice: string; preset: string} | {engine: 'espeak'; variant: string};
  const $ = <T extends HTMLElement = HTMLElement>(id: string) => document.getElementById(id) as T;
  const select = (id: string) => $<HTMLSelectElement>(id);
  let data: Voices | null = null, current = 'fr', connected = false, busy = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let uiEngine: string | null = null, waiting = false;       // Displayed engine may precede the selected engine; waiting for download.
  async function api<T>(path: string, body?: unknown): Promise<T> {
    const response = await fetch(path, body === undefined ? {} : {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || t("Operation failed."));
    return result;
  }
  const say = (text: LocalizedMessage) => { i18nText($('voice-status'), () => messageText(text)); };
  const option = (value: string, label: string) => Object.assign(document.createElement('option'), {value, textContent:label});
  const installed = (data: Voices) => data.catalog.filter(voice => voice.installed);
  function parse(id: string): Choice {
    const piper = /^piper:([a-z]+):([a-z]+)$/.exec(id || '');
    if (piper) return {engine:'piper', voice:piper[1], preset:piper[2]};
    return {engine:'espeak', variant:(id || 'fr').replace(/^espeak:/, '')};
  }
  function compose() {
    return select('voice-engine').value === 'piper'
      ? `piper:${select('voice-piper').value}:${select('voice-preset').value}` : 'espeak:' + select('voice-espeak').value;
  }
  const ICONS: Record<'download' | 'retry' | 'trash', string> = {
    download: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4v11m0 0-4-4m4 4 4-4M5 19h14"/></svg>',
    retry: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 12a8 8 0 1 1-2.4-5.7M20 4v5h-5"/></svg>',
    trash: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M10 11v6m4-6v6M6 7l1 12h10l1-12M9 7V4h6v3"/></svg>',
  };
  function iconButton(icon: keyof typeof ICONS, label: string, className = '') {
    const button = document.createElement('button');
    button.type = 'button'; button.className = 'btn btn-sm icon-btn ' + className;
    button.innerHTML = ICONS[icon]; button.title = label; button.setAttribute('aria-label', label);
    return button;
  }
  function row(voice: PiperVoice) {
    const item = document.createElement('li'), name = document.createElement('span'), action = document.createElement('span');
    item.className = 'voice-row';
    name.innerHTML = '<strong></strong> <small></small>';
    name.querySelector('strong')!.textContent = voice.name;
    name.querySelector('small')!.textContent = voice.detail;
    const d = voice.download || {};
    const downloading = !!data?.catalog.some(v => v.download?.state === 'downloading');
    if (d.state === 'downloading') {
      const bar = Object.assign(document.createElement('progress'), {max:d.total || 1, value:d.done || 0});
      bar.setAttribute('aria-label', t('Downloading {name}', {name:voice.name}));
      action.append(bar);
    } else if (voice.installed) {
      const label = document.createElement('span');
      i18nText(label, () => t("Installed "));
      const remove = iconButton('trash', t("Delete voice {p0}", {p0: voice.name}), 'btn-ghost');
      remove.disabled = downloading;
      remove.onclick = () => erase(voice);
      action.append(label, remove);
    } else {
      const button = iconButton(d.state === 'error' ? 'retry' : 'download',
        d.state === 'error' ? t('Retry downloading {name}', {name:voice.name}) : t('Download voice {name}', {name:voice.name}));
      button.disabled = downloading;
      button.onclick = () => install(voice.id);
      action.append(button);
      if (d.state === 'error') { const err = document.createElement('small'); err.textContent = ' ' + (d.error ?? ''); action.append(err); }
    }
    item.append(name, action);
    return item;
  }
  function render() {
    if (!data) return;
    const state = parse(current), hasPiper = data.engines.piper.available, voices = installed(data);
    const engine = uiEngine || (state.engine === 'piper' && hasPiper && voices.length ? 'piper' : 'espeak');
    select('voice-engine').querySelector<HTMLOptionElement>('[value=piper]')!.disabled = !hasPiper;
    select('voice-engine').querySelector<HTMLOptionElement>('[value=espeak]')!.disabled = !data.engines.espeak.available;
    select('voice-engine').value = engine;
    select('voice-espeak').replaceChildren(...data.espeak.map(v => option(v.id.replace('espeak:', ''), v.name)));
    select('voice-espeak').value = state.engine === 'espeak' ? state.variant : 'fr';
    const chosen = select('voice-piper').value, chosenPreset = select('voice-preset').value;
    select('voice-piper').replaceChildren(...voices.map(v => option(v.id, `${v.name} · ${v.detail}`)));
    select('voice-preset').replaceChildren(...data.presets.map(p => option(p.id, p.name)));
    if (state.engine === 'piper') { select('voice-piper').value = state.voice; select('voice-preset').value = state.preset; }
    else if (chosen && voices.some(v => v.id === chosen)) { select('voice-piper').value = chosen; select('voice-preset').value = chosenPreset; }
    $('voice-espeak-field').hidden = engine !== 'espeak';
    $('voice-piper-fields').hidden = engine !== 'piper' || !voices.length;
    $('voice-piper-empty').hidden = engine !== 'piper' || voices.length > 0;
    $('voice-download').hidden = engine !== 'piper';
    i18nText($('voice-engine-status'), () => (data!.engines.espeak.available ? t("eSpeak NG: available. ") : t("eSpeak NG: not installed on this computer. "))
      + (!hasPiper ? t("Piper: optional, not installed (uv sync --extra piper).")
        : voices.length ? t("Piper: available.") : t("Piper: available, no voices downloaded.")));
    $<HTMLButtonElement>('voice-test').disabled = !connected || busy;
    $('voice-catalog').replaceChildren(...data.catalog.map(row));
  }
  async function refresh() {
    try {
      const voices = data = await api<Voices>('/api/voices');
      const status = await api<Status>('/api/status');
      current = status.voice_variant || current;
      connected = status.phase === 'connected';
      const downloading = voices.catalog.some(v => v.download?.state === 'downloading');
      if (waiting && !downloading) {          // A download finished: adopt the voice if Piper is selected.
        waiting = false;
        if (uiEngine === 'piper' && parse(current).engine !== 'piper' && installed(voices).length) {
          render();
          select('voice-piper').value = installed(voices)[0].id;
          return choose();
        }
      }
      render();
      clearTimeout(timer);
      if (downloading) timer = setTimeout(refresh, 1000);
    } catch (error) { say((error as Error).message); }
  }
  async function install(id: string) {
    say(() => t("Download started…")); waiting = true;
    try { await api('/api/voices/install', {voice:id}); } catch (error) { say((error as Error).message); waiting = false; }
    refresh();
  }
  async function erase(voice: PiperVoice) {
    const shared = voice.shared_with?.length ? t(" It shares its model with {p0}, which will also be deleted.", {p0: voice.shared_with.join(', ')}) : '';
    if (!window.confirm(t("Delete voice {p0}?{shared} You can download it again.", {p0: voice.name, shared: shared}))) return;
    try { await api('/api/voices/delete', {voice:voice.id}); say(() => t("Voice deleted.")); }
    catch (error) { say((error as Error).message); }
    refresh();
  }
  async function choose(): Promise<void> {
    const id = compose();
    try { await api('/api/voices/select', {voice:id}); current = id; say(() => t("Voice saved.")); }
    catch (error) { say((error as Error).message); }
    refresh();
  }
  for (const id of ['voice-espeak', 'voice-piper', 'voice-preset']) select(id).onchange = choose;
  select('voice-engine').onchange = () => {
    uiEngine = select('voice-engine').value;
    if (!data) return;                                                       // List not loaded yet.
    if (uiEngine === 'piper' && !installed(data).length) return render();    // Nothing to choose before downloading.
    choose();
  };
  $<HTMLButtonElement>('voice-test').onclick = async () => {
    busy = true; $<HTMLButtonElement>('voice-test').disabled = true; say(() => t("{p0} is preparing his voice…", {p0: robotName()}));
    try { await api('/api/command/speech', {text:t("Hello! I'm {p0}. Would you like to play with me?", {p0: robotName()})}); say(''); }
    catch (error) { say((error as Error).message); }
    busy = false; refresh();
  };
  document.querySelectorAll('[data-settings-tab=voice]').forEach(tab => tab.addEventListener('click', refresh));
  onLanguageChange(() => { render(); void refresh(); });
  refresh();
})();
