// Banc de mesure des cubes (vue Cubes, mode avancé) : essais par geste, messages radio comptés en direct, export de la
// séance. Protocole : docs/specs/protocoles-evaluation.md, « Banc des cubes ».
(() => {
  interface BenchTrial {
    numero: number;
    geste: string;
    libelle: string;
    personne: string;
    note: string;
    duree_s: number;
    fin: string | null;
    flux_accel: boolean;
    comptes: Record<string, number>;
    debits: Record<string, number | null>;
    ignores: number;
    accel_max: number | null;
    mouvement_max: number | null;
    changements_face: number;
    faces: (string | null)[];
    tapes: number;
    rejete?: boolean;
    restant_s?: number;
  }
  interface BenchView {
    enregistrement: boolean;
    pret: boolean;
    gestes: {id: string; libelle: string}[];
    essai: BenchTrial | null;
    message: string | null;
    seance: {id: string; fichier: string | null; total_essais: number; par_geste: Record<string, number>;
             comptes: Record<string, number>; pleine: boolean; essais: BenchTrial[]};
  }
  const SIGNALS: [string, string][] = [
    ['ObjectMoved', 'Bougé'], ['ObjectStoppedMoving', 'Arrêté'], ['ObjectUpAxisChanged', 'Face vers le haut'],
    ['ObjectAccel', 'Accéléromètre brut'], ['ObjectTapped', 'Tapé'], ['ObjectTapFiltered', 'Tapé (filtré)'],
    ['ObjectConnectionState', 'Connexion du cube'],
  ];
  const ENDS: Record<string, string> = {arret: 'arrêté par le bouton Arrêt', deconnexion: 'robot déconnecté',
                                        duree_max: 'durée maximale atteinte'};
  const $ = <T extends HTMLElement = HTMLElement>(id: string) => document.getElementById(id) as T;
  const button = (id: string) => $<HTMLButtonElement>(id);
  const section = $('cube-bench');
  let view: BenchView | null = null, busy = false, notice = '', noticeUntil = 0;
  const number = (value: number | null | undefined, digits = 1) =>
    value === null || value === undefined ? '—' : value.toLocaleString('fr-FR', {maximumFractionDigits: digits});

  async function api(path: string, body?: unknown): Promise<any> {
    const response = await fetch(path, body === undefined ? {} : {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || 'Le banc ne répond pas.');
    return result;
  }
  function summary(t: BenchTrial) {
    const c = t.comptes, parts = [`${number(t.duree_s)} s`, `bougé ${c.ObjectMoved}`, `arrêté ${c.ObjectStoppedMoving}`,
      `faces ${t.changements_face}${t.faces.length ? ' (' + t.faces.join(', ') + ')' : ''}`, `tapes ${t.tapes}`];
    if (t.flux_accel) parts.push(`accéléromètre ${c.ObjectAccel} (max ${number(t.accel_max, 2)})`);
    if (t.mouvement_max !== null) parts.push(`accélération de « bougé » max ${number(t.mouvement_max, 2)}`);
    if (t.ignores) parts.push(`${t.ignores} messages au-delà de la limite, comptés sans être gardés`);
    return parts.join(' · ');
  }
  function render(next: BenchView) {
    view = next;
    const select = $<HTMLSelectElement>('bench-gesture'), chosen = select.value;
    if (select.options.length !== next.gestes.length) {
      select.replaceChildren(...next.gestes.map(g => {
        const option = document.createElement('option'); option.value = g.id; option.textContent = g.libelle; return option;
      }));
      if (chosen) select.value = chosen;
    }
    const recording = next.enregistrement, trial = next.essai, session = next.seance, online = next.pret;
    for (const id of ['bench-gesture', 'bench-person', 'bench-note', 'bench-accel']) $<HTMLInputElement>(id).disabled = busy || recording;
    button('bench-start').disabled = busy || recording || !online || session.pleine;
    button('bench-stop').disabled = busy || !recording;
    button('bench-start').hidden = recording;
    button('bench-stop').hidden = !recording;
    if (recording && trial && document.activeElement !== select) select.value = trial.geste;
    button('bench-export').disabled = busy || !session.total_essais;
    button('bench-reject').disabled = busy || recording || !session.essais.some(t => !t.rejete);
    button('bench-new').disabled = busy || recording || !session.total_essais;
    let status = (Date.now() < noticeUntil ? notice : '') || next.message || '';
    if (recording && trial) {
      status = `Essai ${trial.numero} en cours : ${trial.libelle}, ${number(trial.duree_s)} s. Fais le geste, puis arrête.`;
    } else if (!status) {
      status = !online ? 'Connecte Cozmo et un cube pour mesurer.'
        : session.pleine ? 'Séance pleine : exporte-la puis commence une nouvelle séance.'
        : 'Prêt : choisis le geste, démarre, attends une seconde, fais le geste, attends une seconde, puis arrête.';
    }
    $('bench-status').textContent = status;
    $('bench-counts').replaceChildren(...SIGNALS.map(([kind, label]) => {
      const row = document.createElement('tr'), name = document.createElement('th');
      name.scope = 'row'; name.textContent = label; name.title = kind;
      const cells = [trial ? String(trial.comptes[kind]) : '—', trial ? `${number(trial.debits[kind])} /s` : '—',
                     String(session.comptes[kind] + (trial ? trial.comptes[kind] : 0))];
      row.append(name, ...cells.map(text => { const cell = document.createElement('td'); cell.textContent = text; return cell; }));
      return row;
    }));
    const counts = Object.entries(session.par_geste).map(([id, n]) =>
      `${next.gestes.find(g => g.id === id)?.libelle ?? id} ${n}`).join(', ');
    $('bench-trials-title').textContent = `Essais de la séance (${session.total_essais})`;
    $('bench-session').textContent = session.total_essais
      ? `Séance ${session.id} · essais terminés : ${counts || 'aucun'}.` + (session.fichier ? ` Gardée dans ${session.fichier}.` : '')
      : 'Aucun essai pour l’instant.';
    $('bench-trials').replaceChildren(...session.essais.map(t => {
      const item = document.createElement('li'), label = document.createElement('span'), info = document.createElement('small');
      const end = t.fin && t.fin !== 'termine' ? ` · ${ENDS[t.fin] ?? t.fin}` : '';
      label.textContent = `${t.numero}. ${t.libelle}${t.personne ? ' · ' + t.personne : ''}${t.note ? ' · ' + t.note : ''}${end}${t.rejete ? ' · écarté' : ''}`;
      info.textContent = summary(t);
      item.classList.toggle('bench-rejected', Boolean(t.rejete));
      item.append(label, info);
      return item;
    }));
  }
  async function refresh() {
    if (busy) return;
    try { render(await api('/api/cube-bench')); }
    catch (error) { $('bench-status').textContent = (error as Error).message; }
  }
  async function act(path: string, body: unknown, done = '') {
    busy = true; noticeUntil = 0; if (view) render(view);
    try { await api(path, body); notice = done; }
    catch (error) { notice = (error as Error).message; }
    finally { busy = false; noticeUntil = notice ? Date.now() + 4000 : 0; await refresh(); }
  }
  button('bench-start').onclick = () => act('/api/cube-bench/start', {
    geste: $<HTMLSelectElement>('bench-gesture').value, personne: $<HTMLInputElement>('bench-person').value,
    note: $<HTMLInputElement>('bench-note').value, accel: $<HTMLInputElement>('bench-accel').checked});
  button('bench-stop').onclick = () => act('/api/cube-bench/stop', {}, 'Essai enregistré.');
  button('bench-reject').onclick = () => {
    if (confirm('Écarter le dernier essai ? Il reste dans le fichier, marqué écarté, et l’analyse l’ignore.'))
      act('/api/cube-bench/reject', {}, 'Dernier essai écarté.');
  };
  button('bench-new').onclick = () => {
    if (confirm('Commencer une nouvelle séance ? La séance actuelle reste gardée sur cet ordinateur.'))
      act('/api/cube-bench/new', {}, 'Nouvelle séance.');
  };
  button('bench-export').onclick = async () => {
    button('bench-export').disabled = true;
    try {
      const response = await fetch('/api/cube-bench/export');
      if (!response.ok) throw new Error((await response.json()).error || 'Export impossible.');
      const name = /filename="([^"]+)"/.exec(response.headers.get('Content-Disposition') || '')?.[1] || 'banc-cubes.json';
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement('a'); link.href = url; link.download = name; link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (error) { $('bench-status').textContent = (error as Error).message; }
    finally { if (view) render(view); }
  };
  // Lu chaque seconde tant que le banc est affiché (vue Cubes, mode avancé).
  setInterval(() => { if (section.offsetParent !== null && !document.hidden) refresh(); }, 1000);
  if (section.offsetParent !== null) refresh();
})();
