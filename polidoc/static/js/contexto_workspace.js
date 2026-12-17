(function () {
  'use strict';

  var initialEl = document.getElementById('ctx-initial-data');
  var catEl = document.getElementById('ctx-catalogos-data');
  var urlsEl = document.getElementById('ctx-urls-data');
  if (!initialEl || !catEl || !urlsEl) return;

  var prevEl = document.getElementById('ctx-prev-summary-data');
  var prevSummary = null;
  if (prevEl && prevEl.textContent) {
    try { prevSummary = JSON.parse(prevEl.textContent); } catch (e) { prevSummary = null; }
  }

  var state = JSON.parse(initialEl.textContent);
  var cat = JSON.parse(catEl.textContent);
  var urls = JSON.parse(urlsEl.textContent);
  var puedeEditar = Boolean(window.CTX_PUEDE_EDITAR);
  var esConsolidado = Boolean(window.CTX_ES_CONSOLIDADO);
  var activeEstilo = window.CTX_ESTILO_INICIAL === 'ejecutivo' ? 'ejecutivo' : 'interactivo';
  var activeTab = esConsolidado ? 'aportes' : 'porter';
  var dirty = { factores: false, riesgos: false, planes: false };
  var savingInProgress = false;
  var openGuides = {};
  var refTablasAbiertas = false;
  var DASH_STORAGE_KEY = 'polidoc_ctx_dash_open';
  var filtroSeveridadRiesgos = '';
  var filtroAportes = { depto: '', clasif: '', decision: '', q: '' };
  var dashTimer = null;

  function leerPreferenciaDash() {
    try {
      var stored = window.localStorage.getItem(DASH_STORAGE_KEY);
      if (stored === '1') return true;
      if (stored === '0') return false;
    } catch (e) { /* almacenamiento no disponible */ }
    return !puedeEditar;
  }

  function guardarPreferenciaDash(abierto) {
    try {
      window.localStorage.setItem(DASH_STORAGE_KEY, abierto ? '1' : '0');
    } catch (e) { /* almacenamiento no disponible */ }
  }

  var dashDetailOpen = leerPreferenciaDash();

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

  function renderTrazaHtml(item) {
    if (!item) return '';
    var pills = [];
    if (item.origen_departamento_codigo) {
      pills.push('<span class="ctx-traza-pill"><i class="fa-solid fa-building"></i> ' + esc(item.origen_departamento_codigo) + '</span>');
    }
    if (item.origen_dpr_codigo) {
      var dprTxt = esc(item.origen_dpr_codigo);
      if (item.origen_dpr_url) {
        pills.push('<a class="ctx-traza-pill" href="' + esc(item.origen_dpr_url) + '" target="_blank" rel="noopener"><i class="fa-solid fa-file-lines"></i> ' + dprTxt + '</a>');
      } else {
        pills.push('<span class="ctx-traza-pill"><i class="fa-solid fa-file-lines"></i> ' + dprTxt + '</span>');
      }
    }
    var autor = item.actualizado_por_nombre || item.creado_por_nombre;
    if (autor) {
      pills.push('<span class="ctx-traza-pill"><i class="fa-solid fa-user"></i> ' + esc(autor) + '</span>');
    }
    if (item.actualizado_display) {
      pills.push('<span class="ctx-traza-pill"><i class="fa-regular fa-clock"></i> ' + esc(item.actualizado_display) + '</span>');
    }
    if (item.decision_gerencia === 'aceptado') {
      pills.push('<span class="badge badge--success">Aceptado GG</span>');
    } else if (item.decision_gerencia === 'descartado') {
      pills.push('<span class="badge badge--danger">Descartado GG</span>');
    }
    return pills.length ? ('<div class="ctx-traza">' + pills.join('') + '</div>') : '';
  }

  function renderPreliminaresDprHtml(opts) {
    var opciones = opts || {};
    var lista = (state.dpr_preliminares || []).filter(function (it) {
      if (opciones.soloRiesgos && it.tipo !== 'riesgo') return false;
      return true;
    });
    if (!lista.length) return '';

    var titulo = opciones.soloRiesgos
      ? 'Riesgos preliminares de DPR en Borrador / En Revisión (' + lista.length + ')'
      : 'Riesgos y Oportunidades preliminares de DPR en Borrador / En Revisión (' + lista.length + ')';
    var nota = opciones.contextoGerencia
      ? 'Estos elementos pertenecen a DPRs departamentales aún en Borrador o En Revisión. Solo son visibles como referencia anticipada: no pueden seleccionarse ni sumarse al Resumen Consolidado de Gerencia General hasta que el DPR sea aprobado.'
      : 'Estos elementos provienen de DPRs que aún están en Borrador o En Revisión. No forman parte de la Matriz FODA oficial ni se toman en cuenta en el Resumen Consolidado de Gerencia General hasta que el DPR sea aprobado.';

    var html = '<div class="ctx-prelim-box">';
    html += '  <h4><i class="fa-solid fa-hourglass-half"></i> ' + esc(titulo) + '</h4>';
    html += '  <p class="ctx-prelim-note">' + esc(nota) + '</p>';
    html += '  <div class="ctx-prelim-list">';
    lista.forEach(function (it) {
      var clsBadge = it.clasificacion === 'O' ? 'badge--success' : 'badge--warning';
      var stBadge = it.estado === 'en_revision' ? 'badge--info' : 'badge--secondary';
      html += '<div class="ctx-prelim-item">';
      html += '  <div style="flex:1 1 280px;">';
      html += '    <div style="display:flex; gap:.35rem; flex-wrap:wrap; align-items:center; margin-bottom:.2rem;">';
      if (it.departamento_codigo) {
        html += '      <span class="badge badge--secondary">' + esc(it.departamento_codigo) + '</span>';
      }
      html += '      <span class="badge ' + clsBadge + '">' + esc(it.clasificacion) + '</span>';
      if (it.nivel_display) {
        var nCls = it.nivel === 'EXTREMO' ? 'badge--danger' : ((it.nivel === 'ALTO' || it.nivel === 'MEDIANO') ? 'badge--warning' : 'badge--info');
        html += '      <span class="badge ' + nCls + '">' + esc(it.nivel_display) + '</span>';
      }
      html += '      <a href="' + esc(it.documento_url) + '" target="_blank" rel="noopener" style="font-weight:700;">' + esc(it.documento_codigo) + '</a>';
      html += '      <span style="color:var(--color-muted); font-size:.76rem;">' + esc(it.documento_nombre) + '</span>';
      html += '      <span class="badge ' + stBadge + '">' + esc(it.estado_display) + ' (No aprobado)</span>';
      html += '    </div>';
      html += '    <div>' + esc(it.descripcion) + '</div>';
      html += '  </div>';
      if (it.autor_nombre) {
        html += '  <div style="font-size:.75rem; color:var(--color-muted); white-space:nowrap;"><i class="fa-solid fa-user"></i> ' + esc(it.autor_nombre) + '</div>';
      }
      html += '</div>';
    });
    html += '  </div>';
    html += '</div>';
    return html;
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
    var btnSyncDpr = document.getElementById('btn-sincronizar-dprs');
    if (btnSave) btnSave.disabled = guardando;
    if (btnMeta) btnMeta.disabled = guardando;
    if (btnSyncDpr) btnSyncDpr.disabled = guardando;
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

    var elAportes = document.getElementById('cnt-aportes');
    if (elAportes) {
      elAportes.textContent = (state.aportes_departamentales || []).length;
    }
    document.getElementById('cnt-porter').textContent = cntPorter;
    document.getElementById('cnt-pestel').textContent = cntPestel;
    document.getElementById('cnt-foda').textContent = cntFoda;
    document.getElementById('cnt-riesgos').textContent = cntRiesgos;
    document.getElementById('cnt-planes').textContent = cntPlanes;
  }

  function avgPlanes(lista) {
    if (!lista.length) return 0;
    var suma = lista.reduce(function (s, p) { return s + (Number(p.avance_promedio) || 0); }, 0);
    return Math.round(suma / lista.length);
  }

  function calcularMetricasDashboard() {
    var foda = { F: 0, D: 0, O: 0, A: 0 };
    var sinClasificar = 0;
    var vaciosDesc = 0;
    var porDimPorter = {};
    var porDimPestel = {};
    var sinClasifPorter = false;
    var sinClasifPestel = false;
    var vacioDescPorter = false;
    var vacioDescPestel = false;

    state.factores.forEach(function (f) {
      if (f.herramienta === 'porter' || f.herramienta === 'pestel') {
        var dimMap = f.herramienta === 'porter' ? porDimPorter : porDimPestel;
        dimMap[f.dimension] = (dimMap[f.dimension] || 0) + 1;
      }
      var cl = (f.clasificacion || '').toUpperCase();
      if (Object.prototype.hasOwnProperty.call(foda, cl)) {
        foda[cl] += 1;
      } else {
        sinClasificar += 1;
        if (f.herramienta === 'porter') sinClasifPorter = true;
        else if (f.herramienta === 'pestel') sinClasifPestel = true;
      }
      if (!String(f.descripcion || '').trim()) {
        vaciosDesc += 1;
        if (f.herramienta === 'porter') vacioDescPorter = true;
        else if (f.herramienta === 'pestel') vacioDescPestel = true;
      }
    });

    var porterDims = cat.dimensiones_porter.map(function (d) {
      return { clave: d.clave, nombre: d.nombre, count: porDimPorter[d.clave] || 0 };
    });
    var pestelDims = cat.dimensiones_pestel.map(function (d) {
      return { clave: d.clave, nombre: d.nombre, count: porDimPestel[d.clave] || 0 };
    });
    var porterCubiertas = porterDims.filter(function (d) { return d.count > 0; }).length;
    var pestelCubiertas = pestelDims.filter(function (d) { return d.count > 0; }).length;

    var totalCausas = state.factores.length;
    var clasificados = foda.F + foda.D + foda.O + foda.A;

    var severidades = { EXTREMO: 0, ALTO: 0, MODERADO: 0, BAJO: 0, sinEvaluar: 0 };
    var matriz = {};
    [1, 2, 3, 4, 5].forEach(function (p) {
      matriz[p] = { 1: 0, 2: 0, 3: 0, 4: 0, 5: 0 };
    });
    var internos = 0;
    var externos = 0;
    var riesgosIncompletos = 0;

    state.riesgos.forEach(function (r) {
      if (r.origen === 'interno') internos += 1;
      else externos += 1;
      var sev = r.severidad || '';
      if (Object.prototype.hasOwnProperty.call(severidades, sev)) severidades[sev] += 1;
      else severidades.sinEvaluar += 1;

      var p = parseInt(r.probabilidad, 10);
      var i = parseInt(r.impacto, 10);
      if (p >= 1 && p <= 5 && i >= 1 && i <= 5) {
        matriz[p][i] += 1;
      }
      if (!r.tipo_riesgo || !sev || !r.opcion_tratamiento) {
        riesgosIncompletos += 1;
      }
    });

    var riesgosTotal = state.riesgos.length;
    var riesgosCriticos = severidades.EXTREMO + severidades.ALTO;

    var ptrTotal = state.ptr.length;
    var paoTotal = state.pao.length;
    var allPlanes = state.ptr.concat(state.pao);
    var planesTotal = allPlanes.length;
    var avancePtr = avgPlanes(state.ptr);
    var avancePao = avgPlanes(state.pao);
    var avanceGlobal = avgPlanes(allPlanes);

    var accionesTotal = 0;
    var accionesCompletadas = 0;
    var accionesEnCurso = 0;
    var accionesSinIniciar = 0;
    var planesIncompletos = 0;
    var cruces = { DO: 0, FA: 0, DA: 0, FO: 0 };
    var recursos = {};
    cat.recursos_plan.forEach(function (rec) { recursos[rec] = 0; });

    allPlanes.forEach(function (pl) {
      var cruce = pl.tipo === 'PAO' ? 'FO' : (pl.tipo_cruce || '');
      if (Object.prototype.hasOwnProperty.call(cruces, cruce)) cruces[cruce] += 1;
      (pl.recursos || []).forEach(function (rec) {
        if (Object.prototype.hasOwnProperty.call(recursos, rec)) recursos[rec] += 1;
      });
      var accs = pl.acciones || [];
      var accionesValidas = 0;
      accs.forEach(function (a) {
        if (String(a.descripcion || '').trim()) accionesValidas += 1;
        accionesTotal += 1;
        var av = Number(a.avance) || 0;
        if (av >= 100) accionesCompletadas += 1;
        else if (av > 0) accionesEnCurso += 1;
        else accionesSinIniciar += 1;
      });
      if (!String(pl.estrategia || '').trim() || !String(pl.responsables || '').trim() || accionesValidas === 0) {
        planesIncompletos += 1;
      }
    });

    var e1 = (porterCubiertas > 0 && pestelCubiertas > 0) ? 100 : (totalCausas > 0 ? 50 : 0);
    var e2 = (clasificados > 0 && sinClasificar === 0 && vaciosDesc === 0) ? 100 : (clasificados > 0 ? 50 : 0);
    var e3 = 0;
    if (riesgosTotal > 0) {
      e3 = Math.round(((riesgosTotal - riesgosIncompletos) / riesgosTotal) * 100);
    } else if (clasificados > 0 && (foda.D + foda.A) === 0 && !dirty.factores) {
      e3 = 100;
    }
    var e4 = 0;
    if (planesTotal > 0) {
      e4 = Math.round(((planesTotal - planesIncompletos) / planesTotal) * 100);
    } else if (e3 === 100 && riesgosCriticos === 0 && foda.O === 0 && !dirty.factores && !dirty.riesgos) {
      e4 = 100;
    }

    var etapas = [e1, e2, e3, e4];
    var completitudPct = Math.round((e1 + e2 + e3 + e4) / 4);
    var etapasListas = etapas.filter(function (v) { return v === 100; }).length;

    var pendientes = [];
    if (vaciosDesc > 0) {
      pendientes.push({
        label: vaciosDesc + ' causa(s) sin descripción',
        tab: vacioDescPorter || !vacioDescPestel ? 'porter' : 'pestel',
        tono: 'warn',
      });
    }
    if (sinClasificar > 0) {
      pendientes.push({
        label: sinClasificar + ' causa(s) sin clasificar FODA',
        tab: sinClasifPorter || !sinClasifPestel ? 'porter' : 'pestel',
        tono: 'warn',
      });
    }
    if (severidades.sinEvaluar > 0) {
      pendientes.push({
        label: severidades.sinEvaluar + ' riesgo(s) sin severidad',
        tab: 'riesgos',
        filtroSev: 'PENDIENTE',
        tono: 'danger',
      });
    }
    var otrosRiesgosInc = Math.max(0, riesgosIncompletos - severidades.sinEvaluar);
    if (otrosRiesgosInc > 0) {
      pendientes.push({
        label: otrosRiesgosInc + ' riesgo(s) sin tipo o tratamiento',
        tab: 'riesgos',
        filtroSev: '',
        tono: 'warn',
      });
    }
    if (planesIncompletos > 0) {
      pendientes.push({
        label: planesIncompletos + ' plan(es) PTR/PAO por completar',
        tab: 'planes',
        tono: 'info',
      });
    }

    var deltas = null;
    if (prevSummary) {
      deltas = {
        anio: prevSummary.anio,
        factores: totalCausas - (prevSummary.factores_total || 0),
        criticos: riesgosCriticos - (prevSummary.riesgos_criticos || 0),
        avance: avanceGlobal - (prevSummary.avance_global || 0),
      };
    }

    return {
      totalCausas: totalCausas,
      clasificados: clasificados,
      sinClasificar: sinClasificar,
      foda: foda,
      porterDims: porterDims,
      pestelDims: pestelDims,
      porterCubiertas: porterCubiertas,
      pestelCubiertas: pestelCubiertas,
      riesgosTotal: riesgosTotal,
      internos: internos,
      externos: externos,
      severidades: severidades,
      riesgosCriticos: riesgosCriticos,
      riesgosIncompletos: riesgosIncompletos,
      matriz: matriz,
      ptrTotal: ptrTotal,
      paoTotal: paoTotal,
      planesTotal: planesTotal,
      avancePtr: avancePtr,
      avancePao: avancePao,
      avanceGlobal: avanceGlobal,
      accionesTotal: accionesTotal,
      accionesCompletadas: accionesCompletadas,
      accionesEnCurso: accionesEnCurso,
      accionesSinIniciar: accionesSinIniciar,
      planesIncompletos: planesIncompletos,
      cruces: cruces,
      recursos: recursos,
      completitudPct: completitudPct,
      etapasListas: etapasListas,
      pendientes: pendientes,
      deltas: deltas,
    };
  }

  function renderDeltaHtml(diff, etiqueta, positivoEsBueno, anioPrev, sufijo) {
    if (diff === null || diff === undefined) return '';
    var pref = diff > 0 ? '+' : '';
    var valorTxt = diff === 0 ? '=' : (pref + diff + (sufijo || ''));
    var txt = etiqueta + valorTxt + ' vs ' + anioPrev;
    var cls = 'ctx-dash-delta--flat';
    if (diff !== 0) {
      var bueno = positivoEsBueno ? diff > 0 : diff < 0;
      cls = bueno ? 'ctx-dash-delta--good' : 'ctx-dash-delta--warn';
    }
    return '<span class="ctx-dash-delta ' + cls + '">' + esc(txt) + '</span>';
  }

  function renderMiniMatrizHtml(matriz) {
    var html = '<table class="ctx-mini-matrix"><thead><tr><th>P \\ I</th><th>1</th><th>2</th><th>3</th><th>4</th><th>5</th></tr></thead><tbody>';
    [5, 4, 3, 2, 1].forEach(function (p) {
      html += '<tr><th>P' + p + '</th>';
      [1, 2, 3, 4, 5].forEach(function (i) {
        var sev = cat.matriz_severidad[p][i];
        var cnt = matriz[p][i] || 0;
        var cls = 'ctx-mini-cell ctx-mini-cell--' + sev + (cnt === 0 ? ' is-zero' : '') + (filtroSeveridadRiesgos === sev ? ' is-selected' : '');
        html += '<td><button type="button" class="' + cls + '" data-dash-tab="riesgos" data-dash-sev="' + esc(sev) + '" title="P' + p + ' × I' + i + ': ' + esc(sev) + ' (' + cnt + ')">' + cnt + '</button></td>';
      });
      html += '</tr>';
    });
    html += '</tbody></table>';
    return html;
  }

  function renderDashboard() {
    var host = document.getElementById('ctx-dashboard');
    if (!host) return;
    var m = calcularMetricasDashboard();

    var fodaTotal = m.clasificados || 1;
    var segF = ((m.foda.F / fodaTotal) * 100).toFixed(1);
    var segD = ((m.foda.D / fodaTotal) * 100).toFixed(1);
    var segO = ((m.foda.O / fodaTotal) * 100).toFixed(1);
    var segA = ((m.foda.A / fodaTotal) * 100).toFixed(1);

    var proxPaso = 'Todo listo para revisión y aprobación SGC.';
    if (state.estado === 'aprobado') proxPaso = 'Análisis oficial aprobado y vigente.';
    else if (hasUnsavedChanges()) proxPaso = 'Hay cambios locales pendientes de guardar.';
    else if (m.pendientes.length) proxPaso = m.pendientes[0].label + '.';

    var html = '<div class="ctx-dash-grid">';

    // Tarjeta 1: Diagnóstico y FODA
    html += '<button type="button" class="ctx-dash-card" data-dash-tab="foda" title="Ir a Matriz FODA">';
    html += '  <div class="ctx-dash-card__top"><span><i class="fa-solid fa-sitemap"></i> Diagnóstico y FODA</span><span class="ctx-dash-pill ctx-dash-pill--neutral">Porter ' + m.porterCubiertas + '/5 · PESTEL ' + m.pestelCubiertas + '/6</span></div>';
    html += '  <div class="ctx-dash-card__val"><span>' + m.totalCausas + ' causas</span>' + (m.deltas ? renderDeltaHtml(m.deltas.factores, '', true, m.deltas.anio, '') : '') + '</div>';
    html += '  <div class="ctx-dash-pills">';
    html += '    <span class="ctx-dash-pill ctx-dash-pill--F">F: ' + m.foda.F + '</span>';
    html += '    <span class="ctx-dash-pill ctx-dash-pill--D">D: ' + m.foda.D + '</span>';
    html += '    <span class="ctx-dash-pill ctx-dash-pill--O">O: ' + m.foda.O + '</span>';
    html += '    <span class="ctx-dash-pill ctx-dash-pill--A">A: ' + m.foda.A + '</span>';
    if (m.sinClasificar > 0) {
      html += '  <span class="ctx-dash-pill ctx-dash-pill--neutral">' + m.sinClasificar + ' sin clasif.</span>';
    }
    html += '  </div>';
    html += '</button>';

    // Tarjeta 2: Riesgos SGC-IDL-002
    html += '<button type="button" class="ctx-dash-card" data-dash-tab="riesgos" data-dash-sev="" title="Ir a Análisis de Riesgos">';
    html += '  <div class="ctx-dash-card__top"><span><i class="fa-solid fa-shield-halved"></i> Mapa de Riesgos</span><span class="ctx-dash-pill ctx-dash-pill--neutral">Int ' + m.internos + ' · Ext ' + m.externos + '</span></div>';
    html += '  <div class="ctx-dash-card__val"><span>' + m.riesgosTotal + ' activos</span>' + (m.deltas ? renderDeltaHtml(m.deltas.criticos, 'Críticos ', false, m.deltas.anio, '') : '') + '</div>';
    html += '  <div class="ctx-dash-pills">';
    html += '    <span class="ctx-sev ctx-sev--EXTREMO">Ext: ' + m.severidades.EXTREMO + '</span>';
    html += '    <span class="ctx-sev ctx-sev--ALTO">Alt: ' + m.severidades.ALTO + '</span>';
    html += '    <span class="ctx-sev ctx-sev--MODERADO">Mod: ' + m.severidades.MODERADO + '</span>';
    html += '    <span class="ctx-sev ctx-sev--BAJO">Baj: ' + m.severidades.BAJO + '</span>';
    if (m.severidades.sinEvaluar > 0) {
      html += '  <span class="ctx-dash-pill ctx-dash-pill--neutral">' + m.severidades.sinEvaluar + ' pend.</span>';
    }
    html += '  </div>';
    html += '</button>';

    // Tarjeta 3: Planes PTR y PAO
    html += '<button type="button" class="ctx-dash-card" data-dash-tab="planes" title="Ir a Planes PTR y PAO">';
    html += '  <div class="ctx-dash-card__top"><span><i class="fa-solid fa-list-check"></i> Planes PTR / PAO</span><span class="ctx-dash-pill ctx-dash-pill--neutral">' + m.ptrTotal + ' PTR · ' + m.paoTotal + ' PAO</span></div>';
    html += '  <div class="ctx-dash-card__val"><span>' + m.avanceGlobal + '%</span>' + (m.deltas ? renderDeltaHtml(m.deltas.avance, '', true, m.deltas.anio, '%') : '') + '</div>';
    html += '  <div class="ctx-dash-progress"><div class="ctx-dash-progress__fill" style="width:' + m.avanceGlobal + '%; background:#16a34a;"></div></div>';
    html += '  <div class="ctx-dash-card__sub">' + (m.accionesTotal ? (m.accionesCompletadas + ' de ' + m.accionesTotal + ' acciones al 100%') : 'Sin acciones de seguimiento aún') + '</div>';
    html += '</button>';

    // Tarjeta 4: Preparación y botón colapsable
    html += '<div class="ctx-dash-card">';
    html += '  <div class="ctx-dash-card__top"><span><i class="fa-solid fa-gauge-high"></i> Preparación</span><button type="button" class="btn btn--ghost btn--sm" data-dash-toggle aria-expanded="' + (dashDetailOpen ? 'true' : 'false') + '" aria-controls="ctx-dash-detail" style="padding:.15rem .5rem; font-size:.73rem;"><i class="fa-solid fa-' + (dashDetailOpen ? 'chevron-up' : 'chart-simple') + '"></i> ' + (dashDetailOpen ? 'Ocultar detalle' : 'Ver detalle visual') + '</button></div>';
    html += '  <div class="ctx-dash-card__val"><span>' + m.completitudPct + '%</span><span class="ctx-dash-pill ctx-dash-pill--neutral">' + m.etapasListas + '/4 etapas</span></div>';
    html += '  <div class="ctx-dash-progress"><div class="ctx-dash-progress__fill" style="width:' + m.completitudPct + '%;"></div></div>';
    html += '  <div class="ctx-dash-card__sub">' + esc(proxPaso) + '</div>';
    html += '</div>';

    html += '</div>';

    // Franja condicional de brechas accionables o sincronización pendiente
    if (m.pendientes.length || dirty.factores || dirty.riesgos) {
      html += '<div class="ctx-dash-alerts"><strong style="color:var(--color-muted);"><i class="fa-solid fa-bolt"></i> Pendientes:</strong>';
      m.pendientes.forEach(function (p) {
        var extra = p.filtroSev !== undefined ? (' data-dash-sev="' + esc(p.filtroSev) + '"') : '';
        html += '<button type="button" class="ctx-dash-chip ctx-dash-chip--' + esc(p.tono) + '" data-dash-tab="' + esc(p.tab) + '"' + extra + '>' + esc(p.label) + '</button>';
      });
      if (dirty.factores || dirty.riesgos) {
        html += '<button type="button" class="ctx-dash-chip ctx-dash-chip--warn" data-dash-save="1"><i class="fa-solid fa-floppy-disk"></i> Guardar para sincronizar Riesgos y PTR/PAO</button>';
      }
      html += '</div>';
    }

    // Panel visual colapsable (Propuesta B)
    html += '<div id="ctx-dash-detail" class="ctx-dash-detail"' + (dashDetailOpen ? '' : ' hidden') + '>';

    // Micro-panel 1: Balance FODA y cobertura de dimensiones
    var intCount = m.foda.F + m.foda.D;
    var extCount = m.foda.O + m.foda.A;
    html += '<div class="ctx-dash-panel">';
    html += '  <h3><span>Balance FODA y Cobertura</span><span style="font-size:.75rem; font-weight:500; color:var(--color-muted);">Int ' + intCount + ' · Ext ' + extCount + '</span></h3>';
    html += '  <div class="ctx-foda-bar" title="F ' + m.foda.F + ' · D ' + m.foda.D + ' · O ' + m.foda.O + ' · A ' + m.foda.A + '">';
    if (m.clasificados > 0) {
      html += '    <div class="ctx-foda-seg ctx-foda-seg--F" style="width:' + segF + '%;"></div>';
      html += '    <div class="ctx-foda-seg ctx-foda-seg--D" style="width:' + segD + '%;"></div>';
      html += '    <div class="ctx-foda-seg ctx-foda-seg--O" style="width:' + segO + '%;"></div>';
      html += '    <div class="ctx-foda-seg ctx-foda-seg--A" style="width:' + segA + '%;"></div>';
    }
    html += '  </div>';
    html += '  <div style="font-size:.74rem; font-weight:700; color:var(--color-muted); margin-top:.45rem;">5 Fuerzas de Porter (' + m.porterCubiertas + '/5)</div>';
    html += '  <div class="ctx-dim-chips">';
    m.porterDims.forEach(function (d) {
      html += '<button type="button" class="ctx-dim-chip ' + (d.count ? 'is-covered' : 'is-empty') + '" data-dash-tab="porter">' + esc(d.nombre) + ' (' + d.count + ')</button>';
    });
    html += '  </div>';
    html += '  <div style="font-size:.74rem; font-weight:700; color:var(--color-muted); margin-top:.55rem;">PESTEL (' + m.pestelCubiertas + '/6)</div>';
    html += '  <div class="ctx-dim-chips">';
    m.pestelDims.forEach(function (d) {
      html += '<button type="button" class="ctx-dim-chip ' + (d.count ? 'is-covered' : 'is-empty') + '" data-dash-tab="pestel">' + esc(d.nombre) + ' (' + d.count + ')</button>';
    });
    html += '  </div>';
    html += '</div>';

    // Micro-panel 2: Mini Matriz 5x5 interactiva
    html += '<div class="ctx-dash-panel">';
    html += '  <h3><span>Matriz de Riesgos 5×5 (Tabla N°4)</span><span style="font-size:.74rem; font-weight:500; color:var(--color-muted);">Clic filtra riesgos</span></h3>';
    html += renderMiniMatrizHtml(m.matriz);
    html += '  <div class="ctx-dash-pills" style="margin-top:.55rem;">';
    ['EXTREMO', 'ALTO', 'MODERADO', 'BAJO'].forEach(function (sev) {
      html += '<button type="button" class="ctx-dash-chip" data-dash-tab="riesgos" data-dash-sev="' + sev + '" style="padding:.12rem .45rem; font-size:.71rem;' + (filtroSeveridadRiesgos === sev ? ' border-color:var(--color-primary);' : '') + '">' + sev + ': ' + m.severidades[sev] + '</button>';
    });
    if (m.severidades.sinEvaluar > 0) {
      html += '<button type="button" class="ctx-dash-chip ctx-dash-chip--warn" data-dash-tab="riesgos" data-dash-sev="PENDIENTE" style="padding:.12rem .45rem; font-size:.71rem;">Pend.: ' + m.severidades.sinEvaluar + '</button>';
    }
    html += '  </div>';
    html += '</div>';

    // Micro-panel 3: Ejecución PTR vs PAO y Recursos
    html += '<div class="ctx-dash-panel">';
    html += '  <h3><span>Ejecución PTR / PAO y Recursos</span><span style="font-size:.75rem; font-weight:500; color:var(--color-muted);">' + m.planesTotal + ' planes</span></h3>';
    html += '  <div style="font-size:.77rem; display:flex; justify-content:space-between; margin-bottom:.2rem;"><span>PTR — Riesgos (' + m.ptrTotal + ')</span><strong>' + m.avancePtr + '%</strong></div>';
    html += '  <div class="ctx-dash-progress" style="margin-bottom:.55rem;"><div class="ctx-dash-progress__fill" style="width:' + m.avancePtr + '%; background:#d97706;"></div></div>';
    html += '  <div style="font-size:.77rem; display:flex; justify-content:space-between; margin-bottom:.2rem;"><span>PAO — Oportunidades (' + m.paoTotal + ')</span><strong>' + m.avancePao + '%</strong></div>';
    html += '  <div class="ctx-dash-progress" style="margin-bottom:.6rem;"><div class="ctx-dash-progress__fill" style="width:' + m.avancePao + '%; background:#2563eb;"></div></div>';
    html += '  <div style="font-size:.75rem; color:var(--color-muted); margin-bottom:.5rem;">Acciones: <strong>' + m.accionesCompletadas + '</strong> al 100% · <strong>' + m.accionesEnCurso + '</strong> en curso · <strong>' + m.accionesSinIniciar + '</strong> en 0%</div>';
    html += '  <div class="ctx-dash-pills" style="margin-bottom:.45rem;">';
    ['DO', 'FA', 'DA', 'FO'].forEach(function (cr) {
      html += '<span class="ctx-dash-pill ctx-dash-pill--neutral">' + cr + ': ' + m.cruces[cr] + '</span>';
    });
    html += '  </div>';
    html += '  <div class="ctx-dash-pills">';
    cat.recursos_plan.forEach(function (rec) {
      html += '<span class="ctx-dash-pill ctx-dash-pill--neutral">' + esc(rec) + ': ' + (m.recursos[rec] || 0) + '</span>';
    });
    html += '  </div>';
    html += '</div>';

    html += '</div>';
    host.innerHTML = html;
  }

  function scheduleDashboardRender() {
    if (dashTimer) window.clearTimeout(dashTimer);
    dashTimer = window.setTimeout(function () {
      dashTimer = null;
      renderDashboard();
    }, 150);
  }

  function previewCodigosEnVivo() {
    var counters = { F: 0, D: 0, O: 0, A: 0 };
    var ordenPorter = {};
    cat.dimensiones_porter.forEach(function (d, i) { ordenPorter[d.clave] = i; });
    var ordenPestel = {};
    cat.dimensiones_pestel.forEach(function (d, i) { ordenPestel[d.clave] = i; });

    var rankTool = { porter: 0, pestel: 1, dpr: 2 };
    var ordenados = state.factores.slice().sort(function (a, b) {
      var ga = rankTool[a.herramienta] !== undefined ? rankTool[a.herramienta] : 9;
      var gb = rankTool[b.herramienta] !== undefined ? rankTool[b.herramienta] : 9;
      if (ga !== gb) return ga - gb;
      var da = a.herramienta === 'porter'
        ? (ordenPorter[a.dimension] !== undefined ? ordenPorter[a.dimension] : 99)
        : (a.herramienta === 'pestel'
          ? (ordenPestel[a.dimension] !== undefined ? ordenPestel[a.dimension] : 99)
          : (a.dimension === 'riesgo' ? 0 : 1));
      var db = b.herramienta === 'porter'
        ? (ordenPorter[b.dimension] !== undefined ? ordenPorter[b.dimension] : 99)
        : (b.herramienta === 'pestel'
          ? (ordenPestel[b.dimension] !== undefined ? ordenPestel[b.dimension] : 99)
          : (b.dimension === 'riesgo' ? 0 : 1));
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
          var toolLbl = it.herramienta === 'porter' ? 'Porter' : (it.herramienta === 'pestel' ? 'PESTEL' : 'DPR (Proceso)');
          html += '<div class="ctx-foda-item">';
          html += '  <span class="ctx-code-badge ctx-code--' + g.key + '">' + esc(it.codigo_foda || g.key) + '</span>';
          html += '  <div style="flex:1;"><div>' + esc(it.descripcion) + '</div><small style="color:var(--color-muted);">' + toolLbl + ' · ' + esc(it.dimension_nombre || it.dimension) + '</small>' + renderTrazaHtml(it) + '</div>';
          html += '</div>';
        });
      }
      html += '  </div></div>';
    });
    html += '</div>';
    html += renderPreliminaresDprHtml({ contextoGerencia: esConsolidado });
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
      html += '<p style="margin:0; font-size:.86rem; color:var(--color-muted);">Clasifica causas como <strong>Debilidad (D)</strong> o <strong>Amenaza (A)</strong> y guarda en Porter/PESTEL (o sincroniza DPRs activos) para poblar automáticamente los riesgos.</p></div>';
      html += renderPreliminaresDprHtml({ soloRiesgos: true, contextoGerencia: esConsolidado });
      container.innerHTML = html;
      return;
    }

    var visibles = [];
    state.riesgos.forEach(function (r, idx) {
      if (!filtroSeveridadRiesgos) {
        visibles.push({ r: r, idx: idx });
      } else if (filtroSeveridadRiesgos === 'PENDIENTE' && !r.severidad) {
        visibles.push({ r: r, idx: idx });
      } else if (r.severidad === filtroSeveridadRiesgos) {
        visibles.push({ r: r, idx: idx });
      }
    });

    if (filtroSeveridadRiesgos) {
      var lblFiltro = filtroSeveridadRiesgos === 'PENDIENTE' ? 'Pendientes de evaluar' : filtroSeveridadRiesgos;
      html += '<div class="ctx-filter-bar"><span>Filtrando riesgos por severidad: <strong>' + esc(lblFiltro) + '</strong> (' + visibles.length + ' de ' + state.riesgos.length + ')</span>';
      html += '<button type="button" class="btn btn--ghost btn--sm js-clear-risk-filter"><i class="fa-solid fa-xmark"></i> Ver todos</button></div>';
    }

    if (!visibles.length) {
      html += '<p style="margin:0; font-size:.86rem; color:var(--color-muted);">No hay riesgos que coincidan con el filtro seleccionado.</p></div>';
      container.innerHTML = html;
      return;
    }

    html += '<div class="table-wrapper"><table class="table ctx-risk-table">';
    html += '<colgroup><col style="width:6%;"><col style="width:21%;"><col style="width:9%;"><col style="width:12%;"><col style="width:12%;"><col style="width:12%;"><col style="width:10%;"><col style="width:18%;"></colgroup>';
    html += '<thead><tr><th>FODA</th><th>Riesgo</th><th>Origen</th><th>Tipo de Riesgo</th><th>Probabilidad</th><th>Impacto</th><th>Severidad</th><th>Tratamiento y Acción</th></tr></thead><tbody>';

    visibles.forEach(function (entry) {
      var r = entry.r;
      var idx = entry.idx;
      var sevHtml = r.severidad
        ? '<span class="ctx-sev ctx-sev--' + r.severidad + '">' + esc(r.severidad) + ' (' + r.nivel_severidad + ')</span>'
        : '<span style="color:var(--color-muted); font-size:.8rem;">Pendiente</span>';
      if (r.severidad === 'ALTO' || r.severidad === 'EXTREMO') {
        sevHtml += '<div style="font-size:.72rem; font-weight:700; color:#9a3412; margin-top:.25rem;">Requiere PTR</div>';
      }
      html += '<tr data-ridx="' + idx + '">';
      html += '<td><span class="ctx-code-badge ctx-code--' + (r.origen === 'interno' ? 'D' : 'A') + '">' + esc(r.codigo_foda) + '</span></td>';
      html += '<td><div style="font-size:.84rem;">' + esc(r.descripcion) + '</div><small style="color:var(--color-muted);">' + esc(r.dimension_nombre) + '</small>' + renderTrazaHtml(r) + '</td>';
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
    html += renderPreliminaresDprHtml({ soloRiesgos: true, contextoGerencia: esConsolidado });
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
      html += '    <div><strong>' + esc(plan.codigo_plan) + '</strong> · <span class="ctx-code-badge ctx-code--' + esc(letraFoda) + '">' + esc(plan.codigo_foda) + '</span> <span style="font-size:.9rem;">' + esc(plan.factor_descripcion) + '</span>' + renderTrazaHtml(plan) + '</div>';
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

  function aportesFiltrados() {
    var lista = state.aportes_departamentales || [];
    var qNorm = String(filtroAportes.q || '').trim().toLowerCase();
    return lista.filter(function (ap) {
      if (filtroAportes.depto && ap.departamento_codigo !== filtroAportes.depto) return false;
      if (filtroAportes.clasif && ap.clasificacion !== filtroAportes.clasif) return false;
      if (filtroAportes.decision && ap.decision_gerencia !== filtroAportes.decision) return false;
      if (qNorm) {
        var blob = (ap.descripcion + ' ' + ap.departamento_codigo + ' ' + (ap.origen_dpr_codigo || '') + ' ' + (ap.creado_por_nombre || '')).toLowerCase();
        if (blob.indexOf(qNorm) === -1) return false;
      }
      return true;
    });
  }

  function renderAportesCardHtml(ap) {
    var decBadge = '<span class="badge badge--secondary">Pendiente</span>';
    if (ap.decision_gerencia === 'aceptado') decBadge = '<span class="badge badge--success">Aceptado en Consolidado</span>';
    else if (ap.decision_gerencia === 'descartado') decBadge = '<span class="badge badge--danger">Descartado</span>';

    var html = '<div class="ctx-aporte-item" data-ap-id="' + ap.id + '">';
    html += '  <div class="ctx-aporte-top">';
    html += '    <div style="display:flex; gap:.4rem; flex-wrap:wrap; align-items:center;">';
    html += '      <span class="badge badge--info">' + esc(ap.departamento_codigo) + '</span>';
    if (ap.clasificacion) {
      html += '      <span class="ctx-code-badge ctx-code--' + esc(ap.clasificacion) + '">' + esc(ap.codigo_foda || ap.clasificacion) + '</span>';
    }
    html += '      <span style="font-size:.78rem; color:var(--color-muted);">' + esc(ap.herramienta_label || ap.herramienta) + ' · ' + esc(ap.dimension_nombre || ap.dimension) + '</span>';
    html += '    </div>';
    html += '    <div>' + decBadge + '</div>';
    html += '  </div>';
    html += '  <div style="font-size:.88rem; margin-bottom:.25rem;">' + esc(ap.descripcion) + '</div>';
    html += renderTrazaHtml(ap);
    if (ap.decidido_por_nombre) {
      html += '<div style="font-size:.75rem; color:var(--color-muted); margin-top:.25rem;">Decisión por <strong>' + esc(ap.decidido_por_nombre) + '</strong>' + (ap.decidido_en_display ? (' · ' + esc(ap.decidido_en_display)) : '') + (ap.nota_decision ? (' — "' + esc(ap.nota_decision) + '"') : '') + '</div>';
    }
    if (puedeEditar) {
      html += '  <div class="ctx-aporte-actions">';
      html += '    <input type="text" class="form-input js-ap-nota" style="flex:1 1 220px;" placeholder="Justificación / acuerdo de reunión GG (opcional)..." value="' + esc(ap.nota_decision || '') + '">';
      html += '    <button type="button" class="btn btn--sm ' + (ap.decision_gerencia === 'aceptado' ? 'btn--primary' : 'btn--ghost') + ' js-decidir-aporte" data-fid="' + ap.id + '" data-decision="aceptado"><i class="fa-solid fa-check"></i> Aceptar</button>';
      html += '    <button type="button" class="btn btn--sm ' + (ap.decision_gerencia === 'descartado' ? 'btn--danger' : 'btn--ghost') + ' js-decidir-aporte" data-fid="' + ap.id + '" data-decision="descartado"><i class="fa-solid fa-xmark"></i> Descartar</button>';
      html += '    <button type="button" class="btn btn--sm btn--ghost js-decidir-aporte" data-fid="' + ap.id + '" data-decision="pendiente">Pendiente</button>';
      html += '  </div>';
    }
    html += '</div>';
    return html;
  }

  function renderAportes() {
    var container = document.getElementById('tab-aportes');
    if (!container || !esConsolidado) return;
    var todos = state.aportes_departamentales || [];
    var deptosUnicos = [];
    var seenD = {};
    todos.forEach(function (a) {
      if (!seenD[a.departamento_codigo]) {
        seenD[a.departamento_codigo] = a.departamento_nombre;
        deptosUnicos.push({ cod: a.departamento_codigo, nom: a.departamento_nombre });
      }
    });
    var vis = aportesFiltrados();
    var html = '<div class="ctx-dim-card">';
    html += '<div class="ctx-dim-head"><h3><i class="fa-solid fa-layer-group"></i> Curación de Aportes Departamentales (Consolidado GG)</h3><span class="badge badge--secondary">' + vis.length + ' de ' + todos.length + '</span></div>';
    html += '<p style="font-size:.82rem; color:var(--color-muted); margin-top:0;">Revisa con tu equipo los elementos reportados por cada área (Porter, PESTEL y DPR) y decide cuáles pasan al consolidado corporativo.</p>';
    html += '<div class="ctx-filter-bar" style="gap:.5rem;">';
    html += '  <select class="form-input form-select js-ap-f-depto" style="max-width:210px;"><option value="">Todos los deptos</option>';
    deptosUnicos.forEach(function (d) {
      html += '<option value="' + esc(d.cod) + '"' + (filtroAportes.depto === d.cod ? ' selected' : '') + '>' + esc(d.cod + ' — ' + d.nom) + '</option>';
    });
    html += '  </select>';
    html += '  <select class="form-input form-select js-ap-f-clasif" style="max-width:165px;"><option value="">Todo FODA</option><option value="F"' + (filtroAportes.clasif === 'F' ? ' selected' : '') + '>Fortalezas (F)</option><option value="D"' + (filtroAportes.clasif === 'D' ? ' selected' : '') + '>Debilidades (D)</option><option value="O"' + (filtroAportes.clasif === 'O' ? ' selected' : '') + '>Oportunidades (O)</option><option value="A"' + (filtroAportes.clasif === 'A' ? ' selected' : '') + '>Amenazas (A)</option></select>';
    html += '  <select class="form-input form-select js-ap-f-dec" style="max-width:170px;"><option value="">Todas las decisiones</option><option value="pendiente"' + (filtroAportes.decision === 'pendiente' ? ' selected' : '') + '>Pendientes</option><option value="aceptado"' + (filtroAportes.decision === 'aceptado' ? ' selected' : '') + '>Aceptados</option><option value="descartado"' + (filtroAportes.decision === 'descartado' ? ' selected' : '') + '>Descartados</option></select>';
    html += '  <input type="text" class="form-input js-ap-f-q" style="flex:1 1 180px;" placeholder="Filtrar texto, DPR o autor..." value="' + esc(filtroAportes.q) + '">';
    html += '</div>';
    if (!vis.length) {
      html += '<p style="margin:0; font-size:.85rem; color:var(--color-muted);">No hay aportes departamentales que coincidan con el filtro.</p>';
    } else {
      vis.forEach(function (ap) { html += renderAportesCardHtml(ap); });
    }
    html += '</div>';
    html += renderPreliminaresDprHtml({ contextoGerencia: true });
    container.innerHTML = html;
  }

  function decidirAporte(factorId, decision, nota) {
    if (!puedeEditar || savingInProgress || !urls.decidir_aporte) return;
    setSavingState(true);
    setStatus('Registrando decisión de Gerencia General...', false);
    postJson(urls.decidir_aporte, {
      factor_id: factorId,
      decision: decision,
      nota: nota || '',
    }).then(function (data) {
      state = data.analisis;
      renderAll();
      setStatus('Decisión guardada y consolidado actualizado.', false);
    }).catch(function (err) {
      setStatus(err.message, true);
    }).finally(function () {
      setSavingState(false);
    });
  }

  function renderEjecutivo() {
    var viewExec = document.getElementById('ctx-view-ejecutivo');
    if (!viewExec || viewExec.hidden) return;

    if (esConsolidado) {
      var hostAp = document.getElementById('exec-aportes-host');
      if (hostAp) {
        var todosAp = state.aportes_departamentales || [];
        var hAp = '<div class="ctx-dim-head"><h3>Aportes Departamentales para Decisión GG (' + todosAp.length + ')</h3></div>';
        if (!todosAp.length) {
          hAp += '<p style="margin:0; font-size:.85rem; color:var(--color-muted);">Sin aportes departamentales registrados en este año.</p>';
        } else {
          hAp += '<div class="table-wrapper"><table class="ctx-exec-table"><thead><tr><th>Depto</th><th>FODA</th><th>Descripción y Trazabilidad</th><th>Decisión / Justificación</th></tr></thead><tbody>';
          todosAp.forEach(function (ap) {
            hAp += '<tr data-ap-id="' + ap.id + '">';
            hAp += '<td><strong>' + esc(ap.departamento_codigo) + '</strong><div style="font-size:.73rem; color:var(--color-muted);">' + esc(ap.herramienta_label || ap.herramienta) + '</div></td>';
            hAp += '<td><span class="ctx-code-badge ctx-code--' + esc(ap.clasificacion || 'F') + '">' + esc(ap.codigo_foda || ap.clasificacion || '—') + '</span></td>';
            hAp += '<td>' + esc(ap.descripcion) + renderTrazaHtml(ap) + '</td>';
            hAp += '<td>';
            if (puedeEditar) {
              hAp += '<input type="text" class="form-input js-ap-nota" style="margin-bottom:.35rem;" placeholder="Nota GG..." value="' + esc(ap.nota_decision || '') + '">';
              hAp += '<div style="display:flex; gap:.3rem; flex-wrap:wrap;">';
              hAp += '<button type="button" class="btn btn--sm ' + (ap.decision_gerencia === 'aceptado' ? 'btn--primary' : 'btn--ghost') + ' js-decidir-aporte" data-fid="' + ap.id + '" data-decision="aceptado">Aceptar</button>';
              hAp += '<button type="button" class="btn btn--sm ' + (ap.decision_gerencia === 'descartado' ? 'btn--danger' : 'btn--ghost') + ' js-decidir-aporte" data-fid="' + ap.id + '" data-decision="descartado">Descartar</button>';
              hAp += '</div>';
            } else {
              hAp += '<strong>' + esc(ap.decision_gerencia || 'pendiente') + '</strong>' + (ap.nota_decision ? ('<div>' + esc(ap.nota_decision) + '</div>') : '');
            }
            hAp += '</td></tr>';
          });
          hAp += '</tbody></table></div>';
        }
        hostAp.innerHTML = hAp;
      }
    }

    var hostFoda = document.getElementById('exec-foda-host');
    if (hostFoda) {
      var fodaItems = state.factores.filter(function (f) { return Boolean(f.clasificacion); });
      var hf = '<div class="ctx-dim-head"><h3>Matriz FODA Consolidada (' + fodaItems.length + ')</h3></div>';
      if (!fodaItems.length) {
        hf += '<p style="margin:0; font-size:.85rem; color:var(--color-muted);">Sin factores clasificados en FODA.</p>';
      } else {
        hf += '<div class="table-wrapper"><table class="ctx-exec-table"><thead><tr><th>Código</th><th>Categoría</th><th>Descripción</th><th>Origen / Herramienta</th><th>Trazabilidad</th></tr></thead><tbody>';
        fodaItems.forEach(function (it) {
          var toolLbl = it.herramienta === 'porter' ? 'Porter' : (it.herramienta === 'pestel' ? 'PESTEL' : 'DPR');
          hf += '<tr><td><span class="ctx-code-badge ctx-code--' + esc(it.clasificacion) + '">' + esc(it.codigo_foda || it.clasificacion) + '</span></td>';
          hf += '<td>' + esc(it.clasificacion) + '</td>';
          hf += '<td>' + esc(it.descripcion) + '</td>';
          hf += '<td>' + esc(toolLbl) + ' · ' + esc(it.dimension_nombre || it.dimension) + (it.origen_dpr_codigo ? (' (' + esc(it.origen_dpr_codigo) + ')') : '') + '</td>';
          hf += '<td>' + esc(it.origen_departamento_codigo || '') + (it.actualizado_por_nombre ? (' · ' + esc(it.actualizado_por_nombre)) : '') + (it.actualizado_display ? (' · ' + esc(it.actualizado_display)) : '') + '</td></tr>';
        });
        hf += '</tbody></table></div>';
      }
      hostFoda.innerHTML = hf;
    }

    var hostOrig = document.getElementById('exec-origenes-host');
    if (hostOrig) {
      var ho = '<div class="ctx-dim-head"><h3>Causas Registradas: Porter, PESTEL y DPR (' + state.factores.length + ')</h3></div>';
      if (!state.factores.length) {
        ho += '<p style="margin:0; font-size:.85rem; color:var(--color-muted);">Sin causas registradas aún.</p>';
      } else {
        ho += '<div class="table-wrapper"><table class="ctx-exec-table"><thead><tr><th>Herramienta</th><th>Dimensión</th><th>FODA</th><th>Descripción</th><th>Autor / DPR</th></tr></thead><tbody>';
        state.factores.forEach(function (f) {
          var toolLbl = f.herramienta === 'porter' ? 'Porter' : (f.herramienta === 'pestel' ? 'PESTEL' : 'DPR');
          ho += '<tr><td>' + esc(toolLbl) + '</td><td>' + esc(f.dimension_nombre || f.dimension) + '</td><td>' + esc(f.codigo_foda || '—') + '</td><td>' + esc(f.descripcion) + '</td><td>' + esc(f.creado_por_nombre || f.actualizado_por_nombre || '—') + (f.origen_dpr_codigo ? (' · ' + esc(f.origen_dpr_codigo)) : '') + '</td></tr>';
        });
        ho += '</tbody></table></div>';
      }
      hostOrig.innerHTML = ho;
    }

    var hostRie = document.getElementById('exec-riesgos-host');
    if (hostRie) {
      var hr = '<div class="ctx-dim-head"><h3>Evaluación de Riesgos (' + state.riesgos.length + ')</h3>' + (puedeEditar ? '<button type="button" class="btn btn--primary btn--sm js-exec-save" data-sec="riesgos"><i class="fa-solid fa-floppy-disk"></i> Guardar Riesgos</button>' : '') + '</div>';
      if (!state.riesgos.length) {
        hr += '<p style="margin:0; font-size:.85rem; color:var(--color-muted);">Sin riesgos activos para evaluar.</p>';
      } else {
        hr += '<div class="table-wrapper"><table class="ctx-exec-table"><thead><tr><th>FODA</th><th>Riesgo y Trazabilidad</th><th>Tipo</th><th>Prob.</th><th>Imp.</th><th>Severidad</th><th>Tratamiento y Acción</th></tr></thead><tbody>';
        state.riesgos.forEach(function (r, idx) {
          var sevHtml = r.severidad ? ('<span class="ctx-sev ctx-sev--' + r.severidad + '">' + esc(r.severidad) + ' (' + r.nivel_severidad + ')</span>') : 'Pendiente';
          hr += '<tr data-ridx="' + idx + '">';
          hr += '<td><span class="ctx-code-badge ctx-code--' + (r.origen === 'interno' ? 'D' : 'A') + '">' + esc(r.codigo_foda) + '</span></td>';
          hr += '<td>' + esc(r.descripcion) + renderTrazaHtml(r) + '</td>';
          hr += '<td><select class="form-input form-select js-exec-r-tipo" ' + (puedeEditar ? '' : 'disabled') + '><option value="">—</option>';
          cat.tipos_riesgo.forEach(function (t) { hr += '<option value="' + esc(t.clave) + '"' + (r.tipo_riesgo === t.clave ? ' selected' : '') + '>' + esc(t.nombre) + '</option>'; });
          hr += '</select></td>';
          hr += '<td><select class="form-input form-select js-exec-r-prob" ' + (puedeEditar ? '' : 'disabled') + '><option value="">—</option>';
          cat.escala_probabilidad.forEach(function (p) { hr += '<option value="' + p.valor + '"' + (Number(r.probabilidad) === p.valor ? ' selected' : '') + '>' + p.valor + '</option>'; });
          hr += '</select></td>';
          hr += '<td><select class="form-input form-select js-exec-r-imp" ' + (puedeEditar ? '' : 'disabled') + '><option value="">—</option>';
          cat.escala_impacto.forEach(function (im) { hr += '<option value="' + im.valor + '"' + (Number(r.impacto) === im.valor ? ' selected' : '') + '>' + im.valor + '</option>'; });
          hr += '</select></td>';
          hr += '<td class="js-exec-r-sev">' + sevHtml + '</td>';
          hr += '<td><select class="form-input form-select js-exec-r-trat" style="margin-bottom:.3rem;" ' + (puedeEditar ? '' : 'disabled') + '><option value="">—</option>';
          cat.opciones_tratamiento.forEach(function (op) { hr += '<option value="' + esc(op.clave) + '"' + (r.opcion_tratamiento === op.clave ? ' selected' : '') + '>' + esc(op.nombre) + '</option>'; });
          hr += '</select><input type="text" class="form-input js-exec-r-accion" placeholder="Acción..." value="' + esc(r.accion_abordar) + '" ' + (puedeEditar ? '' : 'disabled') + '></td>';
          hr += '</tr>';
        });
        hr += '</tbody></table></div>';
      }
      hostRie.innerHTML = hr;
    }

    var hostPl = document.getElementById('exec-planes-host');
    if (hostPl) {
      var allP = state.ptr.concat(state.pao);
      var hp = '<div class="ctx-dim-head"><h3>Planes PTR y PAO (' + allP.length + ')</h3>' + (puedeEditar ? '<button type="button" class="btn btn--primary btn--sm js-exec-save" data-sec="planes"><i class="fa-solid fa-floppy-disk"></i> Guardar Planes</button>' : '') + '</div>';
      if (!allP.length) {
        hp += '<p style="margin:0; font-size:.85rem; color:var(--color-muted);">Sin planes PTR/PAO activos.</p>';
      } else {
        hp += '<div class="table-wrapper"><table class="ctx-exec-table"><thead><tr><th>Plan</th><th>FODA</th><th>Cruce / Factores</th><th>Estrategia</th><th>Responsables</th><th>Avance</th></tr></thead><tbody>';
        state.ptr.forEach(function (pl, idx) {
          hp += '<tr data-ptype="PTR" data-pidx="' + idx + '"><td><strong>' + esc(pl.codigo_plan) + '</strong></td><td>' + esc(pl.codigo_foda) + '<div style="font-size:.75rem; color:var(--color-muted);">' + esc(pl.factor_descripcion) + '</div>' + renderTrazaHtml(pl) + '</td>';
          hp += '<td><strong>' + esc(pl.tipo_cruce || '—') + '</strong><input type="text" class="form-input js-exec-p-rel" style="margin-top:.25rem;" value="' + esc(pl.factores_relacionados) + '" ' + (puedeEditar ? '' : 'disabled') + '></td>';
          hp += '<td><textarea rows="2" class="form-input js-exec-p-est" ' + (puedeEditar ? '' : 'disabled') + '>' + esc(pl.estrategia) + '</textarea></td>';
          hp += '<td><input type="text" class="form-input js-exec-p-resp" value="' + esc(pl.responsables) + '" ' + (puedeEditar ? '' : 'disabled') + '></td>';
          hp += '<td><strong>' + pl.avance_promedio + '%</strong></td></tr>';
        });
        state.pao.forEach(function (pl, idx) {
          hp += '<tr data-ptype="PAO" data-pidx="' + idx + '"><td><strong>' + esc(pl.codigo_plan) + '</strong></td><td>' + esc(pl.codigo_foda) + '<div style="font-size:.75rem; color:var(--color-muted);">' + esc(pl.factor_descripcion) + '</div>' + renderTrazaHtml(pl) + '</td>';
          hp += '<td><strong>FO</strong><input type="text" class="form-input js-exec-p-rel" style="margin-top:.25rem;" value="' + esc(pl.factores_relacionados) + '" ' + (puedeEditar ? '' : 'disabled') + '></td>';
          hp += '<td><textarea rows="2" class="form-input js-exec-p-est" ' + (puedeEditar ? '' : 'disabled') + '>' + esc(pl.estrategia) + '</textarea></td>';
          hp += '<td><input type="text" class="form-input js-exec-p-resp" value="' + esc(pl.responsables) + '" ' + (puedeEditar ? '' : 'disabled') + '></td>';
          hp += '<td><strong>' + pl.avance_promedio + '%</strong></td></tr>';
        });
        hp += '</tbody></table></div>';
      }
      hostPl.innerHTML = hp;
    }

    var secPrelim = document.getElementById('exec-preliminares');
    var hostPrelim = document.getElementById('exec-preliminares-host');
    if (secPrelim && hostPrelim) {
      var prelimHtml = renderPreliminaresDprHtml({ contextoGerencia: esConsolidado });
      hostPrelim.innerHTML = prelimHtml;
      secPrelim.hidden = !prelimHtml;
    }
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
    renderDashboard();
    renderAportes();
    renderHerramienta('porter', 'tab-porter', cat.dimensiones_porter);
    renderHerramienta('pestel', 'tab-pestel', cat.dimensiones_pestel);
    renderFoda();
    renderRiesgos();
    renderPlanes();
    renderEjecutivo();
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

  function guardarSecciones(secciones) {
    if (!puedeEditar || savingInProgress || !secciones.length) return;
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

  function guardarTabActual() {
    if (!puedeEditar || savingInProgress) return;
    var secciones = [];
    if (dirty.factores) secciones.push('factores');
    if (dirty.riesgos) secciones.push('riesgos');
    if (dirty.planes) secciones.push('planes');
    if (!secciones.length) {
      if (activeEstilo === 'ejecutivo') {
        secciones = ['riesgos', 'planes'];
      } else if (activeTab === 'porter' || activeTab === 'pestel' || activeTab === 'foda') {
        secciones.push('factores');
      } else if (activeTab === 'riesgos') {
        secciones.push('riesgos');
      } else if (activeTab === 'planes') {
        secciones.push('planes');
      }
    }
    guardarSecciones(secciones);
  }

  function aplicarEstilo(nuevoEstilo, persistir) {
    activeEstilo = nuevoEstilo === 'ejecutivo' ? 'ejecutivo' : 'interactivo';
    var vInt = document.getElementById('ctx-view-interactivo');
    var vExec = document.getElementById('ctx-view-ejecutivo');
    if (vInt) vInt.hidden = (activeEstilo === 'ejecutivo');
    if (vExec) vExec.hidden = (activeEstilo !== 'ejecutivo');
    document.querySelectorAll('.js-style-btn').forEach(function (btn) {
      var activo = btn.dataset.estilo === activeEstilo;
      btn.classList.toggle('btn--primary', activo);
      btn.classList.toggle('btn--ghost', !activo);
    });
    if (activeEstilo === 'ejecutivo') renderEjecutivo();
    if (persistir && urls.cambiar_estilo) {
      postJson(urls.cambiar_estilo, { estilo: activeEstilo }).catch(function () {});
    }
  }

  function activarTab(tabName, opts) {
    var opciones = opts || {};
    activeTab = tabName;
    document.querySelectorAll('.ctx-tab').forEach(function (b) {
      var active = b.dataset.tab === activeTab;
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
    if (activeTab === 'riesgos' && Object.prototype.hasOwnProperty.call(opciones, 'filtroSev')) {
      filtroSeveridadRiesgos = opciones.filtroSev || '';
      renderRiesgos();
      renderDashboard();
    }
    if (opciones.scroll) {
      var tabsBar = document.querySelector('.ctx-tabs');
      if (tabsBar && typeof tabsBar.scrollIntoView === 'function') {
        tabsBar.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      }
    }
  }

  document.querySelectorAll('.ctx-tab').forEach(function (btn) {
    btn.addEventListener('click', function () {
      activarTab(btn.dataset.tab);
    });
  });

  var dashHost = document.getElementById('ctx-dashboard');
  if (dashHost) {
    dashHost.addEventListener('click', function (ev) {
      var toggleBtn = ev.target.closest('[data-dash-toggle]');
      if (toggleBtn) {
        dashDetailOpen = !dashDetailOpen;
        guardarPreferenciaDash(dashDetailOpen);
        renderDashboard();
        return;
      }
      var saveChip = ev.target.closest('[data-dash-save]');
      if (saveChip) {
        guardarTabActual();
        return;
      }
      var tabTrigger = ev.target.closest('[data-dash-tab]');
      if (tabTrigger) {
        var opts = { scroll: true };
        if (Object.prototype.hasOwnProperty.call(tabTrigger.dataset, 'dashSev')) {
          opts.filtroSev = tabTrigger.dataset.dashSev;
        }
        activarTab(tabTrigger.dataset.dashTab, opts);
      }
    });
  }

  var btnSave = document.getElementById('btn-guardar-activo');
  if (btnSave) btnSave.addEventListener('click', guardarTabActual);

  var btnSyncDprs = document.getElementById('btn-sincronizar-dprs');
  if (btnSyncDprs) {
    btnSyncDprs.addEventListener('click', function () {
      if (!puedeEditar || savingInProgress || !urls.sincronizar_dprs) return;
      if (hasUnsavedChanges()) {
        setStatus('Guarda tus cambios pendientes antes de sincronizar los DPRs activos.', true);
        return;
      }
      setSavingState(true);
      setStatus('Sincronizando DPRs activos del departamento...', false);
      postJson(urls.sincronizar_dprs, {}).then(function (data) {
        state = data.analisis;
        renderAll();
        var r = data.resumen || {};
        setStatus(
          'Sincronización completada: ' + (r.factores_sincronizados || 0) +
          ' ítem(s) desde ' + (r.dprs_procesados || 0) + ' DPR(s) activo(s).',
          false
        );
      }).catch(function (err) {
        setStatus(err.message, true);
      }).finally(function () {
        setSavingState(false);
      });
    });
  }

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
        renderDashboard();
      }
    });
    el.addEventListener('input', function (ev) {
      if (ev.target.classList.contains('js-f-desc')) {
        var row = ev.target.closest('.ctx-factor-row');
        var idx = parseInt(row.dataset.idx, 10);
        state.factores[idx].descripcion = ev.target.value;
        markDirty('factores');
        scheduleDashboardRender();
      }
    });
  });

  var tabRiesgos = document.getElementById('tab-riesgos');
  tabRiesgos.addEventListener('click', function (ev) {
    if (ev.target.closest('#btn-toggle-ref-tablas')) {
      refTablasAbiertas = !refTablasAbiertas;
      var ref = document.getElementById('ctx-ref-tablas');
      if (ref) ref.hidden = !refTablasAbiertas;
      return;
    }
    if (ev.target.closest('.js-clear-risk-filter')) {
      filtroSeveridadRiesgos = '';
      renderRiesgos();
      renderDashboard();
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
    renderDashboard();
  });
  tabRiesgos.addEventListener('input', function (ev) {
    var tr = ev.target.closest('tr[data-ridx]');
    if (!tr) return;
    if (ev.target.classList.contains('js-r-accion')) {
      state.riesgos[parseInt(tr.dataset.ridx, 10)].accion_abordar = ev.target.value;
      markDirty('riesgos');
      scheduleDashboardRender();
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
      renderDashboard();
      return;
    }
    var delBtn = ev.target.closest('.js-del-accion');
    if (delBtn) {
      var row = delBtn.closest('.ctx-accion-row');
      plan.acciones.splice(parseInt(row.dataset.aidx, 10), 1);
      recalcAvgCard(card, plan);
      markDirty('planes');
      renderPlanes();
      renderDashboard();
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
    renderDashboard();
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
    scheduleDashboardRender();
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

  document.querySelectorAll('.js-style-btn').forEach(function (btn) {
    btn.addEventListener('click', function () {
      aplicarEstilo(btn.dataset.estilo, true);
    });
  });

  var tabAportes = document.getElementById('tab-aportes');
  if (tabAportes) {
    tabAportes.addEventListener('click', function (ev) {
      var btn = ev.target.closest('.js-decidir-aporte');
      if (!btn) return;
      var card = btn.closest('[data-ap-id]');
      var notaInp = card ? card.querySelector('.js-ap-nota') : null;
      decidirAporte(Number(btn.dataset.fid), btn.dataset.decision, notaInp ? notaInp.value : '');
    });
    tabAportes.addEventListener('change', function (ev) {
      if (ev.target.classList.contains('js-ap-f-depto')) { filtroAportes.depto = ev.target.value; renderAportes(); }
      if (ev.target.classList.contains('js-ap-f-clasif')) { filtroAportes.clasif = ev.target.value; renderAportes(); }
      if (ev.target.classList.contains('js-ap-f-dec')) { filtroAportes.decision = ev.target.value; renderAportes(); }
    });
    tabAportes.addEventListener('input', function (ev) {
      if (ev.target.classList.contains('js-ap-f-q')) { filtroAportes.q = ev.target.value; renderAportes(); }
    });
  }

  var viewExecEl = document.getElementById('ctx-view-ejecutivo');
  if (viewExecEl) {
    viewExecEl.addEventListener('click', function (ev) {
      var decBtn = ev.target.closest('.js-decidir-aporte');
      if (decBtn) {
        var row = decBtn.closest('[data-ap-id]');
        var nota = row ? row.querySelector('.js-ap-nota') : null;
        decidirAporte(Number(decBtn.dataset.fid), decBtn.dataset.decision, nota ? nota.value : '');
        return;
      }
      var saveBtn = ev.target.closest('.js-exec-save');
      if (saveBtn) {
        guardarSecciones([saveBtn.dataset.sec]);
      }
    });
    viewExecEl.addEventListener('change', function (ev) {
      var tr = ev.target.closest('tr[data-ridx]');
      if (tr) {
        var r = state.riesgos[parseInt(tr.dataset.ridx, 10)];
        if (ev.target.classList.contains('js-exec-r-tipo')) { r.tipo_riesgo = ev.target.value; markDirty('riesgos'); }
        if (ev.target.classList.contains('js-exec-r-trat')) { r.opcion_tratamiento = ev.target.value; markDirty('riesgos'); }
        if (ev.target.classList.contains('js-exec-r-prob') || ev.target.classList.contains('js-exec-r-imp')) {
          if (ev.target.classList.contains('js-exec-r-prob')) r.probabilidad = ev.target.value ? Number(ev.target.value) : null;
          if (ev.target.classList.contains('js-exec-r-imp')) r.impacto = ev.target.value ? Number(ev.target.value) : null;
          markDirty('riesgos');
          var calc = calcularSeveridadLocal(r.probabilidad, r.impacto);
          r.severidad = calc.severidad;
          r.nivel_severidad = calc.nivel;
          r.requiere_ptr = calc.severidad === 'ALTO' || calc.severidad === 'EXTREMO';
          var sevCell = tr.querySelector('.js-exec-r-sev');
          if (sevCell) {
            sevCell.innerHTML = r.severidad ? ('<span class="ctx-sev ctx-sev--' + r.severidad + '">' + esc(r.severidad) + ' (' + r.nivel_severidad + ')</span>') : 'Pendiente';
          }
        }
        renderDashboard();
      }
    });
    viewExecEl.addEventListener('input', function (ev) {
      var trR = ev.target.closest('tr[data-ridx]');
      if (trR && ev.target.classList.contains('js-exec-r-accion')) {
        state.riesgos[parseInt(trR.dataset.ridx, 10)].accion_abordar = ev.target.value;
        markDirty('riesgos');
        return;
      }
      var trP = ev.target.closest('tr[data-ptype]');
      if (trP) {
        var pl = (trP.dataset.ptype === 'PTR' ? state.ptr : state.pao)[parseInt(trP.dataset.pidx, 10)];
        if (ev.target.classList.contains('js-exec-p-rel')) { pl.factores_relacionados = ev.target.value; markDirty('planes'); }
        if (ev.target.classList.contains('js-exec-p-est')) { pl.estrategia = ev.target.value; markDirty('planes'); }
        if (ev.target.classList.contains('js-exec-p-resp')) { pl.responsables = ev.target.value; markDirty('planes'); }
      }
    });
  }

  renderAll();
})();
