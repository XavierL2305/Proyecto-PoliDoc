/* === Formulario interactivo DPR (SGC-FOR-017) e Indicadores escalables === */
(function (root) {
  'use strict';

  function readJsonScript(id, fallback) {
    var el = document.getElementById(id);
    if (!el) return fallback;
    try {
      return JSON.parse(el.textContent);
    } catch (e) {
      return fallback;
    }
  }

  function el(tag, attrs, text) {
    var node = document.createElement(tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (k) {
        if (k === 'className') node.className = attrs[k];
        else if (k === 'value') node.value = attrs[k];
        else if (k === 'textContent') node.textContent = String(attrs[k]);
        else node.setAttribute(k, attrs[k]);
      });
    }
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function init() {
    var form = document.getElementById('dpr-main-form');
    if (!form) return;

    var initialDatos = readJsonScript('dpr-initial-datos', {});
    var initialInds = readJsonScript('dpr-initial-indicadores', []);
    var frequencies = readJsonScript('dpr-frecuencias-data', []);
    var apiBuscarUrl = form.dataset.apiIndBuscar || '';
    var apiCrearUrl = form.dataset.apiIndCrear || '';
    var apiEditarTpl = form.dataset.apiIndEditarTpl || '';
    var docCodigoActual = (form.dataset.docCodigo || '').trim().toUpperCase();
    var csrfInput = form.querySelector('[name=csrfmiddlewaretoken]');
    var csrfToken = csrfInput ? csrfInput.value : '';

    // 1. Código automático por empresa + secuencia
    var empresaRadios = form.querySelectorAll('input[name="empresa"]');
    var seqInput = document.getElementById('id_secuencia_dpr');
    var codigoPreviewEl = document.getElementById('dpr-codigo-preview');
    var seqUrl = form.dataset.apiSeqUrl || '';
    var deptoId = form.dataset.deptoId || '';
    var lockedCodigo = form.dataset.codigoLocked === 'true';

    function selectedEmpresa() {
      for (var i = 0; i < empresaRadios.length; i++) {
        if (empresaRadios[i].checked) return empresaRadios[i].value;
      }
      return form.dataset.empresaActual || 'PTCA';
    }

    function updateCodigoPreview() {
      if (lockedCodigo || !codigoPreviewEl || !seqInput) return;
      var emp = selectedEmpresa();
      var raw = String(seqInput.value || '1').replace(/\D/g, '') || '1';
      var padded = raw.padStart(3, '0');
      var cod = emp + '-DPR-' + padded;
      codigoPreviewEl.textContent = cod;
      var stickyCod = document.getElementById('dpr-sticky-codigo');
      if (stickyCod) stickyCod.textContent = cod;
    }

    if (!lockedCodigo && seqUrl && deptoId) {
      for (var r = 0; r < empresaRadios.length; r++) {
        empresaRadios[r].addEventListener('change', function () {
          var emp = selectedEmpresa();
          fetch(
            seqUrl + '?departamento_id=' + encodeURIComponent(deptoId) +
            '&tipo_codigo=DPR&empresa=' + encodeURIComponent(emp)
          )
            .then(function (resp) { return resp.ok ? resp.json() : null; })
            .then(function (data) {
              if (data && data.secuencia && seqInput) {
                seqInput.value = data.secuencia;
                updateCodigoPreview();
              }
            })
            .catch(function () { updateCodigoPreview(); });
        });
      }
      if (seqInput) seqInput.addEventListener('input', updateCodigoPreview);
      updateCodigoPreview();
    }

    // 2. Listas de texto simples (Participa, Responsables, Info Documentada externa)
    function setupStringList(containerId, addBtnId, initialItems, placeholder) {
      var listEl = document.getElementById(containerId);
      var addBtn = document.getElementById(addBtnId);
      if (!listEl) return function () { return []; };

      function addRow(val, shouldFocus) {
        var row = el('div', { className: 'dpr-dyn-row' });
        var inp = el('input', {
          type: 'text',
          className: 'form-input',
          placeholder: placeholder,
          value: val || '',
        });
        inp.addEventListener('keydown', function (ev) {
          if (ev.key === 'Enter') {
            ev.preventDefault();
            if (inp.value.trim()) addRow('', true);
          }
        });
        var rm = el('button', { type: 'button', className: 'btn btn--ghost btn--sm', title: 'Quitar' });
        rm.appendChild(el('i', { className: 'fa-solid fa-trash-can' }));
        rm.addEventListener('click', function () {
          listEl.removeChild(row);
        });
        row.appendChild(inp);
        row.appendChild(rm);
        listEl.appendChild(row);
        if (shouldFocus) inp.focus();
      }

      var normalizedInit = Array.isArray(initialItems)
        ? initialItems
        : (typeof initialItems === 'string' && initialItems.trim() ? [initialItems.trim()] : []);
      var seed = normalizedInit.length ? normalizedInit : [''];
      seed.forEach(function (item) { addRow(item, false); });
      if (addBtn) {
        addBtn.addEventListener('click', function () { addRow('', true); });
      }
      return function collect() {
        var out = [];
        var inputs = listEl.querySelectorAll('input');
        for (var i = 0; i < inputs.length; i++) {
          var v = inputs[i].value.trim();
          if (v) out.push(v);
        }
        return out;
      };
    }

    var collectParticipa = setupStringList(
      'dpr-participa-list', 'dpr-add-participa',
      initialDatos.participa, 'Ej. Gerencia General (GG)'
    );
    var collectResponsables = setupStringList(
      'dpr-responsables-list', 'dpr-add-responsable',
      initialDatos.responsables_proceso, 'Ej. Coordinador de Fuente de Soda'
    );
    var collectInfoExtra = setupStringList(
      'dpr-info-extra-list', 'dpr-add-info-extra',
      initialDatos.informacion_documentada_extra, 'Ej. LOTTT / LOPCYMAT / Normativa externa'
    );

    var interaccionInput = document.getElementById('id_interaccion_procesos');
    if (interaccionInput && !interaccionInput.value.trim() && initialDatos.interaccion_procesos) {
      interaccionInput.value = initialDatos.interaccion_procesos;
    }

    // 2b. Riesgos (D / A) y Oportunidades (O) sincronizables con FODA (preservar id)
    function setupFodaList(containerId, addBtnId, initialItems, mode) {
      var listEl = document.getElementById(containerId);
      var addBtn = document.getElementById(addBtnId);
      if (!listEl) return function () { return []; };

      var defaultClasif = mode === 'riesgos' ? 'D' : 'O';
      var placeholder = mode === 'riesgos'
        ? 'Ej. Dependencia de un único proveedor o falla en cadena de frío'
        : 'Ej. Automatización de solicitudes o certificación de nuevos servicios';

      function normNivel(val) {
        var u = String(val || '').trim().toUpperCase();
        if (u === 'MODERADO') return 'MEDIANO';
        if (u === 'BAJO' || u === 'MEDIANO' || u === 'ALTO' || u === 'EXTREMO') return u;
        return 'MEDIANO';
      }

      function addFodaRow(item) {
        var data = (item && typeof item === 'object')
          ? item
          : { descripcion: String(item || ''), clasificacion: defaultClasif, nivel: 'MEDIANO' };
        var row = el('div', { className: 'dpr-dyn-row' });
        if (data.id) row.dataset.itemId = String(data.id);
        row.dataset.clasificacion = (data.clasificacion === 'A') ? 'A' : defaultClasif;

        if (mode === 'riesgos') {
          var sel = el('select', { className: 'form-input form-select' });
          sel.style.flex = '0 0 135px';
          [
            ['BAJO', 'Bajo'],
            ['MEDIANO', 'Mediano'],
            ['ALTO', 'Alto'],
            ['EXTREMO', 'Extremo']
          ].forEach(function (pair) {
            sel.appendChild(el('option', { value: pair[0] }, pair[1]));
          });
          sel.value = normNivel(data.nivel || data.severidad);
          row.appendChild(sel);
        } else {
          var badge = el('span', { className: 'badge badge--success' }, 'O · Oportunidad');
          badge.style.flex = '0 0 auto';
          row.appendChild(badge);
        }

        var inp = el('input', {
          type: 'text',
          className: 'form-input',
          placeholder: placeholder,
          value: data.descripcion || '',
        });
        inp.style.flex = '1';

        var rm = el('button', { type: 'button', className: 'btn btn--ghost btn--sm', title: 'Quitar' });
        rm.appendChild(el('i', { className: 'fa-solid fa-trash-can' }));
        rm.addEventListener('click', function () {
          listEl.removeChild(row);
        });
        row.appendChild(inp);
        row.appendChild(rm);
        listEl.appendChild(row);
      }

      var seed = Array.isArray(initialItems) && initialItems.length
        ? initialItems
        : [{ descripcion: '', clasificacion: defaultClasif, nivel: 'MEDIANO' }];
      seed.forEach(addFodaRow);
      if (addBtn) {
        addBtn.addEventListener('click', function () {
          addFodaRow({ descripcion: '', clasificacion: defaultClasif, nivel: 'MEDIANO' });
        });
      }

      return function collectFoda() {
        var out = [];
        var rows = listEl.querySelectorAll('.dpr-dyn-row');
        for (var i = 0; i < rows.length; i++) {
          var row = rows[i];
          var inp = row.querySelector('input');
          var desc = inp ? inp.value.trim() : '';
          if (!desc) continue;
          var sel = row.querySelector('select');
          var clasif = row.dataset.clasificacion || defaultClasif;
          var obj = { descripcion: desc, clasificacion: clasif };
          if (mode === 'riesgos') {
            obj.nivel = sel ? normNivel(sel.value) : 'MEDIANO';
          }
          if (row.dataset.itemId) obj.id = row.dataset.itemId;
          out.push(obj);
        }
        return out;
      };
    }

    var collectRiesgos = setupFodaList(
      'dpr-riesgos-list', 'dpr-add-riesgo', initialDatos.riesgos, 'riesgos'
    );
    var collectOportunidades = setupFodaList(
      'dpr-oportunidades-list', 'dpr-add-oportunidad', initialDatos.oportunidades, 'oportunidades'
    );

    // 3. Pares SIPOC (Fuentes de la entrada + Entradas del proceso)
    var sipocListEl = document.getElementById('dpr-sipoc-list');
    var addSipocBtn = document.getElementById('dpr-add-sipoc');

    function addSipocRow(fuente, entrada) {
      if (!sipocListEl) return;
      var row = el('div', { className: 'dpr-sipoc-row' });
      var inpF = el('input', {
        type: 'text', className: 'form-input', placeholder: 'Fuente de la entrada',
        value: fuente || '',
      });
      var inpE = el('input', {
        type: 'text', className: 'form-input', placeholder: 'Entrada del proceso',
        value: entrada || '',
      });
      var rm = el('button', { type: 'button', className: 'btn btn--ghost btn--sm', title: 'Quitar' });
      rm.appendChild(el('i', { className: 'fa-solid fa-trash-can' }));
      rm.addEventListener('click', function () {
        sipocListEl.removeChild(row);
      });
      row.appendChild(inpF);
      row.appendChild(inpE);
      row.appendChild(rm);
      sipocListEl.appendChild(row);
    }

    var sipocSeed = Array.isArray(initialDatos.entradas_sipoc) && initialDatos.entradas_sipoc.length
      ? initialDatos.entradas_sipoc
      : [{ fuente: '', entrada: '' }];
    sipocSeed.forEach(function (it) {
      addSipocRow(it && it.fuente, it && it.entrada);
    });
    if (addSipocBtn) {
      addSipocBtn.addEventListener('click', function () { addSipocRow('', ''); });
    }

    function collectSipoc() {
      if (!sipocListEl) return [];
      var out = [];
      var rows = sipocListEl.querySelectorAll('.dpr-sipoc-row');
      for (var i = 0; i < rows.length; i++) {
        var inps = rows[i].querySelectorAll('input');
        var f = inps[0] ? inps[0].value.trim() : '';
        var e = inps[1] ? inps[1].value.trim() : '';
        if (f || e) out.push({ fuente: f, entrada: e });
      }
      return out;
    }

    // 4. Bloque de Indicadores de Gestión (Catálogo reutilizable + creación inline)
    var selectedInds = Array.isArray(initialInds) ? initialInds.slice() : [];
    var indTableBody = document.getElementById('dpr-indicadores-tbody');
    var indEmptyEl = document.getElementById('dpr-indicadores-empty');
    var searchInp = document.getElementById('dpr-ind-search');
    var resultsBox = document.getElementById('dpr-ind-results');
    var searchTimer = null;

    function isAlreadyAdded(indId) {
      return selectedInds.some(function (x) { return Number(x.indicador_id) === Number(indId); });
    }

    function renderSelectedIndicators() {
      if (!indTableBody) return;
      indTableBody.innerHTML = '';
      if (indEmptyEl) indEmptyEl.hidden = selectedInds.length > 0;

      selectedInds.forEach(function (item, idx) {
        var tr = el('tr');

        var tdName = el('td');
        tdName.appendChild(el('strong', null, item.nombre));
        tdName.appendChild(el('div', { className: 'dpr-ind-obj' }, item.objetivo || ''));

        var tdForm = el('td');
        tdForm.appendChild(el('span', { className: 'dpr-formula-chip' }, item.formula_legible || ''));
        if (item.meta_display) {
          tdForm.appendChild(el('div', { className: 'dpr-ind-meta' }, 'Meta base: ' + item.meta_display));
        }

        var tdFreq = el('td');
        var selFreq = el('select', { className: 'form-input form-select', style: 'min-width:120px;' });
        var optDefault = el('option', { value: '' }, 'Por defecto (' + (item.frecuencia_display || item.frecuencia || 'Mensual') + ')');
        selFreq.appendChild(optDefault);
        frequencies.forEach(function (pair) {
          var opt = el('option', { value: pair[0] }, pair[1]);
          if (item.frecuencia_override === pair[0]) opt.selected = true;
          selFreq.appendChild(opt);
        });
        selFreq.addEventListener('change', function () {
          item.frecuencia_override = selFreq.value;
        });
        tdFreq.appendChild(selFreq);

        var tdResp = el('td');
        var inpResp = el('input', {
          type: 'text',
          className: 'form-input',
          placeholder: item.responsable_cargo || 'Responsable específico',
          value: item.responsable_override || '',
        });
        inpResp.addEventListener('input', function () {
          item.responsable_override = inpResp.value;
        });
        tdResp.appendChild(inpResp);

        var tdAct = el('td', { style: 'text-align:right; white-space:nowrap;' });
        var actWrap = el('div', { style: 'display:inline-flex; gap:.35rem; align-items:center;' });
        var puedeEditarInd = Boolean(apiEditarTpl && item.uuid && item.puede_editar !== false);
        var btnEdit = el('button', {
          type: 'button',
          className: 'btn btn--ghost btn--sm',
          title: puedeEditarInd
            ? 'Editar indicador'
            : 'Solo el jefe del departamento propietario o un administrador puede editar este indicador.',
          'aria-label': 'Editar indicador',
        });
        btnEdit.appendChild(el('i', { className: 'fa-solid fa-pen-to-square' }));
        if (puedeEditarInd) {
          btnEdit.addEventListener('click', function () {
            openEditIndModal(idx);
          });
        } else {
          btnEdit.disabled = true;
        }
        var btnRm = el('button', { type: 'button', className: 'btn btn--danger btn--sm', title: 'Desvincular de este DPR' });
        btnRm.appendChild(el('i', { className: 'fa-solid fa-xmark' }));
        btnRm.addEventListener('click', function () {
          selectedInds.splice(idx, 1);
          renderSelectedIndicators();
        });
        actWrap.appendChild(btnEdit);
        actWrap.appendChild(btnRm);
        tdAct.appendChild(actWrap);

        tr.appendChild(tdName);
        tr.appendChild(tdForm);
        tr.appendChild(tdFreq);
        tr.appendChild(tdResp);
        tr.appendChild(tdAct);
        indTableBody.appendChild(tr);
      });
    }

    function addIndicatorFromCatalog(ind) {
      if (!ind || isAlreadyAdded(ind.id)) return;
      selectedInds.push({
        indicador_id: ind.id,
        uuid: ind.uuid || '',
        nombre: ind.nombre,
        objetivo: ind.objetivo,
        tipo_calculo: ind.tipo_calculo || 'porcentaje',
        etiqueta_numerador: ind.etiqueta_numerador || '',
        etiqueta_denominador: ind.etiqueta_denominador || '',
        formula_texto: ind.formula_texto || '',
        formula_legible: ind.formula_legible,
        config_formula: ind.config_formula || {},
        unidad: ind.unidad || '',
        meta_operador: ind.meta_operador || 'none',
        meta_valor: ind.meta_valor !== undefined && ind.meta_valor !== null ? String(ind.meta_valor) : '',
        meta_valor_max: ind.meta_valor_max !== undefined && ind.meta_valor_max !== null ? String(ind.meta_valor_max) : '',
        areas_medicion: Array.isArray(ind.areas_medicion) ? ind.areas_medicion.slice() : [],
        nombres_areas: Array.isArray(ind.nombres_areas) ? ind.nombres_areas.slice() : [],
        meta_display: ind.meta_display || '',
        frecuencia: ind.frecuencia || 'mensual',
        frecuencia_display: ind.frecuencia_display || 'Mensual',
        responsable_cargo: ind.responsable_cargo || '',
        usos_count: ind.usos_count !== undefined ? ind.usos_count : null,
        dprs_codigos: Array.isArray(ind.dprs_codigos) ? ind.dprs_codigos.slice() : [],
        puede_editar: ind.puede_editar !== undefined ? Boolean(ind.puede_editar) : true,
        frecuencia_override: '',
        responsable_override: '',
        meta_valor_override: '',
      });
      renderSelectedIndicators();
    }

    function renderSearchResults(items) {
      if (!resultsBox) return;
      resultsBox.innerHTML = '';
      if (!items || !items.length) {
        resultsBox.appendChild(
          el('div', { className: 'dpr-search-empty' }, 'No hay indicadores coincidentes. Usa "+ Crear nuevo indicador".')
        );
        resultsBox.hidden = false;
        return;
      }
      items.forEach(function (ind) {
        var row = el('button', { type: 'button', className: 'dpr-search-item' });
        var main = el('div', { className: 'dpr-search-main' });
        main.appendChild(el('strong', null, ind.nombre));
        var subParts = [ind.formula_legible || ''];
        if (ind.responsable_cargo) subParts.push(ind.responsable_cargo);
        if (Array.isArray(ind.dprs_codigos) && ind.dprs_codigos.length) {
          subParts.push('DPR: ' + ind.dprs_codigos.join(', '));
        }
        main.appendChild(el('small', null, subParts.filter(Boolean).join(' · ')));
        row.appendChild(main);

        var badgeText = isAlreadyAdded(ind.id)
          ? 'Vinculado'
          : (ind.usos_count ? ('Usado en ' + ind.usos_count + ' DPR') : 'Agregar');
        var badge = el('span', { className: 'badge ' + (isAlreadyAdded(ind.id) ? 'badge--secondary' : 'badge--primary') }, badgeText);
        row.appendChild(badge);

        if (!isAlreadyAdded(ind.id)) {
          row.addEventListener('click', function () {
            addIndicatorFromCatalog(ind);
            resultsBox.hidden = true;
            if (searchInp) searchInp.value = '';
          });
        }
        resultsBox.appendChild(row);
      });
      resultsBox.hidden = false;
    }

    function fetchIndicators(query) {
      if (!apiBuscarUrl) return;
      var url = apiBuscarUrl + '?q=' + encodeURIComponent(query || '');
      fetch(url, { headers: { 'X-Requested-With': 'XMLHttpRequest' } })
        .then(function (r) {
          return r.text().then(function (txt) {
            var data = null;
            try { data = txt ? JSON.parse(txt) : null; } catch (e) { data = null; }
            return { ok: r.ok, status: r.status, data: data };
          });
        })
        .then(function (res) {
          if (!res.ok) {
            if (resultsBox) {
              resultsBox.innerHTML = '';
              var errMsg = (res.data && res.data.error) || ('No se pudo consultar el catálogo de indicadores (HTTP ' + res.status + ').');
              resultsBox.appendChild(el('div', { className: 'dpr-search-empty' }, errMsg));
              resultsBox.hidden = false;
            }
            return;
          }
          if (res.data && Array.isArray(res.data.indicadores)) {
            renderSearchResults(res.data.indicadores);
          }
        })
        .catch(function () {
          if (resultsBox) {
            resultsBox.innerHTML = '';
            resultsBox.appendChild(el('div', { className: 'dpr-search-empty' }, 'Error de conexión al buscar indicadores.'));
            resultsBox.hidden = false;
          }
        });
    }

    if (searchInp) {
      searchInp.addEventListener('focus', function () {
        fetchIndicators(searchInp.value.trim());
      });
      searchInp.addEventListener('input', function () {
        clearTimeout(searchTimer);
        searchTimer = setTimeout(function () {
          fetchIndicators(searchInp.value.trim());
        }, 200);
      });
      document.addEventListener('click', function (ev) {
        if (resultsBox && !resultsBox.contains(ev.target) && ev.target !== searchInp) {
          resultsBox.hidden = true;
        }
      });
    }

    renderSelectedIndicators();

    // 5. Modal "Crear / Editar indicador" (POST inline al catálogo)
    var modal = document.getElementById('dpr-ind-modal');
    var openModalBtn = document.getElementById('dpr-btn-open-ind-modal');
    var closeModalBtn = document.getElementById('dpr-ind-modal-close');
    var cancelModalBtn = document.getElementById('dpr-ind-modal-cancel');
    var saveModalBtn = document.getElementById('dpr-ind-modal-save');
    var saveModalLabel = document.getElementById('dpr-ind-modal-save-label');
    var modalTitleText = document.getElementById('dpr-ind-modal-title-text');
    var errBox = document.getElementById('dpr-ind-modal-error');
    var sharedWarnBox = document.getElementById('dpr-ind-modal-shared-warn');
    var statusBox = document.getElementById('dpr-ind-status');
    var previewBox = document.getElementById('dpr-ind-modal-preview');
    var editingIndex = null;

    var MV_PRESETS = {
      resta_sobre_a_pct: { expr: '((A - B) / A) * 100', vars: ['A', 'B'] },
      resta_sobre_c_pct: { expr: '((A - B) / C) * 100', vars: ['A', 'B', 'C'] },
      suma_sobre_c_pct: { expr: '((A + B) / C) * 100', vars: ['A', 'B', 'C'] },
      a_sobre_b_div_c_pct: { expr: '(A / (B / C)) * 100', vars: ['A', 'B', 'C'] },
    };
    var MV_CLAVES = ['A', 'B', 'C', 'D', 'E', 'F'];
    var mvPresetSel = document.getElementById('m_ind_preset');
    var mvPanel = document.getElementById('m-ind-multivar-panel');
    var mvStdWrap = document.getElementById('m-ind-std-vars-wrap');
    var mvExprEl = document.getElementById('m_ind_mv_expr');
    var mvVarsList = document.getElementById('m-ind-mv-vars-list');
    var mvAddBtn = document.getElementById('m-ind-mv-add-var');
    var mvVars = [];

    function renderMvVars() {
      if (!mvVarsList) return;
      mvVarsList.textContent = '';
      mvVars.forEach(function (v, idx) {
        var row = document.createElement('div');
        row.style.cssText = 'display:flex; gap:.4rem; align-items:center;';
        var bd = document.createElement('span');
        bd.className = 'badge badge--secondary';
        bd.style.cssText = 'min-width:26px; text-align:center;';
        bd.textContent = v.clave;
        var inp = document.createElement('input');
        inp.type = 'text';
        inp.className = 'form-input';
        inp.placeholder = 'Descripción de ' + v.clave;
        inp.value = v.etiqueta || '';
        inp.addEventListener('input', function () {
          mvVars[idx].etiqueta = inp.value;
          updateModalPreview();
        });
        var del = document.createElement('button');
        del.type = 'button';
        del.className = 'btn btn--ghost btn--xs';
        del.textContent = '×';
        del.disabled = mvVars.length <= 1;
        del.addEventListener('click', function () {
          mvVars.splice(idx, 1);
          renderMvVars();
          updateModalPreview();
        });
        row.appendChild(bd);
        row.appendChild(inp);
        row.appendChild(del);
        mvVarsList.appendChild(row);
      });
      if (mvAddBtn) mvAddBtn.disabled = mvVars.length >= MV_CLAVES.length;
    }

    function syncMvVisibility() {
      var esMv = mvPresetSel && mvPresetSel.value !== 'estandar';
      if (mvPanel) mvPanel.hidden = !esMv;
      if (mvStdWrap) mvStdWrap.hidden = esMv;
    }

    function cargarConfigFormulaModal(cfg) {
      if (!mvPresetSel) return;
      if (cfg && cfg.expresion && Array.isArray(cfg.variables) && cfg.variables.length) {
        mvVars = cfg.variables.map(function (v) {
          return { clave: String(v.clave || '').toUpperCase(), etiqueta: String(v.etiqueta || '') };
        });
        if (mvExprEl) mvExprEl.value = cfg.expresion;
        var matched = Object.keys(MV_PRESETS).find(function (pk) {
          return MV_PRESETS[pk].expr === cfg.expresion;
        });
        mvPresetSel.value = matched || 'personalizada';
        renderMvVars();
      } else {
        mvPresetSel.value = 'estandar';
        mvVars = [];
        if (mvExprEl) mvExprEl.value = '';
        renderMvVars();
      }
      syncMvVisibility();
    }

    function leerConfigFormulaModal() {
      if (!mvPresetSel || mvPresetSel.value === 'estandar') return {};
      return {
        expresion: mvExprEl ? (mvExprEl.value || '').trim() : '',
        variables: mvVars.map(function (v) {
          return { clave: v.clave, etiqueta: (v.etiqueta || '').trim() };
        }),
      };
    }

    if (mvPresetSel) {
      mvPresetSel.addEventListener('change', function () {
        var pk = mvPresetSel.value;
        if (pk === 'estandar') {
          mvVars = [];
        } else if (MV_PRESETS[pk]) {
          var prevMap = {};
          mvVars.forEach(function (v) { prevMap[v.clave] = v.etiqueta; });
          if (mvExprEl) mvExprEl.value = MV_PRESETS[pk].expr;
          mvVars = MV_PRESETS[pk].vars.map(function (c) { return { clave: c, etiqueta: prevMap[c] || '' }; });
        } else if (!mvVars.length) {
          mvVars = [{ clave: 'A', etiqueta: '' }, { clave: 'B', etiqueta: '' }];
        }
        renderMvVars();
        syncMvVisibility();
        updateModalPreview();
      });
    }
    if (mvExprEl) mvExprEl.addEventListener('input', updateModalPreview);
    if (mvAddBtn) {
      mvAddBtn.addEventListener('click', function () {
        var usadas = mvVars.map(function (v) { return v.clave; });
        var next = MV_CLAVES.find(function (c) { return usadas.indexOf(c) === -1; });
        if (!next) return;
        mvVars.push({ clave: next, etiqueta: '' });
        renderMvVars();
        updateModalPreview();
      });
    }

    function updateModalPreview() {
      if (!previewBox) return;
      if (mvPresetSel && mvPresetSel.value !== 'estandar') {
        var ex = mvExprEl ? (mvExprEl.value || '').trim() : '';
        var mp = {};
        mvVars.forEach(function (v) { mp[v.clave] = v.etiqueta || v.clave; });
        previewBox.textContent = ex
          ? ex.replace(/\b([A-F])\b/g, function (_, k) { return mp[k] || k; })
          : 'Expresión multivariable';
        return;
      }
      var tipo = (document.getElementById('m_ind_tipo') || {}).value || 'porcentaje';
      var num = ((document.getElementById('m_ind_num') || {}).value || '').trim();
      var den = ((document.getElementById('m_ind_den') || {}).value || '').trim();
      var libre = ((document.getElementById('m_ind_libre') || {}).value || '').trim();
      if (tipo === 'porcentaje') {
        previewBox.textContent = '(' + (num || 'Numerador A') + ' / ' + (den || 'Denominador B') + ') × 100';
      } else if (tipo === 'ratio') {
        previewBox.textContent = (num || 'Numerador A') + ' / ' + (den || 'Denominador B');
      } else {
        previewBox.textContent = libre || num || 'Valor directo / fórmula libre';
      }
    }

    var modalAreas = [];
    var mAreasChips = document.getElementById('m_ind_areas_chips');
    var mAreasInput = document.getElementById('m_ind_areas_input');
    var mAreasAddBtn = document.getElementById('m_ind_areas_add');
    var mAreasMetas = document.getElementById('m_ind_areas_metas');
    var OPS_MODAL_AREA = [
      ['', 'Heredar meta base'],
      ['gte', 'Mayor o igual (≥)'],
      ['gt', 'Mayor que (>)'],
      ['lte', 'Menor o igual (≤)'],
      ['lt', 'Menor que (<)'],
      ['eq', 'Igual (=)'],
      ['between', 'Rango (mín ≤ x ≤ máx)'],
      ['none', 'Sin meta'],
    ];

    function renderModalAreas() {
      if (mAreasChips) {
        mAreasChips.innerHTML = '';
        mAreasChips.style.display = mAreasMetas ? 'none' : 'flex';
      }
      if (!mAreasMetas) return;
      mAreasMetas.innerHTML = '';
      modalAreas.forEach(function (areaObj, idx) {
        var op = areaObj.meta_operador || '';
        var disBase = !op || op === 'none';
        var esRango = op === 'between';

        var row = document.createElement('div');
        row.className = esRango ? 'dpr-area-meta-row is-rango' : 'dpr-area-meta-row';

        var nameEl = document.createElement('strong');
        nameEl.style.cssText = 'font-size:.8rem; overflow-wrap:anywhere;';
        nameEl.textContent = areaObj.nombre;
        row.appendChild(nameEl);

        var sel = document.createElement('select');
        sel.className = 'form-input form-select';
        sel.style.cssText = 'padding:.28rem .4rem; font-size:.78rem;';
        sel.setAttribute('aria-label', 'Criterio de meta para ' + areaObj.nombre);
        OPS_MODAL_AREA.forEach(function (pair) {
          var opt = document.createElement('option');
          opt.value = pair[0];
          opt.textContent = pair[1];
          if (op === pair[0]) opt.selected = true;
          sel.appendChild(opt);
        });
        sel.addEventListener('change', function () {
          modalAreas[idx].meta_operador = sel.value;
          if (!sel.value || sel.value === 'none') {
            modalAreas[idx].meta_valor = null;
            modalAreas[idx].meta_valor_max = null;
            modalAreas[idx].umbral_amarillo = null;
            modalAreas[idx].umbral_amarillo_max = null;
          } else if (sel.value !== 'between') {
            modalAreas[idx].meta_valor_max = null;
            modalAreas[idx].umbral_amarillo_max = null;
          }
          renderModalAreas();
        });
        row.appendChild(sel);

        var inpMeta = document.createElement('input');
        inpMeta.type = 'number';
        inpMeta.step = '0.01';
        inpMeta.className = 'form-input';
        inpMeta.style.cssText = 'padding:.28rem .4rem; font-size:.78rem;';
        inpMeta.placeholder = esRango ? 'Mín.' : 'Meta';
        inpMeta.disabled = disBase;
        inpMeta.value = (areaObj.meta_valor !== null && areaObj.meta_valor !== undefined) ? String(areaObj.meta_valor) : '';
        inpMeta.setAttribute('aria-label', (esRango ? 'Meta mínima para ' : 'Meta para ') + areaObj.nombre);
        inpMeta.addEventListener('input', function () {
          var v = inpMeta.value.trim();
          modalAreas[idx].meta_valor = v === '' ? null : v;
        });
        row.appendChild(inpMeta);

        var inpMax = document.createElement('input');
        inpMax.type = 'number';
        inpMax.step = '0.01';
        inpMax.className = 'form-input';
        inpMax.style.cssText = 'padding:.28rem .4rem; font-size:.78rem;';
        inpMax.placeholder = 'Máx.';
        inpMax.hidden = !esRango;
        inpMax.disabled = !esRango;
        inpMax.value = (areaObj.meta_valor_max !== null && areaObj.meta_valor_max !== undefined) ? String(areaObj.meta_valor_max) : '';
        inpMax.setAttribute('aria-label', 'Meta máxima para ' + areaObj.nombre);
        inpMax.addEventListener('input', function () {
          var v = inpMax.value.trim();
          modalAreas[idx].meta_valor_max = v === '' ? null : v;
        });
        row.appendChild(inpMax);

        var rm = document.createElement('button');
        rm.type = 'button';
        rm.className = 'btn btn--ghost btn--xs';
        rm.setAttribute('aria-label', 'Quitar ' + areaObj.nombre);
        rm.title = 'Quitar ' + areaObj.nombre;
        rm.textContent = '×';
        rm.addEventListener('click', function () {
          modalAreas.splice(idx, 1);
          renderModalAreas();
        });
        row.appendChild(rm);

        mAreasMetas.appendChild(row);
      });
    }

    function addModalArea(raw) {
      String(raw || '').split(',').forEach(function (parte) {
        var nombre = parte.trim().slice(0, 120);
        if (!nombre) return;
        var existe = modalAreas.some(function (a) {
          return a.nombre.toLowerCase() === nombre.toLowerCase();
        });
        if (existe || modalAreas.length >= 50) return;
        modalAreas.push({
          nombre: nombre,
          meta_operador: '',
          meta_valor: null,
          meta_valor_max: null,
          umbral_amarillo: null,
          umbral_amarillo_max: null,
        });
      });
      renderModalAreas();
    }

    if (mAreasAddBtn && mAreasInput) {
      mAreasAddBtn.addEventListener('click', function () {
        addModalArea(mAreasInput.value);
        mAreasInput.value = '';
        mAreasInput.focus();
      });
    }
    if (mAreasInput) {
      mAreasInput.addEventListener('keydown', function (ev) {
        if (ev.key === 'Enter' || ev.key === ',') {
          ev.preventDefault();
          addModalArea(mAreasInput.value);
          mAreasInput.value = '';
        }
      });
    }

    function syncModalMetaInput() {
      var opEl = document.getElementById('m_ind_meta_op');
      var valEl = document.getElementById('m_ind_meta_val');
      var lblEl = document.getElementById('m_ind_meta_val_lbl');
      var maxWrap = document.getElementById('m_ind_meta_max_wrap');
      var maxEl = document.getElementById('m_ind_meta_val_max');
      if (!opEl || !valEl) return;
      var sinMeta = opEl.value === 'none';
      var esRango = opEl.value === 'between';
      valEl.disabled = sinMeta;
      valEl.placeholder = sinMeta ? 'Sin meta' : (esRango ? 'Ej. 95' : '');
      if (lblEl) lblEl.textContent = esRango ? 'Meta mínima' : 'Valor meta';
      if (maxWrap) maxWrap.hidden = !esRango;
      if (maxEl) {
        maxEl.disabled = !esRango;
        if (!esRango) maxEl.value = '';
      }
    }

    function resetModalFields() {
      var defaults = {
        m_ind_nombre: '',
        m_ind_objetivo: '',
        m_ind_tipo: 'porcentaje',
        m_ind_num: '',
        m_ind_den: '',
        m_ind_libre: '',
        m_ind_unidad: '%',
        m_ind_meta_op: 'none',
        m_ind_meta_val: '',
        m_ind_meta_val_max: '',
        m_ind_freq: 'mensual',
        m_ind_resp: '',
      };
      Object.keys(defaults).forEach(function (fid) {
        var fn = document.getElementById(fid);
        if (fn) fn.value = defaults[fid];
      });
      modalAreas = [];
      if (mAreasInput) mAreasInput.value = '';
      renderModalAreas();
      cargarConfigFormulaModal({});
    }

    function showIndStatus(msg) {
      if (!statusBox) return;
      statusBox.textContent = msg;
      statusBox.hidden = false;
    }

    ['m_ind_tipo', 'm_ind_num', 'm_ind_den', 'm_ind_libre'].forEach(function (id) {
      var node = document.getElementById(id);
      if (node) {
        node.addEventListener('input', updateModalPreview);
        node.addEventListener('change', updateModalPreview);
      }
    });
    var metaOpNode = document.getElementById('m_ind_meta_op');
    if (metaOpNode) {
      metaOpNode.addEventListener('change', syncModalMetaInput);
    }

    function openCreateIndModal() {
      if (!modal) return;
      editingIndex = null;
      resetModalFields();
      if (errBox) { errBox.hidden = true; errBox.textContent = ''; }
      if (sharedWarnBox) { sharedWarnBox.hidden = true; sharedWarnBox.textContent = ''; }
      if (modalTitleText) modalTitleText.textContent = 'Nuevo Indicador de Gestión';
      if (saveModalLabel) saveModalLabel.textContent = 'Crear y vincular';
      syncModalMetaInput();
      updateModalPreview();
      modal.hidden = false;
    }

    function openEditIndModal(idx) {
      if (!modal) return;
      var item = selectedInds[idx];
      if (!item) return;
      editingIndex = idx;
      var setVal = function (id, val) {
        var node = document.getElementById(id);
        if (node) node.value = val !== undefined && val !== null ? String(val) : '';
      };
      setVal('m_ind_nombre', item.nombre || '');
      setVal('m_ind_objetivo', item.objetivo || '');
      setVal('m_ind_tipo', item.tipo_calculo || 'porcentaje');
      setVal('m_ind_num', item.etiqueta_numerador || '');
      setVal('m_ind_den', item.etiqueta_denominador || '');
      setVal('m_ind_libre', item.formula_texto || '');
      setVal('m_ind_unidad', item.unidad || '');
      setVal('m_ind_meta_op', item.meta_operador || 'none');
      setVal('m_ind_meta_val', item.meta_valor || '');
      setVal('m_ind_meta_val_max', item.meta_valor_max || '');
      setVal('m_ind_freq', item.frecuencia || 'mensual');
      setVal('m_ind_resp', item.responsable_cargo || '');
      modalAreas = Array.isArray(item.areas_medicion)
        ? item.areas_medicion.map(function (a) {
            return typeof a === 'string'
              ? { nombre: a, meta_operador: '', meta_valor: null, meta_valor_max: null, umbral_amarillo: null, umbral_amarillo_max: null }
              : Object.assign({}, a);
          })
        : [];
      if (mAreasInput) mAreasInput.value = '';
      renderModalAreas();
      cargarConfigFormulaModal(item.config_formula || {});

      if (errBox) { errBox.hidden = true; errBox.textContent = ''; }
      if (sharedWarnBox) {
        var otrosDprs = (Array.isArray(item.dprs_codigos) ? item.dprs_codigos : []).filter(function (cod) {
          return String(cod || '').trim().toUpperCase() !== docCodigoActual;
        });
        var compartido = otrosDprs.length > 0 || Number(item.usos_count || 0) > 1;
        if (compartido) {
          var detalle = otrosDprs.length
            ? (' (' + otrosDprs.join(', ') + ')')
            : '';
          sharedWarnBox.textContent = 'Este indicador también está vinculado en otros DPRs' + detalle + '. Los cambios actualizarán su definición en el catálogo compartido.';
          sharedWarnBox.hidden = false;
        } else {
          sharedWarnBox.hidden = true;
          sharedWarnBox.textContent = '';
        }
      }
      if (modalTitleText) modalTitleText.textContent = 'Editar Indicador de Gestión';
      if (saveModalLabel) saveModalLabel.textContent = 'Guardar cambios';
      syncModalMetaInput();
      updateModalPreview();
      modal.hidden = false;
    }

    function closeIndModal() {
      if (modal) modal.hidden = true;
      editingIndex = null;
    }

    if (openModalBtn) openModalBtn.addEventListener('click', openCreateIndModal);
    if (closeModalBtn) closeModalBtn.addEventListener('click', closeIndModal);
    if (cancelModalBtn) cancelModalBtn.addEventListener('click', closeIndModal);
    if (modal) {
      modal.addEventListener('click', function (ev) {
        if (ev.target === modal) closeIndModal();
      });
    }
    document.addEventListener('keydown', function (ev) {
      if (ev.key === 'Escape' && modal && !modal.hidden) {
        closeIndModal();
      }
    });

    if (saveModalBtn && (apiCrearUrl || apiEditarTpl)) {
      saveModalBtn.addEventListener('click', function () {
        var isEdit = editingIndex !== null;
        var editIdx = editingIndex;
        var target = isEdit ? selectedInds[editIdx] : null;
        var url = isEdit
          ? apiEditarTpl.replace('00000000-0000-0000-0000-000000000000', encodeURIComponent((target && target.uuid) || ''))
          : apiCrearUrl;
        if (!url) return;

        if (mAreasInput && mAreasInput.value.trim()) {
          addModalArea(mAreasInput.value);
          mAreasInput.value = '';
        }
        var payload = {
          nombre: (document.getElementById('m_ind_nombre') || {}).value || '',
          objetivo: (document.getElementById('m_ind_objetivo') || {}).value || '',
          tipo_calculo: (document.getElementById('m_ind_tipo') || {}).value || 'porcentaje',
          etiqueta_numerador: (document.getElementById('m_ind_num') || {}).value || '',
          etiqueta_denominador: (document.getElementById('m_ind_den') || {}).value || '',
          formula_texto: (document.getElementById('m_ind_libre') || {}).value || '',
          config_formula: leerConfigFormulaModal(),
          unidad: (document.getElementById('m_ind_unidad') || {}).value || '',
          meta_operador: (document.getElementById('m_ind_meta_op') || {}).value || 'none',
          meta_valor: (document.getElementById('m_ind_meta_val') || {}).value || '',
          meta_valor_max: (document.getElementById('m_ind_meta_val_max') || {}).value || '',
          areas_medicion: modalAreas,
          frecuencia: (document.getElementById('m_ind_freq') || {}).value || 'mensual',
          responsable_cargo: (document.getElementById('m_ind_resp') || {}).value || '',
        };
        if (!isEdit) {
          payload.departamento_id = deptoId || '';
        }

        saveModalBtn.disabled = true;
        fetch(url, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': csrfToken,
            'X-Requested-With': 'XMLHttpRequest',
          },
          body: JSON.stringify(payload),
        })
          .then(function (r) {
            return r.text().then(function (txt) {
              var d = null;
              try { d = txt ? JSON.parse(txt) : null; } catch (e) { d = null; }
              return { ok: r.ok, status: r.status, data: d };
            });
          })
          .then(function (res) {
            saveModalBtn.disabled = false;
            if (!res.ok || !res.data || !res.data.indicador) {
              if (errBox) {
                errBox.textContent = (res.data && res.data.error) || (
                  isEdit ? 'No se pudo actualizar el indicador.' : 'No se pudo crear el indicador.'
                );
                errBox.hidden = false;
                errBox.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
              }
              return;
            }
            var ind = res.data.indicador;
            if (isEdit && target) {
              var resolvedIdx = selectedInds.indexOf(target);
              if (resolvedIdx === -1 && editIdx !== null && selectedInds[editIdx] && selectedInds[editIdx].uuid === target.uuid) {
                resolvedIdx = editIdx;
              }
              if (resolvedIdx !== -1) {
                selectedInds[resolvedIdx] = {
                  indicador_id: ind.id,
                  uuid: ind.uuid || target.uuid || '',
                  nombre: ind.nombre,
                  objetivo: ind.objetivo,
                  tipo_calculo: ind.tipo_calculo || 'porcentaje',
                  etiqueta_numerador: ind.etiqueta_numerador || '',
                  etiqueta_denominador: ind.etiqueta_denominador || '',
                  formula_texto: ind.formula_texto || '',
                  formula_legible: ind.formula_legible,
                  config_formula: ind.config_formula || {},
                  unidad: ind.unidad || '',
                  meta_operador: ind.meta_operador || 'none',
                  meta_valor: ind.meta_valor !== undefined && ind.meta_valor !== null ? String(ind.meta_valor) : '',
                  meta_valor_max: ind.meta_valor_max !== undefined && ind.meta_valor_max !== null ? String(ind.meta_valor_max) : '',
                  areas_medicion: Array.isArray(ind.areas_medicion) ? ind.areas_medicion.slice() : [],
                  nombres_areas: Array.isArray(ind.nombres_areas) ? ind.nombres_areas.slice() : [],
                  meta_display: ind.meta_display || '',
                  frecuencia: ind.frecuencia || 'mensual',
                  frecuencia_display: ind.frecuencia_display || 'Mensual',
                  responsable_cargo: ind.responsable_cargo || '',
                  usos_count: ind.usos_count !== undefined ? ind.usos_count : target.usos_count,
                  dprs_codigos: Array.isArray(ind.dprs_codigos) ? ind.dprs_codigos.slice() : (target.dprs_codigos || []),
                  puede_editar: ind.puede_editar !== undefined ? Boolean(ind.puede_editar) : true,
                  frecuencia_override: target.frecuencia_override || '',
                  responsable_override: target.responsable_override || '',
                  meta_valor_override: target.meta_valor_override || '',
                };
                renderSelectedIndicators();
              }
              if (editingIndex === editIdx) closeIndModal();
              showIndStatus('Indicador actualizado. Recuerda guardar el borrador para regenerar el PDF SGC-FOR-017.');
            } else {
              addIndicatorFromCatalog(ind);
              resetModalFields();
              closeIndModal();
            }
          })
          .catch(function () {
            saveModalBtn.disabled = false;
            if (errBox) {
              errBox.textContent = 'Error de conexión al guardar el indicador.';
              errBox.hidden = false;
              errBox.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
            }
          });
      });
    }

    // 6. Serializar payload completo antes de enviar al backend (+ validación de enlaces en enviar)
    var lastSubmitAction = '';
    form.querySelectorAll('button[type="submit"][name="accion"]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        lastSubmitAction = btn.value || '';
      });
    });

    // 6b. Tablero interactivo de Responsables <-> Actividades (PC Drag & Drop + Táctil)
    var orgWs = document.getElementById('org-workspace');
    var paletteChipsEl = document.getElementById('dpr-resp-palette-chips');
    var enlaceStatusEl = document.getElementById('dpr-enlace-status');
    var respBoardEl = document.getElementById('dpr-resp-board');
    var respNewInput = document.getElementById('dpr-resp-new-input');
    var respNewAddBtn = document.getElementById('dpr-resp-new-add');
    var respDupAlert = document.getElementById('dpr-resp-dup-alert');
    var toggleDecChk = document.getElementById('dpr-toggle-decisiones');
    var manualDetailsEl = document.getElementById('dpr-resp-manual-details');
    var stickyLinksPillEl = document.getElementById('dpr-sticky-links-pill');
    var dirtyIndicatorEl = document.getElementById('dpr-dirty-indicator');
    var saveDraftBtnEl = document.getElementById('dpr-btn-save-draft');
    var stickyBarEl = document.getElementById('dpr-sticky-actions');
    var stickyToggleEl = document.getElementById('dpr-sticky-toggle');
    var stickySentinelEl = document.getElementById('dpr-sticky-sentinel');
    var isStickyMode = true;
    var userExpandedSticky = false;
    var hasInitStickyObs = false;
    var animSeq = 0;
    var animTimers = [];
    var prefersReducedMotion = Boolean(
      root.matchMedia && root.matchMedia('(prefers-reduced-motion: reduce)').matches
    );
    function clearStickyAnim() {
      for (var ti = 0; ti < animTimers.length; ti++) {
        clearTimeout(animTimers[ti]);
      }
      animTimers = [];
      if (!stickyBarEl) return;
      stickyBarEl.style.width = '';
      stickyBarEl.style.height = '';
      stickyBarEl.style.transition = '';
      stickyBarEl.classList.remove('is-animating', 'is-content-hidden', 'is-content-reveal');
    }
    function updateStickyToggleMeta(collapsed) {
      if (!stickyToggleEl) return;
      stickyToggleEl.setAttribute('aria-expanded', String(!collapsed));
      var lbl = collapsed ? 'Desplegar barra de acciones' : 'Colapsar a la derecha';
      stickyToggleEl.title = lbl;
      stickyToggleEl.setAttribute('aria-label', lbl);
    }
    function applyStickyClassesInstant(sticky, collapsed) {
      if (!stickyBarEl) return;
      stickyBarEl.classList.toggle('is-sticky', Boolean(sticky));
      stickyBarEl.classList.toggle('is-collapsed', Boolean(sticky && collapsed));
      updateStickyToggleMeta(Boolean(sticky && collapsed));
    }
    function syncStickyBarState(animate) {
      if (!stickyBarEl) return;
      var wasCollapsed = stickyBarEl.classList.contains('is-collapsed');
      var targetSticky = Boolean(isStickyMode);
      var targetCollapsed = Boolean(targetSticky && !userExpandedSticky);

      if (!animate || prefersReducedMotion || wasCollapsed === targetCollapsed) {
        animSeq += 1;
        clearStickyAnim();
        applyStickyClassesInstant(targetSticky, targetCollapsed);
        return;
      }

      var seq = ++animSeq;
      var startRect = stickyBarEl.getBoundingClientRect();
      clearStickyAnim();

      if (wasCollapsed && !targetCollapsed) {
        // Desplegar: 1) Ancho -> 2) Alto -> 3) Contenido en cascada
        applyStickyClassesInstant(targetSticky, false);
        var targetRect = stickyBarEl.getBoundingClientRect();
        var targetW = Math.ceil(targetRect.width);
        var targetH = Math.ceil(targetRect.height);

        stickyBarEl.classList.add('is-animating', 'is-content-hidden');
        stickyBarEl.style.width = Math.ceil(startRect.width) + 'px';
        stickyBarEl.style.height = Math.ceil(startRect.height) + 'px';
        void stickyBarEl.offsetWidth;

        stickyBarEl.style.transition =
          'width 240ms cubic-bezier(0.22, 1, 0.36, 1) 0ms, ' +
          'border-radius 240ms ease 0ms, ' +
          'height 190ms cubic-bezier(0.22, 1, 0.36, 1) 170ms, ' +
          'padding 190ms ease 170ms';
        requestAnimationFrame(function () {
          if (seq !== animSeq) return;
          stickyBarEl.style.width = targetW + 'px';
          stickyBarEl.style.height = targetH + 'px';
        });

        animTimers.push(setTimeout(function () {
          if (seq !== animSeq) return;
          stickyBarEl.classList.remove('is-content-hidden');
          stickyBarEl.classList.add('is-content-reveal');
        }, 290));

        animTimers.push(setTimeout(function () {
          if (seq !== animSeq) return;
          clearStickyAnim();
        }, 560));
      } else {
        // Colapsar: 1) Ocultar contenido -> 2) Alto -> 3) Ancho -> mostrar círculos
        stickyBarEl.style.width = Math.ceil(startRect.width) + 'px';
        stickyBarEl.style.height = Math.ceil(startRect.height) + 'px';
        stickyBarEl.classList.add('is-animating', 'is-content-hidden');
        updateStickyToggleMeta(true);

        animTimers.push(setTimeout(function () {
          if (seq !== animSeq) return;
          stickyBarEl.style.width = '';
          stickyBarEl.style.height = '';
          applyStickyClassesInstant(true, true);
          var colRect = stickyBarEl.getBoundingClientRect();
          var colW = Math.ceil(colRect.width);
          var colH = Math.ceil(colRect.height);

          stickyBarEl.style.width = Math.ceil(startRect.width) + 'px';
          stickyBarEl.style.height = Math.ceil(startRect.height) + 'px';
          void stickyBarEl.offsetWidth;

          stickyBarEl.style.transition =
            'height 170ms cubic-bezier(0.4, 0, 0.2, 1) 0ms, ' +
            'padding 170ms ease 0ms, ' +
            'width 240ms cubic-bezier(0.4, 0, 0.2, 1) 110ms, ' +
            'border-radius 240ms ease 110ms';
          requestAnimationFrame(function () {
            if (seq !== animSeq) return;
            stickyBarEl.style.height = colH + 'px';
            stickyBarEl.style.width = colW + 'px';
          });
        }, 100));

        animTimers.push(setTimeout(function () {
          if (seq !== animSeq) return;
          stickyBarEl.classList.remove('is-content-hidden');
        }, 300));

        animTimers.push(setTimeout(function () {
          if (seq !== animSeq) return;
          clearStickyAnim();
        }, 490));
      }
    }
    if (stickyToggleEl) {
      stickyToggleEl.addEventListener('click', function () {
        userExpandedSticky = !userExpandedSticky;
        syncStickyBarState(true);
      });
    }
    if (dirtyIndicatorEl) {
      dirtyIndicatorEl.addEventListener('click', function () {
        if (isStickyMode && !userExpandedSticky) {
          userExpandedSticky = true;
          syncStickyBarState(true);
        }
      });
    }
    if (stickySentinelEl && typeof IntersectionObserver !== 'undefined') {
      var scrollRoot = form.closest('.page-content') || null;
      var stickyObserver = new IntersectionObserver(
        function (entries) {
          if (!entries || !entries.length) return;
          if (entries[0].isIntersecting) {
            isStickyMode = false;
            userExpandedSticky = false;
          } else {
            isStickyMode = true;
          }
          var shouldAnim = hasInitStickyObs;
          hasInitStickyObs = true;
          syncStickyBarState(shouldAnim);
        },
        { root: scrollRoot, threshold: 0 }
      );
      stickyObserver.observe(stickySentinelEl);
    }
    var dirtyReady = false;
    var isDirty = false;
    function markFormDirty() {
      if (!dirtyReady || isDirty) return;
      isDirty = true;
      if (dirtyIndicatorEl) {
        dirtyIndicatorEl.classList.add('is-dirty');
        dirtyIndicatorEl.title = 'Cambios sin guardar';
        var txtSpan = dirtyIndicatorEl.querySelector('.dpr-dirty-text');
        if (txtSpan) txtSpan.textContent = 'Cambios sin guardar';
        else dirtyIndicatorEl.textContent = 'Cambios sin guardar';
      }
    }
    setTimeout(function () { dirtyReady = true; }, 150);
    form.addEventListener('input', markFormDirty);
    form.addEventListener('change', markFormDirty);
    if (stickyLinksPillEl) {
      stickyLinksPillEl.addEventListener('click', function () {
        if (enlaceStatusEl) {
          try { enlaceStatusEl.scrollIntoView({ behavior: 'smooth', block: 'center' }); } catch (e) {}
        }
      });
    }
    document.addEventListener('keydown', function (ev) {
      if ((ev.ctrlKey || ev.metaKey) && !ev.altKey && String(ev.key || '').toLowerCase() === 's') {
        ev.preventDefault();
        var modalInd = document.getElementById('dpr-ind-modal');
        if (modalInd && !modalInd.hidden) return;
        if (saveDraftBtnEl && !saveDraftBtnEl.disabled) {
          saveDraftBtnEl.click();
        }
      }
    });
    var duenoInputEl = document.getElementById('id_dueno_proceso');
    var participaListEl = document.getElementById('dpr-participa-list');
    var extraRoles = [];
    var SIGLA_RE_LOCAL = /\s*\(([A-Za-z0-9ÁÉÍÓÚÑáéíóúñ.\-/]{2,12})\)\s*$/;

    function getPoliOrg() {
      return root.PolidocOrganigrama || {};
    }

    function roleKey(nombre) {
      var po = getPoliOrg();
      if (typeof po.normalizeRoleKey === 'function') return po.normalizeRoleKey(nombre);
      var t = String(nombre || '').trim().replace(SIGLA_RE_LOCAL, '');
      try { t = t.normalize('NFD').replace(/[\u0300-\u036f]/g, ''); } catch (e) {}
      return t.toLowerCase().replace(/\s+/g, ' ').trim();
    }

    function roleSigla(nombre) {
      var po = getPoliOrg();
      if (typeof po.extractSigla === 'function') return po.extractSigla(nombre);
      var m = SIGLA_RE_LOCAL.exec(String(nombre || '').trim());
      return m ? m[1].toUpperCase() : '';
    }

    function fmtRanges(pasos) {
      var po = getPoliOrg();
      if (typeof po.formatStepRanges === 'function') return po.formatStepRanges(pasos);
      return (pasos || []).join(', ');
    }

    function cmpStep(a, b) {
      var po = getPoliOrg();
      if (typeof po.compareStepNums === 'function') return po.compareStepNums(a, b);
      return String(a || '').localeCompare(String(b || ''));
    }

    function getFlowchartNodes() {
      if (orgWs && typeof orgWs.__getFlowchartStore === 'function') {
        var st = orgWs.__getFlowchartStore();
        return (st && st.state && st.state.datos && st.state.datos.nodes) || [];
      }
      var flInp = document.getElementById('id_flujograma_json');
      try {
        var parsed = JSON.parse((flInp && flInp.value) || '{}');
        return Array.isArray(parsed.nodes) ? parsed.nodes : [];
      } catch (e) {
        return [];
      }
    }

    function isActivity(n) {
      return Boolean(n && (n.shape === 'rounded' || n.shape === 'rect'));
    }

    function getCatalogEntries() {
      var map = Object.create(null);
      var order = [];
      function register(rawName, source) {
        var nom = String(rawName || '').trim().slice(0, 200);
        var key = roleKey(nom);
        if (!nom || !key) return;
        if (!map[key]) {
          map[key] = { key: key, nombre: nom, fromExtra: source === 'extra', fromBase: source === 'base', fromNode: source === 'node' };
          order.push(key);
        } else {
          if (SIGLA_RE_LOCAL.test(nom) && !SIGLA_RE_LOCAL.test(map[key].nombre)) {
            map[key].nombre = nom;
          }
          if (source === 'extra') map[key].fromExtra = true;
          if (source === 'base') map[key].fromBase = true;
          if (source === 'node') map[key].fromNode = true;
        }
      }
      if (duenoInputEl && duenoInputEl.value.trim()) register(duenoInputEl.value, 'base');
      collectParticipa().forEach(function (p) { register(p, 'base'); });
      extraRoles.forEach(function (r) { register(r, 'extra'); });
      getFlowchartNodes().forEach(function (n) {
        if (Array.isArray(n.responsables)) {
          n.responsables.forEach(function (r) { register(r, 'node'); });
        }
      });
      return order.map(function (k) { return map[k]; });
    }

    function getCatalogNames() {
      return getCatalogEntries().map(function (e) { return e.nombre; });
    }

    function showDupAlert(msg, dupKey) {
      if (respDupAlert) {
        respDupAlert.textContent = msg;
        respDupAlert.hidden = false;
      }
      if (dupKey && respBoardEl) {
        var cards = respBoardEl.querySelectorAll('.dpr-resp-card');
        for (var i = 0; i < cards.length; i++) {
          if (cards[i].dataset.roleKey === dupKey) {
            cards[i].classList.add('is-dup-flash');
            try { cards[i].scrollIntoView({ behavior: 'smooth', block: 'nearest' }); } catch (e) {}
            (function (card) {
              setTimeout(function () { card.classList.remove('is-dup-flash'); }, 1800);
            })(cards[i]);
            break;
          }
        }
      }
    }

    function hideDupAlert() {
      if (respDupAlert) {
        respDupAlert.hidden = true;
        respDupAlert.textContent = '';
      }
    }

    function addResponsableCargo(rawName, opts) {
      var nom = String(rawName || '').trim().slice(0, 200);
      var key = roleKey(nom);
      if (!nom || !key) return { ok: false };
      var entries = getCatalogEntries();
      for (var i = 0; i < entries.length; i++) {
        if (entries[i].key === key) {
          if (!opts || !opts.silentAlert) {
            showDupAlert(
              'El cargo "' + entries[i].nombre + '" ya está agregado. Solo necesitas agregarlo una vez y enlazarle los pasos que ejecuta.',
              key
            );
          }
          return { ok: false, duplicate: true, cargo: entries[i].nombre };
        }
      }
      hideDupAlert();
      extraRoles.push(nom);
      renderResponsablesBoard();
      return { ok: true, cargo: nom };
    }

    root.__dprGetResponsablesCatalogo = getCatalogNames;
    root.__dprAddResponsableCargo = addResponsableCargo;

    function shortNodeText(n) {
      var txt = String((n && n.text) || '').replace(/\s+/g, ' ').trim();
      return txt.length > 28 ? txt.slice(0, 27).trim() + '…' : txt;
    }

    function nodeStepLabel(n, idx) {
      var sn = String((n && n.step_num) || '').trim();
      return sn || ('Act. ' + (idx + 1));
    }

    function orderNodesReading(list) {
      var po = getPoliOrg();
      if (typeof po.sortNodesReadingOrder === 'function') {
        return po.sortNodesReadingOrder(list);
      }
      return (list || []).slice().sort(function (a, b) {
        var dy = Number(a.y || 0) - Number(b.y || 0);
        if (dy !== 0) return dy;
        var dx = Number(a.x || 0) - Number(b.x || 0);
        if (dx !== 0) return dx;
        return String(a.id || '').localeCompare(String(b.id || ''));
      });
    }

    function getMissingActivities() {
      return orderNodesReading(getFlowchartNodes()).filter(function (n) {
        return isActivity(n) && !(Array.isArray(n.responsables) && n.responsables.length);
      });
    }

    function renderResponsablesBoard() {
      var entries = getCatalogEntries();
      var readingOrder = orderNodesReading(getFlowchartNodes());
      var orderIdx = Object.create(null);
      readingOrder.forEach(function (n, idx) {
        orderIdx[n.id] = idx;
      });
      var allNodes = readingOrder.slice().sort(function (a, b) {
        var sa = String(a.step_num || '').trim();
        var sb = String(b.step_num || '').trim();
        if (sa && sb) return cmpStep(sa, sb);
        if (sa) return -1;
        if (sb) return 1;
        return (orderIdx[a.id] || 0) - (orderIdx[b.id] || 0);
      });
      var showDec = Boolean(toggleDecChk && toggleDecChk.checked);
      var linkableNodes = allNodes.filter(function (n) {
        return isActivity(n) || (showDec && n.shape === 'diamond');
      });
      var activities = allNodes.filter(isActivity);
      var missing = activities.filter(function (n) {
        return !(Array.isArray(n.responsables) && n.responsables.length);
      });
      var hasLinkedResps = allNodes.some(function (n) {
        return Array.isArray(n.responsables) && n.responsables.length > 0;
      });
      if (manualDetailsEl) {
        manualDetailsEl.hidden = hasLinkedResps;
      }
      if (stickyLinksPillEl) {
        if (!activities.length) {
          stickyLinksPillEl.hidden = true;
        } else if (missing.length > 0) {
          stickyLinksPillEl.hidden = false;
          stickyLinksPillEl.className = 'dpr-sticky-links-pill is-warn';
          stickyLinksPillEl.textContent = '⚠ ' + missing.length + ' sin responsable';
          stickyLinksPillEl.title = 'Ir al tablero de responsables';
        } else {
          stickyLinksPillEl.hidden = false;
          stickyLinksPillEl.className = 'dpr-sticky-links-pill is-ok';
          stickyLinksPillEl.textContent = '✓ ' + activities.length + '/' + activities.length + ' enlazadas';
          stickyLinksPillEl.title = 'Todas las actividades tienen responsable';
        }
      }

      // 1) Bandeja arrastrable + táctil encima del lienzo
      if (paletteChipsEl) {
        paletteChipsEl.innerHTML = '';
        var activeBrush = (orgWs && typeof orgWs.__getAssignBrushRole === 'function')
          ? orgWs.__getAssignBrushRole()
          : null;
        if (!entries.length) {
          paletteChipsEl.appendChild(el('span', { style: 'font-size:.75rem; color:var(--color-muted);' }, 'Agrega cargos en PARTICIPA o abajo para enlazarlos.'));
        } else {
          entries.forEach(function (entry) {
            var sg = roleSigla(entry.nombre);
            var chip = el('button', {
              type: 'button',
              className: 'dpr-resp-chip' + (activeBrush && roleKey(activeBrush) === entry.key ? ' is-active-brush' : ''),
              draggable: 'true',
              title: 'Arrastra sobre una caja (PC) o toca para activar pincel (teléfono)',
            });
            if (sg) chip.appendChild(el('span', { className: 'dpr-resp-chip-sigla' }, sg));
            var baseNom = entry.nombre.replace(SIGLA_RE_LOCAL, '').trim();
            chip.appendChild(document.createTextNode(baseNom || entry.nombre));
            chip.addEventListener('dragstart', function (ev) {
              if (!ev.dataTransfer) return;
              ev.dataTransfer.setData('application/x-polidoc-role', entry.nombre);
              ev.dataTransfer.effectAllowed = 'copy';
            });
            chip.addEventListener('click', function () {
              if (!orgWs || typeof orgWs.__setAssignBrushRole !== 'function') return;
              var cur = orgWs.__getAssignBrushRole();
              if (cur && roleKey(cur) === entry.key) orgWs.__setAssignBrushRole(null);
              else orgWs.__setAssignBrushRole(entry.nombre);
            });
            paletteChipsEl.appendChild(chip);
          });
        }
      }

      // 2) Barra de estado en vivo
      if (enlaceStatusEl) {
        enlaceStatusEl.innerHTML = '';
        if (!activities.length) {
          enlaceStatusEl.className = 'dpr-enlace-status';
          enlaceStatusEl.textContent = 'Agrega al menos una actividad al flujograma para enlazar responsables.';
        } else if (!missing.length) {
          enlaceStatusEl.className = 'dpr-enlace-status is-ok';
          var okIco = el('i', { className: 'fa-solid fa-circle-check' });
          enlaceStatusEl.appendChild(okIco);
          enlaceStatusEl.appendChild(document.createTextNode(' Todas las actividades (' + activities.length + '/' + activities.length + ') tienen responsable asignado.'));
        } else {
          enlaceStatusEl.className = 'dpr-enlace-status is-warn';
          var warnIco = el('i', { className: 'fa-solid fa-triangle-exclamation' });
          enlaceStatusEl.appendChild(warnIco);
          enlaceStatusEl.appendChild(document.createTextNode(' Faltan ' + missing.length + ' de ' + activities.length + ' actividad(es) por enlazar: '));
          missing.forEach(function (n, idx) {
            var lbl = (n.step_num ? 'Paso ' + n.step_num : 'Sin Nº') + (shortNodeText(n) ? ' · ' + shortNodeText(n) : '');
            var btn = el('button', { type: 'button', className: 'dpr-missing-pill', title: 'Enfocar en el diagrama' }, lbl);
            btn.addEventListener('click', function () {
              if (orgWs && typeof orgWs.__focusNode === 'function') orgWs.__focusNode(n.id);
            });
            enlaceStatusEl.appendChild(btn);
          });
        }
      }

      // 3) Tarjetas interactivas por cargo único
      if (respBoardEl) {
        respBoardEl.innerHTML = '';
        if (!entries.length) {
          respBoardEl.appendChild(
            el('div', { style: 'font-size:.82rem; color:var(--color-muted); padding:.5rem;' }, 'Aún no hay cargos cargados. Llena el Dueño / PARTICIPA arriba o agrega un cargo único aquí.')
          );
          return;
        }
        entries.forEach(function (entry) {
          var assignedNodes = allNodes.filter(function (n) {
            return Array.isArray(n.responsables) && n.responsables.some(function (r) { return roleKey(r) === entry.key; });
          });
          var pasosList = assignedNodes
            .map(function (n) { return String(n.step_num || '').trim(); })
            .filter(Boolean);
          var rangosTxt = fmtRanges(pasosList);
          var resumenTxt = assignedNodes.length
            ? (rangosTxt ? ((pasosList.length === 1 ? 'paso ' : 'pasos ') + rangosTxt) : (assignedNodes.length + ' figura(s) sin número'))
            : 'Sin pasos asignados';

          var card = el('div', { className: 'dpr-resp-card', 'data-role-key': entry.key });
          var head = el('div', { className: 'dpr-resp-card-head' });
          var headInfo = el('div');
          var sg = roleSigla(entry.nombre);
          var titulo = (sg && !SIGLA_RE_LOCAL.test(entry.nombre)) ? (entry.nombre + ' (' + sg + ')') : entry.nombre;
          headInfo.appendChild(el('div', { className: 'dpr-resp-card-title' }, titulo));
          headInfo.appendChild(el('div', { className: 'dpr-resp-card-range' }, resumenTxt));
          head.appendChild(headInfo);

          if (entry.fromExtra && !entry.fromBase && !entry.fromNode) {
            var rmBtn = el('button', { type: 'button', className: 'btn btn--ghost btn--xs', title: 'Quitar cargo' });
            rmBtn.appendChild(el('i', { className: 'fa-solid fa-xmark' }));
            rmBtn.addEventListener('click', function () {
              extraRoles = extraRoles.filter(function (r) { return roleKey(r) !== entry.key; });
              renderResponsablesBoard();
            });
            head.appendChild(rmBtn);
          }
          card.appendChild(head);

          var stepsBox = el('div', { className: 'dpr-resp-card-steps' });
          linkableNodes.forEach(function (n, idx) {
            var linked = Array.isArray(n.responsables) && n.responsables.some(function (r) { return roleKey(r) === entry.key; });
            var isDec = n.shape === 'diamond';
            var chip = el('button', {
              type: 'button',
              className: 'dpr-step-toggle' + (linked ? ' is-linked' : '') + (isDec ? ' is-decision' : ''),
              draggable: 'true',
              title: (isDec ? 'Decisión (opcional): ' : 'Actividad: ') + (n.text || ''),
            });
            if (linked) chip.appendChild(el('i', { className: 'fa-solid fa-check' }));
            else if (isDec) chip.appendChild(el('i', { className: 'fa-solid fa-diamond', style: 'font-size:.62rem; color:#CA8A04;' }));
            chip.appendChild(document.createTextNode((n.step_num ? '#' + n.step_num : nodeStepLabel(n, idx))));
            chip.addEventListener('click', function () {
              if (orgWs && typeof orgWs.__toggleNodeRole === 'function') {
                orgWs.__toggleNodeRole(n.id, entry.nombre);
              }
            });
            chip.addEventListener('dragstart', function (ev) {
              if (!ev.dataTransfer) return;
              ev.dataTransfer.setData('application/x-polidoc-step', n.id);
              ev.dataTransfer.effectAllowed = 'copy';
            });
            stepsBox.appendChild(chip);
          });
          card.appendChild(stepsBox);

          card.addEventListener('dragover', function (ev) {
            if (!ev.dataTransfer) return;
            var types = Array.prototype.slice.call(ev.dataTransfer.types || []);
            if (types.indexOf('application/x-polidoc-step') === -1) return;
            ev.preventDefault();
            ev.dataTransfer.dropEffect = 'copy';
            card.classList.add('is-drop-over');
          });
          card.addEventListener('dragleave', function (ev) {
            if (!ev.relatedTarget || !card.contains(ev.relatedTarget)) card.classList.remove('is-drop-over');
          });
          card.addEventListener('drop', function (ev) {
            card.classList.remove('is-drop-over');
            if (!ev.dataTransfer) return;
            var nodeId = ev.dataTransfer.getData('application/x-polidoc-step');
            if (!nodeId) return;
            ev.preventDefault();
            if (orgWs && typeof orgWs.__toggleNodeRole === 'function') {
              orgWs.__toggleNodeRole(nodeId, entry.nombre, true);
            }
          });

          respBoardEl.appendChild(card);
        });
      }
    }

    if (respNewAddBtn) {
      respNewAddBtn.addEventListener('click', function () {
        if (!respNewInput) return;
        var res = addResponsableCargo(respNewInput.value);
        if (res.ok) respNewInput.value = '';
        respNewInput.focus();
      });
    }
    if (respNewInput) {
      respNewInput.addEventListener('keydown', function (ev) {
        if (ev.key === 'Enter') {
          ev.preventDefault();
          var res = addResponsableCargo(respNewInput.value);
          if (res.ok) respNewInput.value = '';
        }
      });
    }
    if (toggleDecChk) toggleDecChk.addEventListener('change', renderResponsablesBoard);
    if (duenoInputEl) duenoInputEl.addEventListener('input', renderResponsablesBoard);
    if (participaListEl) {
      var checkParticipaDupAndRender = function () {
        var vals = collectParticipa();
        var seen = Object.create(null);
        var dupName = '';
        for (var i = 0; i < vals.length; i++) {
          var k = roleKey(vals[i]);
          if (k && seen[k]) {
            dupName = vals[i];
            break;
          }
          if (k) seen[k] = true;
        }
        if (dupName) {
          showDupAlert(
            'El cargo "' + dupName + '" está repetido en PARTICIPA. Solo necesitas agregarlo una vez y enlazarle sus pasos.',
            roleKey(dupName)
          );
        } else {
          hideDupAlert();
        }
        renderResponsablesBoard();
      };
      participaListEl.addEventListener('input', checkParticipaDupAndRender);
      participaListEl.addEventListener('click', function () {
        setTimeout(checkParticipaDupAndRender, 0);
      });
    }
    if (orgWs) {
      orgWs.addEventListener('dpr:flowchart-changed', function () {
        markFormDirty();
        renderResponsablesBoard();
      });
      orgWs.addEventListener('dpr:brush-changed', renderResponsablesBoard);
    }
    setTimeout(renderResponsablesBoard, 0);

    form.addEventListener('submit', function (ev) {
      var ws = document.getElementById('org-workspace');
      if (ws && typeof ws.__syncFlowchartInput === 'function') {
        ws.__syncFlowchartInput();
      }
      var submitAction = (ev.submitter && ev.submitter.name === 'accion')
        ? ev.submitter.value
        : lastSubmitAction;
      if (submitAction === 'enviar') {
        var missingActs = getMissingActivities();
        if (missingActs.length > 0) {
          ev.preventDefault();
          renderResponsablesBoard();
          if (enlaceStatusEl) {
            enlaceStatusEl.className = 'dpr-enlace-status is-warn';
            var lead = el('strong', null, 'No puedes enviar a revisión todavía: ');
            enlaceStatusEl.insertBefore(lead, enlaceStatusEl.firstChild);
            try { enlaceStatusEl.scrollIntoView({ behavior: 'smooth', block: 'center' }); } catch (e) {}
          }
          return;
        }
      }
      var flujoRaw = {};
      var flujoInput = document.getElementById('id_flujograma_json');
      try {
        flujoRaw = JSON.parse((flujoInput && flujoInput.value) || '{}');
      } catch (e) {
        flujoRaw = {};
      }

      var cargosCollect = function () {
        if (chkAfectaTodos && chkAfectaTodos.checked) return [];
        if (cargoManual && cargoManual.value.trim()) {
          addCargo(cargoManual.value);
          cargoManual.value = '';
        }
        return Object.keys(selectedCargos).map(function (k) { return selectedCargos[k]; });
      };

      var payload = {
        schema_version: 1,
        tipo_proceso: (document.getElementById('id_tipo_proceso') || {}).value || 'no_contratado',
        dueno_proceso: (document.getElementById('id_dueno_proceso') || {}).value || '',
        participa: collectParticipa(),
        cliente: (document.getElementById('id_cliente') || {}).value || '',
        objetivo_general: (document.getElementById('id_objetivo_general') || {}).value || '',
        alcance: (document.getElementById('id_alcance') || {}).value || '',
        entradas_sipoc: collectSipoc(),
        flujograma: flujoRaw,
        responsables_proceso: (
          Array.isArray(flujoRaw.nodes) &&
          flujoRaw.nodes.some(function (n) { return Array.isArray(n.responsables) && n.responsables.length > 0; })
        ) ? [] : collectResponsables(),
        salidas_proceso: (document.getElementById('id_salidas_proceso') || {}).value || '',
        receptores_proceso: (document.getElementById('id_receptores_proceso') || {}).value || '',
        recursos: (document.getElementById('id_recursos') || {}).value || '',
        cargos_afectados: cargosCollect(),
        riesgos: collectRiesgos(),
        oportunidades: collectOportunidades(),
        informacion_documentada_extra: collectInfoExtra(),
        interaccion_procesos: (document.getElementById('id_interaccion_procesos') || {}).value || 'Todos los procesos interactúan',
        indicadores_vinc: selectedInds.map(function (it, i) {
          return {
            indicador_id: it.indicador_id,
            orden: i,
            frecuencia_override: it.frecuencia_override || '',
            responsable_override: it.responsable_override || '',
            meta_valor_override: it.meta_valor_override || null,
          };
        }),
        firmas: (function () {
          var f = Object.assign({}, initialDatos.firmas || {});
          var elabNom = document.getElementById('id_elaborado_nombre');
          var elabCar = document.getElementById('id_elaborado_cargo');
          if (elabNom) f.elaborado_nombre = elabNom.value.trim();
          if (elabCar) f.elaborado_cargo = elabCar.value.trim();
          return f;
        })(),
      };

      var outInput = document.getElementById('id_datos_dpr_json');
      if (outInput) outInput.value = JSON.stringify(payload);
    });

    // 7. Selector con tags para Cargos afectados (catálogo + entrada manual) + "Todos los cargos"
    var chkAfectaTodos = document.getElementById('id_afecta_todos');
    var cargoSelect = document.getElementById('dpr-cargo-select');
    var cargoManual = document.getElementById('dpr-cargo-manual');
    var cargoAddBtn = document.getElementById('dpr-cargo-add-manual');
    var cargoTags = document.getElementById('dpr-cargo-tags');
    var cargoHidden = document.getElementById('dpr-cargo-hidden');
    var initialCargos = readJsonScript('dpr-initial-cargos-afectados', []);
    var selectedCargos = {}; // clave normalizada -> nombre visible

    function addCargo(rawCargo) {
      var nombre = String(rawCargo || '').trim().slice(0, 200);
      if (!nombre) return false;
      var key = nombre.toLocaleLowerCase();
      if (selectedCargos[key]) return false;
      selectedCargos[key] = nombre;
      renderCargos();
      return true;
    }

    function renderCargos() {
      if (!cargoTags || !cargoHidden) return;
      cargoTags.innerHTML = '';
      cargoHidden.innerHTML = '';
      Object.keys(selectedCargos).forEach(function (key) {
        var cargoNombre = selectedCargos[key];
        var tag = el('span', { className: 'depto-tag' }, cargoNombre);
        var btnRm = el('button', {
          type: 'button',
          className: 'depto-tag-remove',
          title: 'Quitar',
          'aria-label': 'Quitar cargo',
        });
        btnRm.appendChild(el('i', { className: 'fa-solid fa-xmark' }));
        btnRm.addEventListener('click', function () {
          delete selectedCargos[key];
          renderCargos();
        });
        tag.appendChild(btnRm);
        cargoTags.appendChild(tag);
        cargoHidden.appendChild(el('input', {
          type: 'hidden',
          name: 'cargos_afectados',
          value: cargoNombre,
        }));
      });
    }

    if (cargoSelect || cargoManual) {
      if (Array.isArray(initialCargos)) {
        initialCargos.forEach(function (rawCargo) {
          var nombre = String(rawCargo || '').trim().slice(0, 200);
          if (nombre) selectedCargos[nombre.toLocaleLowerCase()] = nombre;
        });
      }
      if (cargoSelect) {
        cargoSelect.addEventListener('change', function () {
          addCargo(cargoSelect.value);
          cargoSelect.value = '';
        });
      }
      var addManualCargo = function () {
        if (!cargoManual) return;
        addCargo(cargoManual.value);
        cargoManual.value = '';
        cargoManual.focus();
      };
      if (cargoAddBtn) {
        cargoAddBtn.addEventListener('click', addManualCargo);
      }
      if (cargoManual) {
        cargoManual.addEventListener('keydown', function (ev) {
          if (ev.key === 'Enter') {
            ev.preventDefault();
            addManualCargo();
          }
        });
      }
      renderCargos();
    }

    if (chkAfectaTodos && (cargoSelect || cargoManual)) {
      var syncAfectaTodos = function () {
        var dis = Boolean(chkAfectaTodos.checked);
        if (dis) {
          selectedCargos = {};
          renderCargos();
          if (cargoSelect) cargoSelect.value = '';
          if (cargoManual) cargoManual.value = '';
        }
        if (cargoSelect) cargoSelect.disabled = dis;
        if (cargoManual) cargoManual.disabled = dis;
        if (cargoAddBtn) cargoAddBtn.disabled = dis;
      };
      chkAfectaTodos.addEventListener('change', syncAfectaTodos);
      if (chkAfectaTodos.checked) syncAfectaTodos();
    }
  }

  document.addEventListener('DOMContentLoaded', init);
})(window);
