// Settings, Memory tab: name, life journal, recent memories, name sharing and erasure.
(() => {
  interface Souvenir {
    date: string;
    type: string;
    libelle: string;
    sujet: string | null;
    personne: string | null;
    donnees: Record<string, unknown>;
  }
  interface Episode {
    kind: string; activities: string[]; participants: string[];
    started_at: string; ended_at: string; outcome: string | null;
    complete: boolean; feeling?: {label: string} | null;
  }
  interface Reflection { day: string; text: string; nature: string; complete: boolean; transient?: boolean; }
  interface MemoryView {
    state: string;
    robot?: string | null;
    message?: string | null;
    souvenirs: Souvenir[];
    episodes?: Episode[];
    reflections?: Reflection[];
    personnes: {sujet: string; nom: string}[];
    partage_noms: boolean;
    partage_possible: boolean;
    vie?: {naissance_a: string | null; nom: string | null} | null;
    rythme?: LifeRhythm | null;
    jalons?: {date: string; type: string; texte: string}[];
  }
  const $ = <T extends HTMLElement = HTMLElement>(id: string) => document.getElementById(id) as T;
  const button = (id: string) => $<HTMLButtonElement>(id);
  const panel = $('settings-panel-memory'), journal = $('view-journal');
  let view: MemoryView | null = null, busy = false, nameEdited = false;
  async function api(path: string, body?: unknown): Promise<MemoryView> {
    const response = await fetch(path, body === undefined ? {} : {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || t("Memory is not responding."));
    return result;
  }
  function when(iso: string) {
    const date = new Date(iso);
    return date.toLocaleDateString(uiLanguage, {day:'numeric', month:'short'}) + ', ' + date.toLocaleTimeString(uiLanguage, {hour:'2-digit', minute:'2-digit'});
  }
  /** Details of a memory: person, cube, score or duration. */
  function detail(s: Souvenir) {
    const d = s.donnees || {}, parts: string[] = [];
    if (s.personne) parts.push(s.personne);
    else if (s.sujet && /^cube\d$/.test(s.sujet)) parts.push('cube ' + s.sujet.slice(4));
    if (typeof d.score === 'number' && typeof d.manches === 'number') parts.push(`${d.score}/${d.manches}`);
    if (typeof d.duree_s === 'number') parts.push(d.duree_s < 90 ? `${d.duree_s} s` : `${Math.round(d.duree_s / 60)} min`);
    return parts.join(' · ');
  }
  function render(next: MemoryView) {
    view = next;
    const who = next.vie?.nom || 'Cozmo';
    const named = (text: string) => text.replace(/\bCozmo\b/g, () => who);
    const open = next.state === 'open' || next.state === 'memory';
    i18nText($('memory-status'), () => next.message || (!open ? t("Connect {who} to find his memories.", {who: who})
      : next.state === 'memory' ? t("Memory for this session only: nothing is saved to disk.")
      : t("{who}'s memories stay on this computer.", {who: who})));
    $('journal-status').textContent = $('memory-status').textContent;
    const list = $('memory-list');
    list.replaceChildren(...next.souvenirs.map(s => {
      const item = document.createElement('li'), label = document.createElement('span'), info = document.createElement('small');
      const extra = detail(s);
      label.textContent = named(s.libelle.charAt(0).toUpperCase() + s.libelle.slice(1) + (extra ? ' · ' + extra : ''));
      info.textContent = when(s.date);
      item.append(label, info);
      return item;
    }));
    list.hidden = !next.souvenirs.length;
    const activities: Record<string, string> = {feu_vert:t("Green Light"), cache_cache:t("Hide and Seek"),
      reveille_moi:t("Wake Me Up"), suite_couleurs:t("Color Sequence"), memoire_cubes:t("Memory"), visite:t("Visit"),
      apprentissage:t("Learning"), sommeil:t("Sleep"), jeu:t("Game")};
    const outcomes: Record<string, string> = {won:t("{who} won", {who: who}), lost:t("{who} lost", {who: who}), shared:t("Shared game · outcome unknown")};
    const episodes = open ? next.episodes ?? [] : [];
    $('memory-episodes').replaceChildren(...episodes.slice().reverse().map(e => {
      const item = document.createElement('li'), label = document.createElement('span'), info = document.createElement('small');
      const people = e.participants.map(p => p.replace(/^personne:(\d+)$/, (_match, number: string) => t('person {number}', {number})).replace(/^personne:/, '')).join(', ');
      i18nText(label, () => (e.activities.map(a => activities[a] || a).join(', ') || activities[e.kind] || e.kind)
        + (people ? t(" · with ") + people : '')
        + (e.kind === 'jeu' ? ' · ' + (outcomes[e.outcome ?? ''] || t("Outcome unknown")) : '')
        + (e.feeling ? t(" · Impression: ") + e.feeling.label : ''));
      i18nText(info, () => when(e.started_at) + (e.ended_at !== e.started_at ? ' → ' + when(e.ended_at) : '')
        + (!e.complete ? t(" · Incomplete memories") : ''));
      item.append(label, info); return item;
    }));
    $('memory-episodes').hidden = !episodes.length;
    $('memory-episodes-empty').hidden = !!episodes.length;
    // Never present a reflection as an observation.
    const reflections = open ? (next.reflections ?? []).filter(r => r.nature === 'interprétation') : [];
    $('memory-reflections').replaceChildren(...reflections.slice().sort((a, b) => b.day.localeCompare(a.day)).map(r => {
      const item = document.createElement('li'), label = document.createElement('span'), info = document.createElement('small');
      label.textContent = named(r.text);
      i18nText(info, () => new Date(r.day + 'T00:00:00Z').toLocaleDateString(uiLanguage, {timeZone:'UTC', day:'numeric', month:'long', year:'numeric'})
        + t(" · Interpretation"));
      item.append(label, info); return item;
    }));
    $('memory-reflections').hidden = !reflections.length;
    $('memory-reflections-empty').hidden = !!reflections.length;
    const life = next.vie, name = $<HTMLInputElement>('memory-name');
    i18nText($('memory-born'), () => !open ? t("Connect {p0} to give him a name.", {p0: robotName()})
      : life?.naissance_a ? t("{p0} was born on {p1}.", {p0: life.nom || 'Cozmo', p1: new Date(life.naissance_a).toLocaleDateString(uiLanguage, {day:'numeric', month:'long', year:'numeric'})})
      : t("Not born yet: his birth plays automatically after the first connection and wake-up."));
    if (document.activeElement !== name && !nameEdited) name.value = life?.nom ?? '';
    name.disabled = busy || !open;
    button('memory-name-save').disabled = busy || !open;
    const milestones = next.jalons ?? [];
    $('memory-milestones').replaceChildren(...milestones.map(j => {
      const item = document.createElement('li'), label = document.createElement('span'), info = document.createElement('small');
      label.textContent = named(j.texte);
      info.textContent = when(j.date);
      item.append(label, info);
      return item;
    }));
    $('memory-milestones').hidden = !milestones.length;
    $('memory-milestones-empty').hidden = !!milestones.length;
    const holidays = $<HTMLInputElement>('memory-holidays');
    holidays.checked = next.rythme?.vacances ?? false;
    holidays.disabled = busy || !open || !next.rythme;
    const share = $<HTMLInputElement>('memory-share-names');
    share.checked = next.partage_noms;
    share.disabled = busy || !next.partage_possible;
    const person = $<HTMLSelectElement>('memory-person'), chosen = person.value;
    person.replaceChildren(...next.personnes.map(p => {
      const option = document.createElement('option');
      option.value = p.sujet; option.textContent = p.nom;
      return option;
    }));
    if (next.personnes.some(p => p.sujet === chosen)) person.value = chosen;
    person.disabled = busy || !open || !next.personnes.length;
    button('memory-erase-person').disabled = person.disabled;
    $<HTMLInputElement>('memory-before').disabled = busy || !open;
    button('memory-erase-before').disabled = busy || !open || !$<HTMLInputElement>('memory-before').value;
    button('memory-erase-all').disabled = busy || !open;
  }
  async function refresh() {
    if (busy) return;
    try { render(await api('/api/memory')); }
    catch (error) { $('journal-status').textContent = $('memory-status').textContent = (error as Error).message; }
  }
  async function act(path: string, body: unknown, done: LocalizedMessage, status = 'memory-erase-status') {
    busy = true; if (view) render(view);
    try { render(await api(path, body)); i18nText($(status), () => messageText(done)); }
    catch (error) { $(status).textContent = (error as Error).message; }
    finally { busy = false; if (view) render(view); }
  }
  $<HTMLInputElement>('memory-holidays').onchange = () => {
    const enabled = $<HTMLInputElement>('memory-holidays').checked;
    return act('/api/memory/holidays', {enabled}, () => enabled ? t("Holidays enabled: time is paused.") : t("Welcome back! Time gently resumes."), 'memory-holidays-status');
  };
  $<HTMLInputElement>('memory-share-names').onchange = () => {
    const shared = $<HTMLInputElement>('memory-share-names').checked;
    act('/api/memory/sharing', {noms: shared}, () => shared ? t("The assistant will see people's names.") : t("The assistant will no longer see names: person 1, person 2…"));
  };
  $<HTMLInputElement>('memory-before').oninput = () => { if (view) render(view); };
  $<HTMLInputElement>('memory-name').oninput = () => { nameEdited = true; };
  button('memory-name-save').onclick = async () => {
    const name = $<HTMLInputElement>('memory-name').value.trim();
    nameEdited = false;
    await act('/api/memory/name', {nom: name}, () => name ? t("His name is now {name}.", {name: name}) : t("He no longer has a name: he's {p0} again.", {p0: robotName()}),
      'memory-name-status');
  };
  button('memory-erase-person').onclick = () => {
    const person = $<HTMLSelectElement>('memory-person'), name = person.selectedOptions[0]?.textContent ?? '';
    if (!person.value || !confirm(t("Delete everything {p0} knows about {name}? Their saved face remains.", {p0: robotName(), name: name}))) return;
    act('/api/memory/erase', {portee:'personne', sujet:person.value}, () => t("{p0} has forgotten {name}.", {p0: robotName(), name: name}));
  };
  button('memory-erase-before').onclick = () => {
    const day = $<HTMLInputElement>('memory-before').value;
    if (!day || !confirm(t("Delete memories from before {p0}?", {p0: new Date(day + 'T00:00').toLocaleDateString(uiLanguage)}))) return;
    act('/api/memory/erase', {portee:'avant', avant:day}, () => t("Older memories deleted."));
  };
  button('memory-erase-all').onclick = () => {
    if (!confirm(t("Delete all this robot's memory? Memories, moods and life: at the next connection, {p0} will start again from his birth.", {p0: robotName()}))) return;
    act('/api/memory/erase', {portee:'tout'}, () => t("Memory deleted."));
  };
  onLanguageChange(() => { if (view) render(view); void refresh(); });
  window.memoryJournal = {refresh};
  // Read when opening the tab, then every 5 s while visible.
  document.querySelectorAll<HTMLElement>('[data-settings-tab]').forEach(tab => tab.addEventListener('click', () => {
    if (tab.dataset.settingsTab === 'memory') refresh();
  }));
  setInterval(() => { if ((!panel.hidden || !journal.hidden) && !document.hidden) refresh(); }, 5000);
  if (!panel.hidden || !journal.hidden) refresh();
})();
