// Réglages, onglet Mémoire (docs/specs/memoire.md) : son nom, son journal de vie, derniers souvenirs, partage des noms
// avec l'assistant, effacement.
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
    if (!response.ok) throw new Error(result.error || 'La mémoire ne répond pas.');
    return result;
  }
  function when(iso: string) {
    const date = new Date(iso);
    return date.toLocaleDateString('fr-FR', {day:'numeric', month:'short'}) + ', ' + date.toLocaleTimeString('fr-FR', {hour:'2-digit', minute:'2-digit'});
  }
  /** Ce qui précise un souvenir : la personne, le cube, le score ou la durée. */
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
    $('memory-status').textContent = next.message || (!open ? `Relie ${who} pour retrouver ses souvenirs.`
      : next.state === 'memory' ? 'Mémoire de cette session seulement : rien n’est gardé sur le disque.'
      : `Les souvenirs de ${who} restent sur cet ordinateur.`);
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
    const activities: Record<string, string> = {feu_vert:'Feu vert', cache_cache:'Cache-cache',
      reveille_moi:'Réveille-moi', suite_couleurs:'Suite de couleurs', memoire_cubes:'Mémoire', visite:'Visite',
      apprentissage:'Apprentissage', sommeil:'Sommeil', jeu:'Partie'};
    const outcomes: Record<string, string> = {won:`${who} a gagné`, lost:`${who} a perdu`, shared:'Partie partagée · résultat non renseigné'};
    const episodes = open ? next.episodes ?? [] : [];
    $('memory-episodes').replaceChildren(...episodes.slice().reverse().map(e => {
      const item = document.createElement('li'), label = document.createElement('span'), info = document.createElement('small');
      const people = e.participants.map(p => p.replace(/^personne:(\d+)$/, 'personne $1').replace(/^personne:/, '')).join(', ');
      label.textContent = (e.activities.map(a => activities[a] || a).join(', ') || activities[e.kind] || e.kind)
        + (people ? ' · avec ' + people : '')
        + (e.kind === 'jeu' ? ' · ' + (outcomes[e.outcome ?? ''] || 'Résultat non renseigné') : '')
        + (e.feeling ? ' · Impression : ' + e.feeling.label : '');
      info.textContent = when(e.started_at) + (e.ended_at !== e.started_at ? ' → ' + when(e.ended_at) : '')
        + (!e.complete ? ' · Souvenirs incomplets' : '');
      item.append(label, info); return item;
    }));
    $('memory-episodes').hidden = !episodes.length;
    $('memory-episodes-empty').hidden = !!episodes.length;
    // Never present a reflection as an observation.
    const reflections = open ? (next.reflections ?? []).filter(r => r.nature === 'interprétation') : [];
    $('memory-reflections').replaceChildren(...reflections.slice().sort((a, b) => b.day.localeCompare(a.day)).map(r => {
      const item = document.createElement('li'), label = document.createElement('span'), info = document.createElement('small');
      label.textContent = named(r.text);
      info.textContent = new Date(r.day + 'T00:00:00Z').toLocaleDateString('fr-FR', {timeZone:'UTC', day:'numeric', month:'long', year:'numeric'})
        + ' · Interprétation';
      item.append(label, info); return item;
    }));
    $('memory-reflections').hidden = !reflections.length;
    $('memory-reflections-empty').hidden = !!reflections.length;
    const life = next.vie, name = $<HTMLInputElement>('memory-name');
    $('memory-born').textContent = !open ? `Connecte ${robotName()} pour lui donner un nom.`
      : life?.naissance_a ? `${life.nom || 'Cozmo'} est né le ${new Date(life.naissance_a).toLocaleDateString('fr-FR', {day:'numeric', month:'long', year:'numeric'})}.`
      : 'Pas encore né : sa naissance se joue automatiquement après la première connexion et le réveil.';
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
  async function act(path: string, body: unknown, done: string, status = 'memory-erase-status') {
    busy = true; if (view) render(view);
    try { render(await api(path, body)); $(status).textContent = done; }
    catch (error) { $(status).textContent = (error as Error).message; }
    finally { busy = false; if (view) render(view); }
  }
  $<HTMLInputElement>('memory-holidays').onchange = () => {
    const enabled = $<HTMLInputElement>('memory-holidays').checked;
    return act('/api/memory/holidays', {enabled}, enabled ? 'Vacances activées : le temps est en pause.' : 'Bon retour ! Le temps reprend tranquillement.', 'memory-holidays-status');
  };
  $<HTMLInputElement>('memory-share-names').onchange = () => {
    const shared = $<HTMLInputElement>('memory-share-names').checked;
    act('/api/memory/sharing', {noms: shared}, shared ? 'L’assistant verra les noms des personnes.' : 'L’assistant ne verra plus les noms : personne 1, personne 2…');
  };
  $<HTMLInputElement>('memory-before').oninput = () => { if (view) render(view); };
  $<HTMLInputElement>('memory-name').oninput = () => { nameEdited = true; };
  button('memory-name-save').onclick = async () => {
    const name = $<HTMLInputElement>('memory-name').value.trim();
    nameEdited = false;
    await act('/api/memory/name', {nom: name}, name ? `Il s’appelle maintenant ${name}.` : `Il n’a plus de nom : il redevient ${robotName()}.`,
      'memory-name-status');
  };
  button('memory-erase-person').onclick = () => {
    const person = $<HTMLSelectElement>('memory-person'), name = person.selectedOptions[0]?.textContent ?? '';
    if (!person.value || !confirm(`Effacer tout ce que ${robotName()} sait de ${name} ? Son visage enregistré reste.`)) return;
    act('/api/memory/erase', {portee:'personne', sujet:person.value}, `${robotName()} a oublié ${name}.`);
  };
  button('memory-erase-before').onclick = () => {
    const day = $<HTMLInputElement>('memory-before').value;
    if (!day || !confirm(`Effacer les souvenirs d’avant le ${new Date(day + 'T00:00').toLocaleDateString('fr-FR')} ?`)) return;
    act('/api/memory/erase', {portee:'avant', avant:day}, 'Souvenirs plus anciens effacés.');
  };
  button('memory-erase-all').onclick = () => {
    if (!confirm(`Effacer toute la mémoire de ce robot ? Souvenirs, humeurs et vie : à la prochaine connexion, ${robotName()} repartira de sa naissance.`)) return;
    act('/api/memory/erase', {portee:'tout'}, 'Mémoire effacée.');
  };
  window.memoryJournal = {refresh};
  // Lue à l'ouverture de l'onglet, puis toutes les 5 s tant qu'il est affiché.
  document.querySelectorAll<HTMLElement>('[data-settings-tab]').forEach(tab => tab.addEventListener('click', () => {
    if (tab.dataset.settingsTab === 'memory') refresh();
  }));
  setInterval(() => { if ((!panel.hidden || !journal.hidden) && !document.hidden) refresh(); }, 5000);
  if (!panel.hidden || !journal.hidden) refresh();
})();
