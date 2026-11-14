/* Independent sequence editor. Projects remain local unless explicitly exported. */
(() => {
  const byId = id => document.getElementById(id);
  const labels = {wait:'Attendre', repeat:'Répéter', head:'Position de tête', lift:'Position du bras',
    drive:'Roues · déplacement court', face:'Animer les yeux', sound:'Jouer un signal',
    backpack:'Lumières du dos', cube:'Lumières du cube', wait_tap:'Attendre un tap du cube', wait_face:'Attendre un visage',
    set:'Définir une variable', change:'Ajouter à une variable', if:'Si / sinon'};
  const sensors = {battery_voltage:'Batterie (V)',head_deg:'Tête (°)',lift_mm:'Bras (mm)',face_visible:'Visage visible (0 ou 1)'};
  const tests = {lt:'< inférieur à',le:'≤ inférieur ou égal à',eq:'= égal à',ne:'≠ différent de',ge:'≥ supérieur ou égal à',gt:'> supérieur à'};
  const colors = {red:'Rouge', green:'Vert', blue:'Bleu', white:'Blanc', off:'Éteindre'};
  const faces = {'rea:bonjour':'Bonjour', 'rea:curieux':'Regard curieux', 'rea:reveil':'Réveil', 'rea:sommeil':'Sommeil'};
  const sounds = {'rea:bonjour':'Bonjour', 'rea:reveil':'Réveil', 'rea:sommeil':'Sommeil'};
  const key = 'cozmo-rea.program.v1';
  let project = {format:'cozmo-rea.program',version:2,variables:{},name:'Ma première séquence',steps:[
    {op:'backpack',color:'blue'}, {op:'wait',ms:500}, {op:'face',name:'rea:bonjour'},
    {op:'sound',name:'rea:bonjour'}, {op:'backpack',color:'off'}]};
  let pending = false, status = {}, cubeSignature = '';
  const expandedSteps = new WeakSet();
  const stepEditors = new WeakMap();
  const message = text => { byId('program-message').textContent = text; };
  const busy = () => !!status.program?.active || !!status.game?.active;
  function ensureV2() { project.version = 2; project.variables ||= {}; }
  function ensureVariable() {
    ensureV2(); if (!Object.keys(project.variables).length) project.variables.compteur = 0;
    return Object.keys(project.variables)[0];
  }
  function projectNeeds() {
    const found = {cube:false,face:false,motion:false,drives:false};
    function visit(items,depth=0) {
      if (!Array.isArray(items) || depth > 3) return;
      for (const step of items) {
        found.cube ||= ['cube','wait_tap'].includes(step.op);
        found.face ||= step.op === 'wait_face';
        found.motion ||= ['drive','head','lift'].includes(step.op);
        found.drives ||= step.op === 'drive';
        if (step.op === 'repeat') visit(step.steps,depth+1);
        if (step.op === 'if') {
          found.face ||= [step.condition.left,step.condition.right].some(value => value?.sensor === 'face_visible');
          visit(step.then,depth+1); visit(step.else,depth+1);
        }
      }
    }
    visit(project.steps); return found;
  }
  function valueLabel(value) {
    if (value && typeof value === 'object') return value.var || sensors[value.sensor] || 'Référence à corriger';
    return typeof value === 'number' ? value.toLocaleString('fr-FR') : String(value);
  }
  function stepLabel(step) {
    if (step.op === 'wait') return `Attendre ${typeof step.ms === 'number' ? (step.ms/1000).toLocaleString('fr-FR') + ' s' : valueLabel(step.ms)}`;
    if (step.op === 'repeat') return `Répéter ${step.count} fois`;
    if (step.op === 'if') return `Si ${valueLabel(step.condition.left)} ${tests[step.condition.test]?.split(' ')[0] || '?'} ${valueLabel(step.condition.right)}`;
    if (step.op === 'set') return `${step.variable} = ${valueLabel(step.value)}`;
    if (step.op === 'change') return `Ajouter ${valueLabel(step.value)} à ${step.variable}`;
    if (step.op === 'head') return `Tête à ${valueLabel(step.degrees)}°`;
    if (step.op === 'lift') return `Bras à ${valueLabel(step.mm)} mm`;
    if (step.op === 'drive') return `Roues · ${valueLabel(step.ms)} ms`;
    if (step.op === 'face') return faces[step.name] || 'Animer les yeux';
    if (step.op === 'sound') return 'Jouer le signal ' + (sounds[step.name] || 'choisi');
    if (['backpack','cube'].includes(step.op)) return (step.op === 'cube' ? 'Cube : ' : 'Dos : ') + (colors[step.color] || step.color);
    return labels[step.op] || 'Étape à vérifier';
  }
  function overview() {
    byId('program-project-name').textContent = project.name || 'Ma séquence';
    const preview = project.steps.slice(0,3).map(stepLabel);
    if (project.steps.length > 3) preview.push(`et ${project.steps.length-3} autres étapes`);
    byId('program-preview').textContent = preview.join(' · ') || 'Ajoute une première étape pour créer ta séquence.';
    document.querySelectorAll('.program-step-editor').forEach(editor => {
      const step = stepEditors.get(editor); if (step) editor.querySelector('summary').textContent = stepLabel(step);
    });
  }
  function save() {
    byId('program-json').value = JSON.stringify(project, null, 2);
    overview();
    try { localStorage.setItem(key, JSON.stringify(project)); message('Brouillon enregistré dans ce navigateur.'); }
    catch (_) { message('Le navigateur ne peut pas enregistrer ce brouillon. Exporte-le pour le conserver.'); }
    renderControls();
  }
  function defaults(op) {
    if (op === 'if') return {op,condition:{left:{var:ensureVariable()},test:'ge',right:1},then:[{op:'backpack',color:'green'}],else:[{op:'backpack',color:'blue'}]};
    if (['set','change'].includes(op)) return {op,variable:ensureVariable(),value:1};
    if (op === 'repeat') return {op,count:2,steps:[{op:'wait',ms:500}]};
    if (['wait','wait_tap','wait_face'].includes(op)) return {op,ms:op === 'wait' ? 500 : 5000};
    if (op === 'drive') return {op,left:20,right:20,ms:300};
    if (op === 'head') return {op,degrees:0};
    if (op === 'lift') return {op,mm:32};
    if (['backpack','cube'].includes(op)) return {op,color:'blue'};
    return {op,name:'rea:bonjour'};
  }
  function appendStep(items) {
    let count = 0;
    const visit = list => { for (const step of list) { count++; if (step.op === 'repeat') visit(step.steps); if (step.op === 'if') { visit(step.then); visit(step.else); } } };
    visit(project.steps);
    const added = {repeat:2,if:3}[byId('program-op').value] || 1;
    if (count + added > 128) { message('Limite de 128 étapes dans le brouillon.'); return; }
    const step = defaults(byId('program-op').value); expandedSteps.add(step); items.push(step); changed();
  }
  function button(text, action, aria) {
    const element = document.createElement('button'); element.type = 'button'; element.textContent = text;
    element.className = 'btn btn-sm';
    if (aria) element.setAttribute('aria-label',aria);
    element.onclick = action; element.dataset.programEdit = ''; return element;
  }
  function field(row, item, name, text, options, min, max, withSensors = false, literalOnly = false) {
    const names = Object.keys(project.variables || {});
    if (!literalOnly && !options && name !== 'count' && (names.length || typeof item[name] === 'object' || withSensors)) {
      const sourceLabel = document.createElement('label'); sourceLabel.textContent = text + ' · source';
      const source = document.createElement('select'); source.dataset.programEdit = '';
      source.className = 'select';
      const choices = {constant:'Nombre fixe'};
      for (const variable of names) choices['var:' + variable] = 'Variable : ' + variable;
      if (withSensors) for (const [sensor,title] of Object.entries(sensors)) choices['sensor:' + sensor] = title;
      const selected = typeof item[name] === 'object' && item[name] !== null
        ? item[name].var ? 'var:' + item[name].var : 'sensor:' + item[name].sensor : 'constant';
      if (!Object.hasOwn(choices,selected)) choices[selected] = 'Référence à corriger';
      for (const [value,title] of Object.entries(choices)) {
        const option = document.createElement('option'); option.value = value; option.textContent = title; source.append(option);
      }
      source.value = selected;
      source.onchange = () => {
        ensureV2(); const [kind,value] = source.value.split(':');
        item[name] = kind === 'constant' ? (min ?? 0) : {[kind]:value}; changed();
      };
      sourceLabel.append(source); row.append(sourceLabel);
      if (selected !== 'constant') return;
    }
    const label = document.createElement('label'); label.textContent = text;
    const input = document.createElement(options ? 'select' : 'input');
    input.className = options ? 'select' : 'input';
    if (options) {
      for (const [value,title] of Object.entries(options)) {
        const option = document.createElement('option'); option.value = value; option.textContent = title; input.append(option);
      }
    } else { input.type = 'number'; input.min = min; input.max = max; input.step = literalOnly || withSensors || ['value','left','right','degrees','mm'].includes(name) ? 'any' : '1'; }
    input.value = item[name]; input.dataset.programEdit = '';
    input.onchange = () => { item[name] = options ? input.value : Number(input.value); save(); };
    label.append(input); row.append(label);
  }
  function drawList(items, container, depth = 0) {
    if (!Array.isArray(items) || depth > 3) return;
    items.forEach((item,index) => {
      const li = document.createElement('li');
      const editor = document.createElement('details'); editor.className = 'program-step-editor collapse collapse-arrow';
      stepEditors.set(editor,item);
      editor.open = expandedSteps.has(item);
      editor.ontoggle = () => { if (editor.isConnected) editor.open ? expandedSteps.add(item) : expandedSteps.delete(item); };
      const summary = document.createElement('summary'); summary.className = 'collapse-title'; summary.textContent = stepLabel(item); editor.append(summary);
      const content = document.createElement('div'); content.className = 'collapse-content'; editor.append(content);
      const row = document.createElement('div'); row.className = 'program-step';
      if (['wait','wait_tap','wait_face','drive'].includes(item.op)) field(row,item,'ms','Durée maximale (ms)',null,100,item.op === 'drive' ? 500 : 10000);
      if (item.op === 'drive') { field(row,item,'left','Gauche (mm/s)',null,-50,50); field(row,item,'right','Droite (mm/s)',null,-50,50); }
      if (item.op === 'head') field(row,item,'degrees','Angle (°)',null,-25,44);
      if (item.op === 'lift') field(row,item,'mm','Hauteur (mm)',null,32,92);
      if (item.op === 'repeat') field(row,item,'count','Nombre de fois',null,1,20);
      if (['set','change'].includes(item.op)) {
        field(row,item,'variable','Variable',Object.fromEntries(Object.keys(project.variables || {}).map(name => [name,name])));
        field(row,item,'value',item.op === 'set' ? 'Valeur' : 'Quantité à ajouter',null,-1000000,1000000);
      }
      if (item.op === 'if') {
        field(row,item.condition,'left','Valeur à comparer',null,-1000000,1000000,true);
        field(row,item.condition,'test','Comparaison',tests);
        field(row,item.condition,'right','Valeur de référence',null,-1000000,1000000,true);
      }
      if (['backpack','cube'].includes(item.op)) field(row,item,'color','Couleur',colors);
      if (item.op === 'face') field(row,item,'name','Expression',faces);
      if (item.op === 'sound') field(row,item,'name','Signal',sounds);
      const actions = document.createElement('div'); actions.className = 'program-step-actions';
      const up = button('Monter',() => { [items[index-1],items[index]] = [items[index],items[index-1]]; changed(); },`Monter l’étape ${index+1}`);
      up.disabled = index === 0; up.dataset.edgeDisabled = String(index === 0);
      const down = button('Descendre',() => { [items[index+1],items[index]] = [items[index],items[index+1]]; changed(); },`Descendre l’étape ${index+1}`);
      down.disabled = index === items.length-1; down.dataset.edgeDisabled = String(index === items.length-1);
      actions.append(up,down,button('Supprimer',() => { items.splice(index,1); changed(); },`Supprimer l’étape ${index+1}`));
      row.append(actions); content.append(row);
      if (item.op === 'repeat') {
        const child = document.createElement('ol'); child.className = 'program-steps'; drawList(item.steps,child,depth+1); content.append(child);
        if (depth < 3) content.append(button('Ajouter dans la répétition',() => appendStep(item.steps)));
      }
      if (item.op === 'if') {
        for (const [branch,title] of [['then','Si la condition est vraie'],['else','Sinon']]) {
          const heading = document.createElement('p'); heading.className = 'description'; heading.textContent = title; content.append(heading);
          const child = document.createElement('ol'); child.className = 'program-steps'; drawList(item[branch],child,depth+1); content.append(child);
          if (depth < 3) content.append(button('Ajouter : ' + title.toLowerCase(),() => appendStep(item[branch])));
        }
      }
      li.append(editor); container.append(li);
    });
  }
  function draw() {
    byId('program-name').value = project.name;
    byId('program-json').value = JSON.stringify(project,null,2);
    overview();
    const list = byId('program-steps'); list.replaceChildren(); drawList(project.steps,list);
    byId('program-empty').hidden = !!project.steps.length;
    drawVariables();
    renderControls();
  }
  function changed() { save(); draw(); }
  function drawVariables() {
    const list = byId('program-variable-list'); list.replaceChildren();
    for (const name of Object.keys(project.variables || {})) {
      const row = document.createElement('div'); row.className = 'program-variable program-step';
      const label = document.createElement('label'); label.textContent = 'Nom';
      const input = document.createElement('input'); input.type = 'text'; input.maxLength = 24;
      input.className = 'input';
      input.value = name; input.dataset.programEdit = '';
      input.onchange = () => {
        const next = input.value;
        if (!/^[a-z][a-z0-9_]{0,23}$/.test(next) || next !== name && Object.hasOwn(project.variables,next)) {
          input.value = name; message('Nom unique : lettres minuscules sans accent, chiffres et tirets bas ; commence par une lettre.'); return;
        }
        if (next === name) return;
        project.variables[next] = project.variables[name]; delete project.variables[name];
        function rename(items) {
          for (const step of items) {
            if (step.variable === name) step.variable = next;
            for (const argument of Object.values(step)) if (argument?.var === name) argument.var = next;
            if (step.op === 'repeat') rename(step.steps);
            if (step.op === 'if') {
              for (const side of ['left','right']) if (step.condition[side]?.var === name) step.condition[side].var = next;
              rename(step.then); rename(step.else);
            }
          }
        }
        rename(project.steps); changed();
      };
      label.append(input); row.append(label);
      field(row,project.variables,name,'Valeur au démarrage',null,-1000000,1000000,false,true);
      row.append(button('Supprimer',() => { delete project.variables[name]; changed(); },'Supprimer la variable ' + name));
      list.append(row);
    }
    byId('program-variable-empty').hidden = !!Object.keys(project.variables || {}).length;
    byId('program-variable-add').dataset.edgeDisabled = String(Object.keys(project.variables || {}).length >= 12);
  }
  byId('program-variable-add').onclick = () => {
    ensureV2(); let name = 'compteur', suffix = 2;
    while (Object.hasOwn(project.variables,name)) name = 'compteur_' + suffix++;
    if (Object.keys(project.variables).length >= 12) return;
    project.variables[name] = 0; changed();
  };
  function renderControls() {
    const running = busy();
    document.querySelectorAll('[data-program-edit]').forEach(el => { el.disabled = running || pending || el.dataset.edgeDisabled === 'true'; });
    byId('program-stop').disabled = !status.program?.active || pending;
    byId('program-stop').hidden = !status.program?.active;
    const cube = byId('program-cube'); cube.disabled = running || pending || !(status.cubes || []).length;
    const needs = projectNeeds();
    byId('program-cube-field').hidden = !needs.cube;
    const missingCube = needs.cube && !cube.value;
    const missingFace = needs.face && (!status.vision?.enabled || !status.camera);
    const flags = status.telemetry?.status || 0;
    // Same rule as the server: the charger only blocks sequences with wheel steps.
    const unsafe = needs.drives ? (0x8 | 0x20 | 0x1000 | 0x2000 | 0x4000) : (0x8 | 0x20 | 0x4000);
    const robotReady = status.phase === 'connected' && status.lifecycle === 'awake' && status.telemetry
      && !(flags & unsafe);
    byId('program-run').disabled = pending || running || !robotReady || missingCube || missingFace;
    byId('program-play').disabled = pending || running || !robotReady || missingCube || missingFace;
    byId('program-hint').textContent = running ? 'Arrête l’activité en cours pour modifier ou lancer une séquence.'
      : missingCube ? 'Choisis un cube connecté pour cette séquence.'
      : missingFace ? 'Dans Compagnon, active la caméra et la détection de visage avant de jouer.'
      : !robotReady ? (needs.drives ? 'Pour lancer : Cozmo connecté, réveillé, au sol et hors du chargeur.'
        : 'Pour lancer : Cozmo connecté, réveillé, posé et loin des bords.')
      : needs.motion ? 'Cette séquence commande des moteurs. Place Cozmo au sol dans un espace dégagé et surveille-le.'
      : '';
  }
  async function validate(document = project) {
    const result = await post('/api/program/validate',{program:document},{localError:true});
    message('Programme vérifié.');
    renderControls(); return result;
  }
  byId('program-name').onchange = () => { project.name = byId('program-name').value; save(); };
  byId('program-add').onclick = () => appendStep(project.steps);
  byId('program-cube').onchange = renderControls;
  byId('program-validate').onclick = async () => {
    pending = true; renderControls();
    try { await validate(); } catch (error) { message(error.message); }
    finally { pending = false; renderControls(); }
  };
  async function runProgram() {
    if (pending || busy()) return;
    pending = true; renderControls();
    try {
      await validate();
      await post('/api/command/program_start',{program:project, object_id:byId('program-cube').value ? Number(byId('program-cube').value) : null},{localError:true}); message(''); await poll();
    }
    catch (error) { message(error.message); byId('program-editor-content').open = true; }
    finally { pending = false; renderControls(); }
  }
  byId('program-run').onclick = runProgram;
  byId('program-play').onclick = runProgram;
  byId('program-stop').onclick = async () => {
    pending = true; renderControls();
    try { await post('/api/command/program_stop',{}, {localError:true}); await poll(); }
    catch (error) { message(error.message); }
    finally { pending = false; renderControls(); }
  };
  async function importDocument(text) {
    const document = JSON.parse(text);
    await validate(document); project = document;
    try { localStorage.setItem(key,JSON.stringify(project)); } catch (_) { /* Export remains available. */ }
    draw();
  }
  byId('program-import').onchange = async event => {
    const file = event.target.files[0]; if (!file) return;
    pending = true; renderControls();
    try { if (file.size > 16000) throw Error('Fichier limité à 16 Ko.'); await importDocument(await file.text()); }
    catch (error) { message(error.message); }
    finally { event.target.value = ''; pending = false; renderControls(); }
  };
  byId('program-apply-json').onclick = async () => {
    pending = true; renderControls();
    try { if (byId('program-json').value.length > 16000) throw Error('Programme limité à 16 Ko.'); await importDocument(byId('program-json').value); }
    catch (error) { message(error.message); }
    finally { pending = false; renderControls(); }
  };
  byId('program-export').onclick = () => {
    const url = URL.createObjectURL(new Blob([JSON.stringify(project,null,2)],{type:'application/json'}));
    const link = document.createElement('a'); link.href = url; link.download = 'cozmo-rea-sequence.json'; link.click();
    setTimeout(() => URL.revokeObjectURL(url),1000);
  };
  for (const [value,title] of Object.entries(labels)) { const option = document.createElement('option'); option.value = value; option.textContent = title; byId('program-op').append(option); }
  draw();
  try {
    const saved = localStorage.getItem(key);
    if (saved && saved.length <= 16000) {
      // Treat even localStorage as input; apply only after server validation.
      byId('program-json').value = saved;
      byId('program-apply-json').onclick();
    }
  } catch (_) { /* The default project works without browser storage. */ }
  window.sequenceStudio = {renderStatus(next) {
    status = next;
    const cubes = status.cubes || [], signature = JSON.stringify(cubes.map(c => [c.object_id,c.factory_id]));
    if (signature !== cubeSignature) {
      cubeSignature = signature; const select = byId('program-cube'), previous = select.value; select.replaceChildren();
      const empty = document.createElement('option'); empty.value = ''; empty.textContent = 'Sans cube'; select.append(empty);
      for (const cube of cubes) { const option = document.createElement('option'); option.value = String(cube.object_id); option.textContent = cubeName(cube.type); select.append(option); }
      if (cubes.some(c => String(c.object_id) === previous)) select.value = previous;
      else if (cubes.length === 1) select.value = String(cubes[0].object_id);
    }
    const run = status.program || {};
    const reason = run.active && run.current_op ? `En cours : ${labels[run.current_op] || run.current_op}` : run.reason || 'Aucune séquence en cours.';
    if (byId('program-status').textContent !== reason) byId('program-status').textContent = reason;
    byId('program-status').hidden = !run.state || run.state === 'idle';
    byId('program-progress').textContent = run.name ? `${run.name} · ${run.step} / ${run.conditional ? 'au plus ' : ''}${run.total_steps} étapes` : '';
    byId('program-variables-live').textContent = Object.entries(run.variables || {}).map(([name,value]) => `${name} = ${value}`).join(' · ');
    byId('program-cleanup').textContent = (run.cleanup_errors || []).join(' ; ');
    byId('program-cleanup').hidden = !run.cleanup_errors?.length;
    const results = byId('program-results'); results.replaceChildren();
    results.parentElement.hidden = !(run.results || []).length;
    const evidence = {command_queued:'commande mise en file', elapsed:'délai écoulé', position_observed:'position observée', tap_received:'tap reçu', face_observed:'visage observé',
      variable_updated:'variable mise à jour',condition_true:'condition vraie',condition_false:'condition fausse'};
    for (const item of run.results || []) {
      const line = document.createElement('li'); line.textContent = `${item.step}. ${labels[item.op] || item.op} : ${evidence[item.evidence] || item.evidence}`; results.append(line);
    }
    renderControls();
  }, offline() { status = {}; renderControls(); }};
})();
