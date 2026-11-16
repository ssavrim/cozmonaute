(() => {
  const $ = id => document.getElementById(id);
  let engine = null, status = {}, pending = false, saving = false, requestId = 0, cubeSignature = '';
  const names = {claude:'Claude', codex:'Codex', api:'API LLM'};
  async function api(path, data) {
    const response = await fetch(path, data === undefined ? {} : {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(data)});
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || 'La console n’a pas pu traiter la demande.');
    return result;
  }
  function controls() {
    const analyzing = pending || !!status.llm?.running;
    const busy = analyzing || !!status.program?.active || !!status.game?.active || !!status.navigation?.active;
    $('studio-run').disabled = !engine?.available || status.phase !== 'connected' || busy || saving || !$('studio-request').value.trim();
    $('studio-run').textContent = analyzing ? 'Analyse de la demande…' : status.program?.active ? 'Séquence en cours…' : 'Exécuter la demande';
    $('studio-request').disabled = busy;
    $('studio-cube').disabled = busy;
    $('studio-stop').hidden = !analyzing && !status.program?.active;
    $('llm-save').disabled = analyzing || saving;
    $('studio-request-form').setAttribute('aria-busy', String(analyzing));
  }
  function describe(step) {
    const colors = {red:'rouge', green:'vert', blue:'bleu', white:'blanc', off:'éteint'};
    switch (step.op) {
      case 'drive': return `${step.left === step.right ? step.left >= 0 ? 'Avancer' : 'Reculer' : step.left < step.right ? 'Tourner à gauche' : 'Tourner à droite'} · ${(step.ms / 1000).toLocaleString('fr-FR')} s`;
      case 'head': return `Orienter la tête à ${step.degrees}°`;
      case 'lift': return `Placer le bras à ${step.mm} mm`;
      case 'speech': return `Dire « ${step.text} »`;
      case 'search_face': return `Chercher un visage · au plus ${step.ms / 1000} s`;
      case 'wait_face': return `Attendre un visage · au plus ${step.ms / 1000} s`;
      case 'wait_tap': return `Attendre un tapotement sur le cube · au plus ${step.ms / 1000} s`;
      case 'wait': return `Attendre ${step.ms / 1000} s`;
      case 'backpack': return `Lumières du dos : ${colors[step.color]}`;
      case 'cube': return `Lumières du cube : ${colors[step.color]}`;
      case 'face': return `Jouer l’expression « ${{'rea:bonjour':'Bonjour','rea:curieux':'Curieux','rea:reveil':'Réveil','rea:sommeil':'Sommeil'}[step.name] || step.name} »`;
      case 'sound': return `Jouer le son « ${{'rea:bonjour':'Bonjour','rea:reveil':'Réveil','rea:sommeil':'Sommeil'}[step.name] || step.name} »`;
      default: return step.op;
    }
  }
  function showPlan(program) {
    $('studio-plan-name').textContent = program.name;
    $('studio-plan-steps').replaceChildren();
    function append(steps) {
      for (const step of steps) {
        if (step.op === 'repeat') { for (let i = 0; i < step.count; i++) append(step.steps); }
        else { const item = document.createElement('li'); item.textContent = describe(step); $('studio-plan-steps').append(item); }
      }
    }
    append(program.steps);
    $('studio-plan').hidden = false;
  }
  function setEngine(result, fill = false) {
    engine = result;
    $('studio-request-form').hidden = !result.available;
    $('llm-availability').textContent = result.error || (result.available
      ? `${names[result.selected]} disponible${result.selected === 'api' ? ' · ' + result.config.model : ' sur cet ordinateur'}.`
      : 'Pour lui donner une séquence à réaliser, installe et connecte Claude ou Codex sur cet ordinateur, ou configure une API LLM dans Réglages.');
    if (fill) {
      $('llm-provider').value = result.config.provider;
      $('llm-api-type').value = result.config.api_type;
      $('llm-base-url').value = result.config.base_url;
      $('llm-model').value = result.config.model;
      $('llm-api-key').value = '';
      $('llm-api-key').placeholder = result.has_api_key ? 'Clé enregistrée · laisse vide pour la conserver' : 'Facultative pour un serveur local';
      $('llm-clear-key').checked = false;
      apiFields();
    }
    controls();
  }
  function apiFields() { $('llm-api-fields').hidden = !['auto','api'].includes($('llm-provider').value); }
  $('llm-provider').onchange = apiFields;
  $('studio-request').oninput = controls;
  $('llm-config-form').onsubmit = async event => {
    event.preventDefault(); saving = true; controls();
    $('llm-config-status').textContent = 'Enregistrement…';
    const config = {provider:$('llm-provider').value, api_type:$('llm-api-type').value,
      base_url:$('llm-base-url').value, model:$('llm-model').value};
    if ($('llm-clear-key').checked) config.api_key = '';
    else if ($('llm-api-key').value) config.api_key = $('llm-api-key').value;
    try { setEngine(await api('/api/llm', config), true); $('llm-config-status').textContent = 'Réglages enregistrés.'; }
    catch (error) { $('llm-config-status').textContent = error.message; }
    finally { saving = false; controls(); }
  };
  $('studio-request-form').onsubmit = async event => {
    event.preventDefault();
    if ($('studio-run').disabled) return;
    const id = ++requestId;
    pending = true; controls(); $('studio-plan').hidden = true;
    $('studio-message').textContent = 'Le moteur prépare les actions de Cozmo…';
    try {
      const result = await api('/api/studio/run', {text:$('studio-request').value, object_id:$('studio-cube').value ? Number($('studio-cube').value) : null});
      if (id !== requestId) return;
      showPlan(result.program);
      $('studio-message').textContent = 'Demande transmise à Cozmo.';
      // Retain the running state until the next poll, including between browsers.
      status.llm = {running:false};
      status.program = {active:true, step:1, total_steps:result.summary.expanded_steps, reason:'Séquence démarrée.', results:[]};
      window.sequenceStudio.renderStatus(status);
    } catch (error) { if (id === requestId) $('studio-message').textContent = error.message; }
    finally { if (id === requestId) { pending = false; controls(); } }
  };
  $('studio-stop').onclick = async () => {
    try {
      await api('/api/command/stop', {});
      requestId++; pending = false;
      $('studio-message').textContent = 'Arrêt demandé. La demande en cours est annulée.';
    } catch (error) { $('studio-message').textContent = error.message; }
    controls();
  };
  const kinds = [['animations', 'animation', 'Animation', '/api/command/animation'], ['sounds', 'sound', 'Son', '/api/command/voice']];
  async function refreshCreations() {
    try {
      const data = await api('/api/creations');
      const list = $('creations-list');
      list.replaceChildren();
      for (const [key, kind, label, path] of kinds) {
        for (const doc of data[key] || []) {
          const item = document.createElement('li'); item.className = 'creation-item';
          const title = document.createElement('span'); title.className = 'media-name'; title.textContent = `${label} · ${doc.label || doc.name}`;
          const actions = document.createElement('span'); actions.className = 'feature-actions flex flex-wrap gap-2';
          const play = document.createElement('button'); play.type = 'button'; play.className = 'btn btn-sm'; play.textContent = 'Jouer';
          play.disabled = status.phase !== 'connected'; play.dataset.creationPlay = '1';
          play.onclick = async () => {
            $('creations-status').textContent = 'Lecture : ' + (doc.label || doc.name);
            try { await api(path, kind === 'animation' ? {name: 'mine:' + doc.name, motion: false} : {id: 'mine:' + doc.name}); }
            catch (error) { $('creations-status').textContent = 'Échec : ' + error.message; }
          };
          actions.append(play);
          for (const fmt of kind === 'animation' ? ['bin', 'wav'] : ['wav']) {
            const link = document.createElement('a'); link.className = 'btn btn-sm'; link.textContent = 'Exporter .' + fmt;
            link.href = `/api/creations/${kind}/${doc.name}.${fmt}`; link.download = `${doc.name}.${fmt}`;
            actions.append(link);
          }
          const remove = document.createElement('button'); remove.type = 'button'; remove.className = 'btn btn-sm'; remove.textContent = 'Supprimer';
          remove.onclick = async () => {
            try {
              await api('/api/creations/delete', {kind, name: doc.name});
              $('creations-status').textContent = 'Création supprimée.';
              const catalog = await (await fetch('/api/catalog')).json();
              window.mediaCatalog = catalog; window.mediaBrowser?.load(catalog);
              refreshCreations();
            } catch (error) { $('creations-status').textContent = error.message; }
          };
          actions.append(remove);
          item.append(title, actions); list.append(item);
        }
      }
      $('creations-empty').hidden = list.children.length > 0;
    } catch (error) { $('creations-status').textContent = error.message; }
  }
  window.sequenceStudio = {
    cancelPending() {
      if (pending || status.llm?.running) {
        requestId++; pending = false;
        status.llm = {running:false};
        $('studio-message').textContent = 'Demande annulée.';
        controls();
      }
    },
    renderStatus(next) {
      status = next;
      const cubes = next.cubes || [];
      const signature = JSON.stringify(cubes.map(cube => [cube.object_id, cube.factory_id]));
      if (signature !== cubeSignature) {
        const selected = $('studio-cube').value;
        $('studio-cube').replaceChildren();
        for (const [value, label] of [['', 'Sans cube'], ...cubes.map(cube => [String(cube.object_id), `Cube ${cube.object_id}`])]) {
          const option = document.createElement('option'); option.value = value; option.textContent = label; $('studio-cube').append(option);
        }
        $('studio-cube').value = cubes.some(cube => String(cube.object_id) === selected) ? selected : '';
        $('studio-cube-field').hidden = !cubes.length;
        cubeSignature = signature;
      }
      const run = next.program || {};
      $('studio-run-status').textContent = run.active ? `Étape ${run.step || 1} sur ${run.total_steps} · ${run.reason || 'Séquence en cours.'}` : run.reason || '';
      [...$('studio-plan-steps').children].forEach((item, index) => {
        item.classList.toggle('studio-step-done', index < (run.results?.length || 0));
        if (run.active && index === (run.step || 1) - 1) item.setAttribute('aria-current', 'step');
        else item.removeAttribute('aria-current');
      });
      for (const button of document.querySelectorAll('[data-creation-play]')) button.disabled = status.phase !== 'connected';
      controls();
    },
    refreshCreations,
    offline() { status = {phase:'disconnected'}; for (const button of document.querySelectorAll('[data-creation-play]')) button.disabled = true; controls(); }
  };
  refreshCreations();
  api('/api/llm').then(result => setEngine(result, true)).catch(error => { $('llm-availability').textContent = error.message; });
})();
