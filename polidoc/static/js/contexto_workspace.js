(function () {
  'use strict';

  var initialEl = document.getElementById('ctx-initial-data');
  var catEl = document.getElementById('ctx-catalogos-data');
  var urlsEl = document.getElementById('ctx-urls-data');
  if (!initialEl || !catEl || !urlsEl) return;

  var state = JSON.parse(initialEl.textContent);
  var cat = JSON.parse(catEl.textContent);
  var urls = JSON.parse(urlsEl.textContent);
  var puedeEditar = Boolean(window.CTX_PUEDE_EDITAR);
  var activeTab = 'porter';
  var dirty = { factores: false, riesgos: false, planes: false };
  var savingInProgress = false;
  var openGuides = {};
  var refTablasAbiertas = false;

  function hasUnsavedChanges() {
    return Boolean(dirty.factores || dirty.riesgos || dirty.planes);
  }

  function getCsrfToken() {
    var cookies = document.cookie ? document.cookie.split(';') : [];
    for (var i = 0; i < cookies.length; i++) {
      var c = cookies[i].trim();
      if (c.indexOf('csrftoken=') === 0) {
        return decodeURIComponent(c.substring(10));
      }
    }
    var inp = document.querySelector('input[name="csrfmiddlewaretoken"]');
    return inp ? inp.value : '';
  }

  function esc(txt) {
    if (txt === null || txt === undefined) return '';
    if (typeof window.escapeHtml === 'function') {
      return window.escapeHtml(String(txt));
    }
    return String(txt)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function setStatus(msg, esError) {
    var el = document.getElementById('ctx-status-msg');
    if (!el) return;
    el.textContent = msg;
    el.style.color = esError ? '#b91c1c' : 'var(--color-muted)';
  }

  function markDirty(seccion) {
    dirty[seccion] = true;
    setStatus('Hay cambios sin guardar en ' + seccion + '.', false);
  }

  function setSavingState(guardando) {
    savingInProgress = guardando;
    var btnSave = document.getElementById('btn-guardar-activo');
    var btnMeta = document.getElementById('btn-guardar-meta');
    if (btnSave) btnSave.disabled = guardando;
    if (btnMeta) btnMeta.disabled = guardando;
  }

  function postJson(url, payload) {
    return fetch(url, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': getCsrfToken(),
      },
      body: JSON.stringify(payload),
    }).then(function (resp) {
      var ctype = resp.headers.get('content-type') || '';
      if (ctype.indexOf('application/json') === -1) {
        if (resp.redirected || resp.status === 401 || resp.status === 403) {
          throw new Error('Tu sesión expiró o no tienes permisos. Recarga la página e intenta de nuevo.');
        }
        throw new Error('Respuesta inesperada del servidor (HTTP ' + resp.status + ').');
      }
      return resp.json().then(function (data) {
        if (!resp.ok || !data.ok) {
          throw new Error(data.error || 'Error guardando cambios.');
        }
        return data;
      });
    });
  }

  function calcularSeveridadLocal(prob, imp) {
    var p = parseInt(prob, 10);
    var i = parseInt(imp, 10);
    if (!p || !i || !cat.matriz_severidad[p] || !cat.matriz_severidad[p][i]) {
      return { severidad: '', nivel: null };
    }
    return { severidad: cat.matriz_severidad[p][i], nivel: p * i };
  }

  function actualizarContadores() {
    var cntPorter = state.factores.filter(function (f) { return f.herramienta === 'porter'; }).length;
    var cntPestel = state.factores.filter(function (f) { return f.herramienta === 'pestel'; }).length;
    var cntFoda = state.factores.filter(function (f) { return Boolean(f.clasificacion); }).length;
    var cntRiesgos = state.riesgos.length;
    var cntPlanes = state.ptr.length + state.pao.length;

    document.getElementById('cnt-porter').textContent = cntPorter;
    document.getElementById('cnt-pestel').textContent = cntPestel;
    document.getElementById('cnt-foda').textContent = cntFoda;
    document.getElementById('cnt-riesgos').textContent = cntRiesgos;
    document.getElementById('cnt-planes').textContent = cntPlanes;
  }

  function previewCodigosEnVivo() {
    var counters = { F: 0, D: 0, O: 0, A: 0 };
    var ordenPorter = {};
    cat.dimensiones_porter.forEach(function (d, i) { ordenPorter[d.clave] = i; });
    var ordenPestel = {};
    cat.dimensiones_pestel.forEach(function (d, i) { ordenPestel[d.clave] = i; });

    var ordenados = state.factores.slice().sort(function (a, b) {
      var ga = a.herramienta === 'porter' ? 0 : 1;
      var gb = b.herramienta === 'porter' ? 0 : 1;
      if (ga !== gb) return ga - gb;
      var da = a.herramienta === 'porter'
        ? (ordenPorter[a.dimension] !== undefined ? ordenPorter[a.dimension] : 99)
        : (ordenPestel[a.dimension] !== undefined ? ordenPestel[a.dimension] : 99);
      var db = b.herramienta === 'porter'
        ? (ordenPorter[b.dimension] !== undefined ? ordenPorter[b.dimension] : 99)
        : (ordenPestel[b.dimension] !== undefined ? ordenPestel[b.dimension] : 99);
      return da - db;
    });
    ordenados.forEach(function (f) {
      if (Object.prototype.hasOwnProperty.call(counters, f.clasificacion)) {
        counters[f.clasificacion] += 1;
        f.codigo_foda = f.clasificacion + counters[f.clasificacion];
      } else {
        f.codigo_foda = '';
      }
    });
  }

  function renderHerramienta(herramienta, containerId, dimensiones) {
    var container = document.getElementById(containerId);
    if (!container) return;
    var html = '';
    dimensiones.forEach(function (dim) {
      var factoresDim = state.factores.filter(function (f) {
        return f.herramienta === herramienta && f.dimension === dim.clave;
      });
      var guideKey = herramienta + '-' + dim.clave;
      var isGuideOpen = Boolean(openGuides[guideKey]);
      html += '<div class="ctx-dim-card">';
      html += '  <div class="ctx-dim-head">';
      html += '    <h3>' + esc(dim.nombre) + ' <span class="badge badge--secondary">' + factoresDim.length + '</span></h3>';
      html += '    <div style="display:flex; gap:.4rem;">';
      html += '      <button type="button" class="btn btn--ghost btn--sm js-toggle-guide" data-dim="' + esc(dim.clave) + '"><i class="fa-solid fa-circle-question"></i> Guía SGC-IDL-001</button>';
      if (puedeEditar) {
        html += '      <button type="button" class="btn btn--primary btn--sm js-add-factor" data-tool="' + herramienta + '" data-dim="' + esc(dim.clave) + '" data-dimname="' + esc(dim.nombre) + '"><i class="fa-solid fa-plus"></i> Agregar causa</button>';
      }
      html += '    </div>';
      html += '  </div>';
      html += '  <div class="ctx-guide" id="guide-' + esc(guideKey) + '"' + (isGuideOpen ? '' : ' hidden') + '>';
      html += '    <strong>Preguntas orientadoras (SGC-IDL-001):</strong><ul>';
      dim.preguntas.forEach(function (q) { html += '<li>' + esc(q) + '</li>'; });
      html += '    </ul></div>';

      if (!factoresDim.length) {
        html += '<p style="margin:0; font-size:.83rem; color:var(--color-muted);">Sin causas registradas en esta dimensión.</p>';
      } else {
        factoresDim.forEach(function (f) {
          var idxGlobal = state.factores.indexOf(f);
          var badgeCls = f.clasificacion ? ('ctx-code--' + f.clasificacion) : '';
          html += '<div class="ctx-factor-row" data-idx="' + idxGlobal + '">';
          html += '  <select class="form-input form-select js-f-clasif" ' + (puedeEditar ? '' : 'disabled') + '>';
          html += '    <option value="">Sin clasificar</option>';
          html += '    <option value="F"' + (f.clasificacion === 'F' ? ' selected' : '') + '>Fortaleza (F)</option>';
          html += '    <option value="D"' + (f.clasificacion === 'D' ? ' selected' : '') + '>Debilidad (D)</option>';
          html += '    <option value="O"' + (f.clasificacion === 'O' ? ' selected' : '') + '>Oportunidad (O)</option>';
          html += '    <option value="A"' + (f.clasificacion === 'A' ? ' selected' : '') + '>Amenaza (A)</option>';
          html += '  </select>';
          html += '  <span class="ctx-code-badge ' + badgeCls + '">' + esc(f.codigo_foda || '—') + '</span>';
          html += '  <textarea rows="2" class="form-input js-f-desc" placeholder="Describe la causa / hallazgo detectado..." ' + (puedeEditar ? '' : 'disabled') + '>' + esc(f.descripcion) + '</textarea>';
          if (puedeEditar) {
            html += '  <button type="button" class="btn btn--ghost btn--sm js-del-factor" title="Eliminar"><i class="fa-solid fa-trash"></i></button>';
          } else {
            html += '  <span></span>';
          }
          html += '</div>';
        });
      }
      html += '</div>';
    });
    container.innerHTML = html;
  }

  function renderFoda() {
    var container = document.getElementById('tab-foda');
    if (!container) return;
    var grupos = [
      { key: 'F', titulo: 'FORTALEZAS (Factores Internos)', bg: '#dcfce7', fg: '#166534' },
      { key: 'D', titulo: 'DEBILIDADES (Factores Internos)', bg: '#fef3c7', fg: '#92400e' },
      { key: 'O', titulo: 'OPORTUNIDADES (Factores Externos)', bg: '#dbeafe', fg: '#1e40af' },
      { key: 'A', titulo: 'AMENAZAS (Factores Externos)', bg: '#fee2e2', fg: '#991b1b' },
    ];
    var html = '<div class="ctx-foda-grid">';
    grupos.forEach(function (g) {
      var items = state.factores.filter(function (f) { return f.clasificacion === g.key; });
      html += '<div class="ctx-foda-box">';
      html += '  <div class="ctx-foda-box__hd" style="background:' + g.bg + '; color:' + g.fg + ';">';
      html += '    <span>' + esc(g.titulo) + '</span>';
      html += '    <span>' + items.length + '</span>';
      html += '  </div>';
      html += '  <div class="ctx-foda-box__bd">';
      if (!items.length) {
        html += '<p style="margin:0; font-size:.83rem; color:var(--color-muted);">No hay elementos clasificados aún.</p>';
      } else {
        items.forEach(function (it) {
          html += '<div class="ctx-foda-item">';
          html += '  <span class="ctx-code-badge ctx-code--' + g.key + '">' + esc(it.codigo_foda || g.key) + '</span>';
          html += '  <div><div>' + esc(it.descripcion) + '</div><small style="color:var(--color-muted);">' + (it.herramienta === 'porter' ? 'Porter' : 'PESTEL') + ' · ' + esc(it.dimension_nombre || it.dimension) + '</small></div>';
          html += '</div>';
        });
      }
      html += '  </div></div>';
    });
    html += '</div>';
    container.innerHTML = html;
  }

  function renderRiesgos() {
    var container = document.getElementById('tab-riesgos');
    if (!container) return;

    var html = '<div class="ctx-dim-card">';
    html += '<div class="ctx-dim-head"><h3>Análisis de Riesgos (SGC-IDL-002)</h3>';
    html += '<button type="button" class="btn btn--ghost btn--sm" id="btn-toggle-ref-tablas"><i class="fa-solid fa-table"></i> Ver Tablas Oficiales (1-5)</button></div>';
    html += '<div id="ctx-ref-tablas"' + (refTablasAbiertas ? '' : ' hidden') + ' style="margin-bottom:1rem;">';
    html += '<div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(290px, 1fr)); gap:.75rem;">';
    html += '<div><strong>Tabla N°4 — Matriz Severidad (Probabilidad × Impacto)</strong><table class="ctx-matrix-ref"><thead><tr><th>Prob \\ Imp</th><th>1 Insignif.</th><th>2 Menores</th><th>3 Moderado</th><th>4 Mayores</th><th>5 Catastróf.</th></tr></thead><tbody>';
    [5, 4, 3, 2, 1].forEach(function (p) {
      var pname = cat.escala_probabilidad.filter(function (x) { return x.valor === p; })[0].nombre;
      html += '<tr><th>' + p + ' ' + esc(pname) + '</th>';
      [1, 2, 3, 4, 5].forEach(function (i) {
        var sev = cat.matriz_severidad[p][i];
        html += '<td><span class="ctx-sev ctx-sev--' + sev + '">' + sev + ' (' + (p * i) + ')</span></td>';
      });
      html += '</tr>';
    });
    html += '</tbody></table></div>';
    html += '<div><strong>Tablas N°2 y N°3 — Rangos %</strong><ul style="font-size:.78rem; margin:.4rem 0 0 1.1rem; padding:0;">';
    cat.escala_probabilidad.forEach(function (e) {
      html += '<li><strong>P' + e.valor + ' (' + esc(e.nombre) + '):</strong> ' + esc(e.porcentaje) + ' — ' + esc(e.descripcion) + '</li>';
    });
    html += '</ul></div></div></div>';

    if (!state.riesgos.length) {
      html += '<p style="margin:0; font-size:.86rem; color:var(--color-muted);">Clasifica causas como <strong>Debilidad (D)</strong> o <strong>Amenaza (A)</strong> y guarda en Porter/PESTEL para poblar automáticamente los riesgos.</p></div>';
      container.innerHTML = html;
      return;
    }

    html += '<div class="table-wrapper"><table class="table ctx-risk-table">';
    html += '<colgroup><col style="width:6%;"><col style="width:21%;"><col style="width:9%;"><col style="width:12%;"><col style="width:12%;"><col style="width:12%;"><col style="width:10%;"><col style="width:18%;"></colgroup>';
    html += '<thead><tr><th>FODA</th><th>Riesgo</th><th>Origen</th><th>Tipo de Riesgo</th><th>Probabilidad</th><th>Impacto</th><th>Severidad</th><th>Tratamiento y Acción</th></tr></thead><tbody>';

    state.riesgos.forEach(function (r, idx) {
      var sevHtml = r.severidad
        ? '<span class="ctx-sev ctx-sev--' + r.severidad + '">' + esc(r.severidad) + ' (' + r.nivel_severidad + ')</span>'
        : '<span style="color:var(--color-muted); font-size:.8rem;">Pendiente</span>';
      if (r.severidad === 'ALTO' || r.severidad === 'EXTREMO') {
        sevHtml += '<div style="font-size:.72rem; font-weight:700; color:#9a3412; margin-top:.25rem;">Requiere PTR</div>';
      }
      html += '<tr data-ridx="' + idx + '">';
      html += '<td><span class="ctx-code-badge ctx-code--' + (r.origen === 'interno' ? 'D' : 'A') + '">' + esc(r.codigo_foda) + '</span></td>';
      html += '<td><div style="font-size:.84rem;">' + esc(r.descripcion) + '</div><small style="color:var(--color-muted);">' + esc(r.dimension_nombre) + '</small></td>';
      html += '<td><span style="font-size:.78rem;">' + esc(r.origen_label) + '</span></td>';
      html += '<td><select class="form-input form-select js-r-tipo" ' + (puedeEditar ? '' : 'disabled') + '><option value="">Seleccionar...</option>';
      cat.tipos_riesgo.forEach(function (t) {
        html += '<option value="' + esc(t.clave) + '"' + (r.tipo_riesgo === t.clave ? ' selected' : '') + '>' + esc(t.nombre) + '</option>';
      });
      html += '</select></td>';
      html += '<td><select class="form-input form-select js-r-prob" ' + (puedeEditar ? '' : 'disabled') + '><option value="">—</option>';
      cat.escala_probabilidad.forEach(function (p) {
        html += '<option value="' + p.valor + '"' + (Number(r.probabilidad) === p.valor ? ' selected' : '') + '>' + p.valor + ' - ' + esc(p.nombre) + '</option>';
      });
      html += '</select></td>';
      html += '<td><select class="form-input form-select js-r-imp" ' + (puedeEditar ? '' : 'disabled') + '><option value="">—</option>';
      cat.escala_impacto.forEach(function (im) {
        html += '<option value="' + im.valor + '"' + (Number(r.impacto) === im.valor ? ' selected' : '') + '>' + im.valor + ' - ' + esc(im.nombre) + '</option>';
      });
      html += '</select></td>';
      html += '<td class="js-r-sev-cell">' + sevHtml + '</td>';
      html += '<td><select class="form-input form-select js-r-trat" style="margin-bottom:.4rem;" ' + (puedeEditar ? '' : 'disabled') + '><option value="">Tratamiento...</option>';
      cat.opciones_tratamiento.forEach(function (op) {
        html += '<option value="' + esc(op.clave) + '"' + (r.opcion_tratamiento === op.clave ? ' selected' : '') + '>' + esc(op.nombre) + '</option>';
      });
      html += '</select><textarea rows="2" class="form-input js-r-accion" placeholder="Acción para abordar..." ' + (puedeEditar ? '' : 'disabled') + '>' + esc(r.accion_abordar) + '</textarea></td>';
      html += '</tr>';
    });

    html += '</tbody></table></div></div>';
    container.innerHTML = html;
  }

  function renderAccionRow(acc, aidx) {
    var html = '<div class="ctx-accion-row" data-aidx="' + aidx + '">';
    html += '  <input type="text" class="form-input js-a-desc" placeholder="Descripción de la acción..." value="' + esc(acc.descripcion) + '" ' + (puedeEditar ? '' : 'disabled') + '>';
    html += '  <select class="form-input form-select js-a-freq" ' + (puedeEditar ? '' : 'disabled') + '>';
    cat.frecuencias_seguimiento.forEach(function (fr) {
      html += '<option value="' + esc(fr) + '"' + ((acc.frecuencia || 'Trimestral') === fr ? ' selected' : '') + '>' + esc(fr) + '</option>';
    });
    html += '  </select>';
    html += '  <input type="number" min="0" max="100" step="1" class="form-input js-a-av" placeholder="% Avance" value="' + (acc.avance != null ? acc.avance : 0) + '" ' + (puedeEditar ? '' : 'disabled') + '>';
    html += puedeEditar
      ? '<button type="button" class="btn btn--ghost btn--sm js-del-accion" title="Quitar acción"><i class="fa-solid fa-xmark"></i></button>'
      : '<span></span>';
    html += '</div>';
    return html;
  }

  function renderListaPlanes(planes, tipo) {
    if (!planes.length) {
      return '<p style="font-size:.85rem; color:var(--color-muted);">' +
        (tipo === 'PTR'
          ? 'No hay riesgos con severidad Alto o Extremo todavía.'
          : 'No hay Oportunidades clasificadas para generar PAO.') + '</p>';
    }
    var html = '';
    planes.forEach(function (plan, idx) {
      var letraFoda = (plan.codigo_foda || (tipo === 'PTR' ? 'A' : 'O')).charAt(0);
      html += '<div class="ctx-plan-card" data-ptype="' + tipo + '" data-pidx="' + idx + '">';
      html += '  <div class="ctx-plan-head">';
      html += '    <div><strong>' + esc(plan.codigo_plan) + '</strong> · <span class="ctx-code-badge ctx-code--' + esc(letraFoda) + '">' + esc(plan.codigo_foda) + '</span> <span style="font-size:.9rem;">' + esc(plan.factor_descripcion) + '</span></div>';
      html += '    <span class="badge badge--' + (plan.avance_promedio >= 80 ? 'success' : 'info') + ' js-p-avg">Avance: ' + plan.avance_promedio + '%</span>';
      html += '  </div>';

      html += '  <div class="ctx-plan-grid">';
      if (tipo === 'PTR') {
        html += '    <div class="form-group" style="margin:0;"><label class="form-label">Estrategia (DO / FA / DA)</label>';
        html += '      <select class="form-input form-select js-p-cruce" ' + (puedeEditar ? '' : 'disabled') + '><option value="">Seleccionar...</option>';
        cat.cruces_ptr.forEach(function (c) {
          html += '<option value="' + c.clave + '"' + (plan.tipo_cruce === c.clave ? ' selected' : '') + '>' + esc(c.nombre) + '</option>';
        });
        html += '      </select></div>';
      } else {
        html += '    <div class="form-group" style="margin:0;"><label class="form-label">Estrategia</label><input type="text" class="form-input" value="FO (Éxito)" disabled></div>';
      }
      html += '    <div class="form-group" style="margin:0;"><label class="form-label">Factores cruzados</label>';
      html += '      <input type="text" class="form-input js-p-rel" placeholder="Ej. D1 - O3 / F1 - O1" value="' + esc(plan.factores_relacionados) + '" ' + (puedeEditar ? '' : 'disabled') + '></div>';
      html += '    <div class="form-group" style="margin:0;"><label class="form-label">Responsables</label>';
      html += '      <input type="text" class="form-input js-p-resp" placeholder="Ej. Jefe del Dpto / Gerente General" value="' + esc(plan.responsables) + '" ' + (puedeEditar ? '' : 'disabled') + '></div>';
      html += '  </div>';

      html += '  <div class="form-group" style="margin-bottom:.65rem;"><label class="form-label">Objetivo / Plan de Acción</label>';
      html += '    <textarea rows="2" class="form-input js-p-est" placeholder="Describe la estrategia para abordar el riesgo u oportunidad..." ' + (puedeEditar ? '' : 'disabled') + '>' + esc(plan.estrategia) + '</textarea></div>';

      html += '  <div style="margin-bottom:.75rem;"><span class="form-label" style="display:block;">Recursos</span><div class="ctx-recursos">';
      cat.recursos_plan.forEach(function (rec) {
        var checked = (plan.recursos || []).indexOf(rec) !== -1;
        html += '<label class="form-checkbox-wrapper"><input type="checkbox" class="form-checkbox js-p-rec" value="' + rec + '"' + (checked ? ' checked' : '') + (puedeEditar ? '' : ' disabled') + '><span class="form-checkbox-label">' + esc(rec) + '</span></label>';
      });
      html += '  </div></div>';

      html += '  <div><div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:.45rem;"><span class="form-label" style="margin:0;">Acciones de seguimiento</span>';
      if (puedeEditar) {
        html += '    <button type="button" class="btn btn--ghost btn--sm js-add-accion"><i class="fa-solid fa-plus"></i> Agregar acción</button>';
      }
      html += '  </div><div class="js-acciones-list">';
      (plan.acciones || []).forEach(function (acc, aidx) {
        html += renderAccionRow(acc, aidx);
      });
      html += '  </div></div>';
      html += '</div>';
    });
    return html;
  }

  function renderPlanes() {
    var container = document.getElementById('tab-planes');
    if (!container) return;
    var html = '<div class="ctx-dim-card"><h3 style="margin:0 0 .75rem;">PTR — Plan para Tratamiento de Riesgos Altos / Extremos (SGC-IDL-003)</h3>' + renderListaPlanes(state.ptr, 'PTR') + '</div>';
    html += '<div class="ctx-dim-card"><h3 style="margin:0 0 .75rem;">PAO — Plan para Abordar Oportunidades (SGC-IDL-004)</h3>' + renderListaPlanes(state.pao, 'PAO') + '</div>';
    container.innerHTML = html;
  }

  function renderAll() {
    previewCodigosEnVivo();
    actualizarContadores();
    renderHerramienta('porter', 'tab-porter', cat.dimensiones_porter);
    renderHerramienta('pestel', 'tab-pestel', cat.dimensiones_pestel);
    renderFoda();
    renderRiesgos();
    renderPlanes();
  }

  function mergePendingAfterServerSync(serverAnalisis, draftRiesgos, draftPlanes, conservarRiesgos, conservarPlanes) {
    if (conservarRiesgos) {
      var byRId = {};
      draftRiesgos.forEach(function (r) { if (r.id) byRId[r.id] = r; });
      serverAnalisis.riesgos.forEach(function (sr) {
        var dr = byRId[sr.id];
        if (dr) {
          sr.tipo_riesgo = dr.tipo_riesgo;
          sr.probabilidad = dr.probabilidad;
          sr.impacto = dr.impacto;
          sr.severidad = dr.severidad;
          sr.nivel_severidad = dr.nivel_severidad;
          sr.requiere_ptr = dr.requiere_ptr;
          sr.opcion_tratamiento = dr.opcion_tratamiento;
          sr.accion_abordar = dr.accion_abordar;
        }
      });
    }
    if (conservarPlanes) {
      var byPId = {};
      draftPlanes.forEach(function (p) { if (p.id) byPId[p.id] = p; });
      serverAnalisis.ptr.concat(serverAnalisis.pao).forEach(function (sp) {
        var dp = byPId[sp.id];
        if (dp) {
          sp.tipo_cruce = dp.tipo_cruce;
          sp.factores_relacionados = dp.factores_relacionados;
          sp.estrategia = dp.estrategia;
          sp.recursos = dp.recursos;
          sp.responsables = dp.responsables;
          sp.acciones = dp.acciones;
          sp.avance_promedio = dp.avance_promedio;
        }
      });
    }
  }

  function guardarTabActual() {
    if (!puedeEditar || savingInProgress) return;
    var secciones = [];
    if (dirty.factores) secciones.push('factores');
    if (dirty.riesgos) secciones.push('riesgos');
    if (dirty.planes) secciones.push('planes');
    if (!secciones.length) {
      if (activeTab === 'porter' || activeTab === 'pestel' || activeTab === 'foda') secciones.push('factores');
      else if (activeTab === 'riesgos') secciones.push('riesgos');
      else if (activeTab === 'planes') secciones.push('planes');
    }

    setSavingState(true);
    setStatus('Guardando...', false);

    var chain = Promise.resolve();
    secciones.forEach(function (sec) {
      chain = chain.then(function () {
        var snapshotR = state.riesgos.slice();
        var snapshotP = state.ptr.concat(state.pao);
        if (sec === 'factores') {
          return postJson(urls.guardar_factores, { factores: state.factores }).then(function (data) {
            dirty.factores = false;
            mergePendingAfterServerSync(data.analisis, snapshotR, snapshotP, dirty.riesgos, dirty.planes);
            state = data.analisis;
          });
        }
        if (sec === 'riesgos') {
          return postJson(urls.guardar_riesgos, { riesgos: state.riesgos }).then(function (data) {
            dirty.riesgos = false;
            mergePendingAfterServerSync(data.analisis, snapshotR, snapshotP, false, dirty.planes);
            state = data.analisis;
          });
        }
        return postJson(urls.guardar_planes, { planes: state.ptr.concat(state.pao) }).then(function (data) {
          dirty.planes = false;
          state = data.analisis;
        });
      });
    });

    chain
      .then(function () {
        renderAll();
        setStatus('Cambios guardados y sincronizados correctamente.', false);
      })
      .catch(function (err) {
        renderAll();
        setStatus(err.message, true);
      })
      .finally(function () {
        setSavingState(false);
      });
  }

  document.querySelectorAll('.ctx-tab').forEach(function (btn) {
    btn.addEventListener('click', function () {
      activeTab = btn.dataset.tab;
      document.querySelectorAll('.ctx-tab').forEach(function (b) {
        var active = b === btn;
        b.classList.toggle('is-active', active);
        b.setAttribute('aria-selected', active ? 'true' : 'false');
      });
      document.querySelectorAll('.ctx-panel').forEach(function (panel) {
        panel.hidden = panel.id !== ('tab-' + activeTab);
      });
      if (activeTab === 'foda') {
        previewCodigosEnVivo();
        renderFoda();
      }
    });
  });

  var btnSave = document.getElementById('btn-guardar-activo');
  if (btnSave) btnSave.addEventListener('click', guardarTabActual);

  var metaPanel = document.getElementById('ctx-meta-panel');
  var btnToggleMeta = document.getElementById('btn-toggle-meta');
  var btnCerrarMeta = document.getElementById('btn-cerrar-meta');
  if (btnToggleMeta && metaPanel) {
    btnToggleMeta.addEventListener('click', function () { metaPanel.hidden = !metaPanel.hidden; });
  }
  if (btnCerrarMeta && metaPanel) {
    btnCerrarMeta.addEventListener('click', function () { metaPanel.hidden = true; });
  }
  var btnGuardarMeta = document.getElementById('btn-guardar-meta');
  if (btnGuardarMeta) {
    btnGuardarMeta.addEventListener('click', function () {
      if (savingInProgress) return;
      setSavingState(true);
      setStatus('Guardando metadatos...', false);
      postJson(urls.guardar_meta, {
        codigo_contexto: document.getElementById('meta-cod-ctx').value,
        codigo_riesgos: document.getElementById('meta-cod-rie').value,
        codigo_ptr: document.getElementById('meta-cod-ptr').value,
        codigo_pao: document.getElementById('meta-cod-pao').value,
        version: document.getElementById('meta-version').value,
        edicion: document.getElementById('meta-edicion').value,
        fecha_vigencia: document.getElementById('meta-vigencia').value,
        notas_contexto: document.getElementById('meta-notas').value,
      }).then(function (data) {
        var a = data.analisis;
        state.codigo_contexto = a.codigo_contexto;
        state.codigo_riesgos = a.codigo_riesgos;
        state.codigo_ptr = a.codigo_ptr;
        state.codigo_pao = a.codigo_pao;
        state.version = a.version;
        state.edicion = a.edicion;
        state.fecha_vigencia = a.fecha_vigencia;
        state.notas_contexto = a.notas_contexto;
        var summaryEl = document.getElementById('ctx-codes-summary');
        if (summaryEl) {
          summaryEl.innerHTML = 'Códigos: <strong>' + esc(a.codigo_contexto || 'FOR-022') +
            '</strong> · <strong>' + esc(a.codigo_riesgos || 'FOR-023') +
            '</strong> · <strong>' + esc(a.codigo_ptr || 'FOR-024') +
            '</strong> · <strong>' + esc(a.codigo_pao || 'FOR-025') + '</strong>';
        }
        setStatus('Metadatos guardados.', false);
        metaPanel.hidden = true;
      }).catch(function (err) {
        setStatus(err.message, true);
      }).finally(function () {
        setSavingState(false);
      });
    });
  }

  ['tab-porter', 'tab-pestel'].forEach(function (cid) {
    var el = document.getElementById(cid);
    el.addEventListener('click', function (ev) {
      var guideBtn = ev.target.closest('.js-toggle-guide');
      if (guideBtn) {
        var tool = cid === 'tab-porter' ? 'porter' : 'pestel';
        var gKey = tool + '-' + guideBtn.dataset.dim;
        openGuides[gKey] = !openGuides[gKey];
        var g = document.getElementById('guide-' + gKey);
        if (g) g.hidden = !openGuides[gKey];
        return;
      }
      var addBtn = ev.target.closest('.js-add-factor');
      if (addBtn) {
        state.factores.push({
          id: null,
          herramienta: addBtn.dataset.tool,
          dimension: addBtn.dataset.dim,
          dimension_nombre: addBtn.dataset.dimname,
          clasificacion: '',
          codigo_foda: '',
          descripcion: '',
        });
        markDirty('factores');
        renderAll();
        return;
      }
      var delBtn = ev.target.closest('.js-del-factor');
      if (delBtn) {
        var row = delBtn.closest('.ctx-factor-row');
        var idx = parseInt(row.dataset.idx, 10);
        state.factores.splice(idx, 1);
        markDirty('factores');
        renderAll();
      }
    });
    el.addEventListener('change', function (ev) {
      if (ev.target.classList.contains('js-f-clasif')) {
        var row = ev.target.closest('.ctx-factor-row');
        var idx = parseInt(row.dataset.idx, 10);
        state.factores[idx].clasificacion = ev.target.value;
        markDirty('factores');
        previewCodigosEnVivo();
        actualizarContadores();
        var badge = row.querySelector('.ctx-code-badge');
        if (badge) {
          var f = state.factores[idx];
          badge.className = 'ctx-code-badge' + (f.clasificacion ? (' ctx-code--' + f.clasificacion) : '');
          badge.textContent = f.codigo_foda || '—';
        }
        renderFoda();
      }
    });
    el.addEventListener('input', function (ev) {
      if (ev.target.classList.contains('js-f-desc')) {
        var row = ev.target.closest('.ctx-factor-row');
        var idx = parseInt(row.dataset.idx, 10);
        state.factores[idx].descripcion = ev.target.value;
        markDirty('factores');
      }
    });
  });

  var tabRiesgos = document.getElementById('tab-riesgos');
  tabRiesgos.addEventListener('click', function (ev) {
    if (ev.target.closest('#btn-toggle-ref-tablas')) {
      refTablasAbiertas = !refTablasAbiertas;
      var ref = document.getElementById('ctx-ref-tablas');
      if (ref) ref.hidden = !refTablasAbiertas;
    }
  });
  tabRiesgos.addEventListener('change', function (ev) {
    var tr = ev.target.closest('tr[data-ridx]');
    if (!tr) return;
    var r = state.riesgos[parseInt(tr.dataset.ridx, 10)];
    if (ev.target.classList.contains('js-r-tipo')) { r.tipo_riesgo = ev.target.value; markDirty('riesgos'); }
    if (ev.target.classList.contains('js-r-trat')) { r.opcion_tratamiento = ev.target.value; markDirty('riesgos'); }
    if (ev.target.classList.contains('js-r-prob') || ev.target.classList.contains('js-r-imp')) {
      if (ev.target.classList.contains('js-r-prob')) r.probabilidad = ev.target.value ? Number(ev.target.value) : null;
      if (ev.target.classList.contains('js-r-imp')) r.impacto = ev.target.value ? Number(ev.target.value) : null;
      markDirty('riesgos');
      var calc = calcularSeveridadLocal(r.probabilidad, r.impacto);
      r.severidad = calc.severidad;
      r.nivel_severidad = calc.nivel;
      r.requiere_ptr = calc.severidad === 'ALTO' || calc.severidad === 'EXTREMO';
      var cell = tr.querySelector('.js-r-sev-cell');
      if (cell) {
        var sevHtml = r.severidad
          ? '<span class="ctx-sev ctx-sev--' + r.severidad + '">' + esc(r.severidad) + ' (' + r.nivel_severidad + ')</span>'
          : '<span style="color:var(--color-muted); font-size:.8rem;">Pendiente</span>';
        if (r.requiere_ptr) {
          sevHtml += '<div style="font-size:.72rem; font-weight:700; color:#9a3412; margin-top:.25rem;">Requiere PTR</div>';
        }
        cell.innerHTML = sevHtml;
      }
    }
  });
  tabRiesgos.addEventListener('input', function (ev) {
    var tr = ev.target.closest('tr[data-ridx]');
    if (!tr) return;
    if (ev.target.classList.contains('js-r-accion')) {
      state.riesgos[parseInt(tr.dataset.ridx, 10)].accion_abordar = ev.target.value;
      markDirty('riesgos');
    }
  });

  var tabPlanes = document.getElementById('tab-planes');
  function getPlanByCard(card) {
    var list = card.dataset.ptype === 'PTR' ? state.ptr : state.pao;
    return list[parseInt(card.dataset.pidx, 10)];
  }
  function recalcAvgCard(card, plan) {
    var accs = plan.acciones || [];
    if (!accs.length) {
      plan.avance_promedio = 0;
    } else {
      var suma = accs.reduce(function (s, a) { return s + (Number(a.avance) || 0); }, 0);
      plan.avance_promedio = Math.round(suma / accs.length);
    }
    var badge = card.querySelector('.js-p-avg');
    if (badge) {
      badge.textContent = 'Avance: ' + plan.avance_promedio + '%';
      badge.className = 'badge badge--' + (plan.avance_promedio >= 80 ? 'success' : 'info') + ' js-p-avg';
    }
  }
  tabPlanes.addEventListener('click', function (ev) {
    var card = ev.target.closest('.ctx-plan-card');
    if (!card) return;
    var plan = getPlanByCard(card);
    if (ev.target.closest('.js-add-accion')) {
      plan.acciones = plan.acciones || [];
      plan.acciones.push({ descripcion: '', frecuencia: 'Trimestral', avance: 0 });
      recalcAvgCard(card, plan);
      markDirty('planes');
      renderPlanes();
      return;
    }
    var delBtn = ev.target.closest('.js-del-accion');
    if (delBtn) {
      var row = delBtn.closest('.ctx-accion-row');
      plan.acciones.splice(parseInt(row.dataset.aidx, 10), 1);
      recalcAvgCard(card, plan);
      markDirty('planes');
      renderPlanes();
    }
  });
  tabPlanes.addEventListener('change', function (ev) {
    var card = ev.target.closest('.ctx-plan-card');
    if (!card) return;
    var plan = getPlanByCard(card);
    if (ev.target.classList.contains('js-p-cruce')) { plan.tipo_cruce = ev.target.value; markDirty('planes'); }
    if (ev.target.classList.contains('js-p-rec')) {
      var recs = [];
      card.querySelectorAll('.js-p-rec:checked').forEach(function (c) { recs.push(c.value); });
      plan.recursos = recs;
      markDirty('planes');
    }
    if (ev.target.classList.contains('js-a-freq')) {
      var row = ev.target.closest('.ctx-accion-row');
      plan.acciones[parseInt(row.dataset.aidx, 10)].frecuencia = ev.target.value;
      markDirty('planes');
    }
  });
  tabPlanes.addEventListener('input', function (ev) {
    var card = ev.target.closest('.ctx-plan-card');
    if (!card) return;
    var plan = getPlanByCard(card);
    if (ev.target.classList.contains('js-p-rel')) { plan.factores_relacionados = ev.target.value; markDirty('planes'); }
    if (ev.target.classList.contains('js-p-resp')) { plan.responsables = ev.target.value; markDirty('planes'); }
    if (ev.target.classList.contains('js-p-est')) { plan.estrategia = ev.target.value; markDirty('planes'); }
    var row = ev.target.closest('.ctx-accion-row');
    if (row) {
      var aidx = parseInt(row.dataset.aidx, 10);
      if (ev.target.classList.contains('js-a-desc')) {
        plan.acciones[aidx].descripcion = ev.target.value;
        markDirty('planes');
      }
      if (ev.target.classList.contains('js-a-av')) {
        var val = Math.round(Math.max(0, Math.min(100, Number(ev.target.value) || 0)));
        ev.target.value = String(val);
        plan.acciones[aidx].avance = val;
        recalcAvgCard(card, plan);
        markDirty('planes');
      }
    }
  });

  document.querySelectorAll('.js-estado-form').forEach(function (form) {
    form.addEventListener('submit', function (ev) {
      if (hasUnsavedChanges()) {
        ev.preventDefault();
        setStatus('Guarda tus cambios antes de cambiar el estado del análisis.', true);
        return;
      }
      var msg = form.dataset.confirm;
      if (msg && !window.confirm(msg)) {
        ev.preventDefault();
        return;
      }
      var obsInput = document.getElementById('id-obs-revision');
      var hiddenObs = form.querySelector('.js-obs-hidden');
      if (obsInput && hiddenObs) {
        hiddenObs.value = obsInput.value;
      }
    });
  });

  window.addEventListener('beforeunload', function (ev) {
    if (hasUnsavedChanges()) {
      ev.preventDefault();
      ev.returnValue = '';
    }
  });

  renderAll();
})();
