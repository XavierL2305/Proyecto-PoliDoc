/* === Captura periódica de mediciones, semáforo, gráfico SVG y Ficha SGC-FOR-018 === */
(function () {
  'use strict';

  function parseJsonSafe(resp) {
    return resp.text().then(function (txt) {
      var data = null;
      try { data = txt ? JSON.parse(txt) : null; } catch (e) { data = null; }
      return { ok: resp.ok, status: resp.status, data: data };
    });
  }

  function svgEl(tag, attrs, text) {
    var node = document.createElementNS('http://www.w3.org/2000/svg', tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (k) {
        node.setAttribute(k, String(attrs[k]));
      });
    }
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function badgeHtmlFor(sem, largo) {
    if (sem === 'verde') {
      return '<span class="ind-sem-badge ind-sem-verde">' + (largo ? '● Verde · Óptimo' : '● Verde') + '</span>';
    }
    if (sem === 'amarillo') {
      return '<span class="ind-sem-badge ind-sem-amarillo">' + (largo ? '● Amarillo · Alerta' : '● Amarillo') + '</span>';
    }
    if (sem === 'rojo') {
      return '<span class="ind-sem-badge ind-sem-rojo">' + (largo ? '● Rojo · Crítico' : '● Rojo') + '</span>';
    }
    return '<span class="ind-sem-badge ind-sem-vacio">' + (largo ? 'Sin medición' : '—') + '</span>';
  }

  function colorForSemaforo(sem) {
    if (sem === 'verde') return '#16A34A';
    if (sem === 'amarillo') return '#D97706';
    if (sem === 'rojo') return '#DC2626';
    return '#64748B';
  }

  function init() {
    var root = document.getElementById('ind-detail-root');
    if (!root) return;

    var csrf = root.dataset.csrf || '';
    var anio = Number(root.dataset.anio || new Date().getFullYear());
    var empresa = root.dataset.empresa || '';
    var reqDen = root.dataset.requiereDen === 'true';
    var esCompuesta = root.dataset.formulaCompuesta === 'true';
    var unidad = root.dataset.unidad || '';
    var apiGuardar = root.dataset.apiGuardarMed || '';
    var apiEliminarTpl = root.dataset.apiEliminarMedTpl || '';
    var apiFicha = root.dataset.apiFicha || '';

    var serieEl = document.getElementById('ind-serie-grafico-data');
    var serie = [];
    if (serieEl) {
      try { serie = JSON.parse(serieEl.textContent) || []; } catch (e) { serie = []; }
    }

    var svg = document.getElementById('ind-chart-svg');
    var feedbackEl = document.getElementById('ind-med-feedback');

    function setFeedback(msg, isError) {
      if (!feedbackEl) return;
      feedbackEl.textContent = msg;
      feedbackEl.style.color = isError ? '#DC2626' : '#16A34A';
    }

    function drawChart() {
      if (!svg) return;
      svg.innerHTML = '';
      var W = 760, H = 220;
      var padL = 46, padR = 20, padT = 22, padB = 34;
      var plotW = W - padL - padR;
      var plotH = H - padT - padB;

      var metaRaw = parseFloat(root.dataset.metaVal || '');
      var amarRaw = parseFloat(root.dataset.umbralAmarillo || '');
      var maxVal = 0;
      serie.forEach(function (pt) {
        if (pt.valor !== null && pt.valor !== undefined && !isNaN(pt.valor)) {
          maxVal = Math.max(maxVal, Number(pt.valor));
        }
      });
      if (!isNaN(metaRaw)) maxVal = Math.max(maxVal, metaRaw);
      if (!isNaN(amarRaw)) maxVal = Math.max(maxVal, amarRaw);
      if (maxVal <= 0) maxVal = 100;
      maxVal = maxVal * 1.12;

      function yPos(val) {
        return padT + plotH - (Math.max(0, Number(val)) / maxVal) * plotH;
      }

      // Eje base y líneas guía
      [0, 0.25, 0.5, 0.75, 1].forEach(function (frac) {
        var v = maxVal * frac;
        var y = padT + plotH - frac * plotH;
        svg.appendChild(svgEl('line', {
          x1: padL, x2: W - padR, y1: y, y2: y,
          stroke: '#CBD5E1', 'stroke-width': frac === 0 ? '1.2' : '0.6',
          'stroke-dasharray': frac === 0 ? '' : '3,3',
        }));
        svg.appendChild(svgEl('text', {
          x: padL - 6, y: y + 4, 'text-anchor': 'end',
          'font-size': '10', fill: '#64748B',
        }, Math.round(v)));
      });

      // Barras
      var n = serie.length || 1;
      var slotW = plotW / n;
      var barW = Math.min(38, Math.max(12, slotW * 0.62));
      serie.forEach(function (pt, i) {
        var cx = padL + i * slotW + slotW / 2;
        if (pt.valor !== null && pt.valor !== undefined && !isNaN(pt.valor)) {
          var y = yPos(pt.valor);
          var bh = Math.max(2, padT + plotH - y);
          svg.appendChild(svgEl('rect', {
            x: cx - barW / 2, y: y, width: barW, height: bh, rx: 4,
            fill: colorForSemaforo(pt.semaforo),
          }));
          svg.appendChild(svgEl('text', {
            x: cx, y: Math.max(12, y - 4), 'text-anchor': 'middle',
            'font-size': '10', 'font-weight': '700', fill: '#334155',
          }, Number(pt.valor.toFixed(1))));
        }
        svg.appendChild(svgEl('text', {
          x: cx, y: H - 12, 'text-anchor': 'middle',
          'font-size': '10', fill: '#475569',
        }, pt.etiqueta));
      });

      // Líneas de Meta y Umbral amarillo
      if (!isNaN(metaRaw) && metaRaw > 0) {
        var yMeta = yPos(metaRaw);
        svg.appendChild(svgEl('line', {
          x1: padL, x2: W - padR, y1: yMeta, y2: yMeta,
          stroke: '#16A34A', 'stroke-width': '1.6', 'stroke-dasharray': '6,4',
        }));
        svg.appendChild(svgEl('text', {
          x: W - padR, y: Math.max(11, yMeta - 4), 'text-anchor': 'end',
          'font-size': '10', 'font-weight': '700', fill: '#15803D',
        }, 'Meta: ' + metaRaw));
      }
      if (!isNaN(amarRaw) && amarRaw > 0) {
        var yAm = yPos(amarRaw);
        svg.appendChild(svgEl('line', {
          x1: padL, x2: W - padR, y1: yAm, y2: yAm,
          stroke: '#D97706', 'stroke-width': '1.3', 'stroke-dasharray': '4,4',
        }));
      }
    }

    function updateRachaUI(racha) {
      if (!racha) return;
      var kpiRacha = document.getElementById('ind-kpi-racha');
      if (kpiRacha) kpiRacha.textContent = String(racha.racha_rojos) + ' / 3';
      var banner = document.getElementById('ind-alert-3-rojos');
      var cnt = document.getElementById('ind-racha-count');
      if (cnt) cnt.textContent = String(racha.racha_rojos);
      if (banner) banner.hidden = !racha.en_alerta;
    }

    function formatValor(v) {
      if (v === null || v === undefined || isNaN(Number(v))) return '—';
      var n = Number(v);
      return (n % 1 === 0 ? String(n) : String(Number(n.toFixed(2)))) + (unidad ? (' ' + unidad) : '');
    }

    function refreshUltimoFromSerie() {
      var kpiU = document.getElementById('ind-kpi-ultimo');
      var kpiS = document.getElementById('ind-kpi-semaforo');
      var ultimo = null;
      for (var i = serie.length - 1; i >= 0; i--) {
        if (serie[i].valor !== null && serie[i].valor !== undefined && !isNaN(Number(serie[i].valor))) {
          ultimo = serie[i];
          break;
        }
      }
      if (kpiU) kpiU.textContent = ultimo ? formatValor(ultimo.valor) : '—';
      if (kpiS) kpiS.innerHTML = badgeHtmlFor(ultimo ? ultimo.semaforo : '', true);
    }

    // Guardar / Eliminar mediciones por período
    var rows = root.querySelectorAll('tr[data-periodo]');
    rows.forEach(function (tr) {
      var numPer = Number(tr.dataset.periodo);
      var btnSave = tr.querySelector('.js-btn-save-med');
      var btnDel = tr.querySelector('.js-btn-del-med');

      if (btnSave && apiGuardar) {
        btnSave.addEventListener('click', function () {
          var numInp = tr.querySelector('.js-num');
          var denInp = tr.querySelector('.js-den');
          var obsInp = tr.querySelector('.js-obs');
          var payload = {
            anio: anio,
            numero_periodo: numPer,
            empresa: empresa,
            observaciones: obsInp ? obsInp.value : '',
          };
          if (esCompuesta) {
            var varsPayload = {};
            tr.querySelectorAll('.js-var-input').forEach(function (inp) {
              var k = inp.dataset.varClave || '';
              if (k) varsPayload[k] = inp.value;
            });
            payload.valores_variables = varsPayload;
          } else {
            payload.valor_numerador = numInp ? numInp.value : '';
            payload.valor_denominador = (reqDen && denInp) ? denInp.value : '';
          }
          btnSave.disabled = true;
          fetch(apiGuardar, {
            method: 'POST',
            headers: {
              'Content-Type': 'application/json',
              'X-CSRFToken': csrf,
              'X-Requested-With': 'XMLHttpRequest',
            },
            body: JSON.stringify(payload),
          })
            .then(parseJsonSafe)
            .then(function (res) {
              btnSave.disabled = false;
              if (!res.ok || !res.data || !res.data.ok) {
                setFeedback((res.data && res.data.error) || ('Error al guardar (HTTP ' + res.status + ').'), true);
                return;
              }
              var med = res.data.medicion;
              tr.dataset.medId = String(med.id);
              if (btnDel) btnDel.hidden = false;
              var resCell = tr.querySelector('.js-res-cell');
              if (resCell) {
                resCell.textContent = '';
                var st = document.createElement('strong');
                st.textContent = med.valor_fmt + (unidad ? (' ' + unidad) : '');
                resCell.appendChild(st);
              }
              var semCell = tr.querySelector('.js-sem-cell');
              if (semCell) semCell.innerHTML = badgeHtmlFor(med.semaforo, false);

              serie.forEach(function (pt) {
                if (Number(pt.numero) === numPer) {
                  pt.valor = med.valor_calculado;
                  pt.semaforo = med.semaforo;
                }
              });
              drawChart();
              refreshUltimoFromSerie();
              updateRachaUI(res.data.racha);
              setFeedback('Medición guardada correctamente.', false);
            })
            .catch(function () {
              btnSave.disabled = false;
              setFeedback('Error de conexión al guardar la medición.', true);
            });
        });
      }

      if (btnDel && apiEliminarTpl) {
        btnDel.addEventListener('click', function () {
          var medId = tr.dataset.medId;
          if (!medId) return;
          if (!confirm('¿Eliminar la medición de este período?')) return;
          var url = apiEliminarTpl.replace('/0/', '/' + encodeURIComponent(medId) + '/');
          btnDel.disabled = true;
          fetch(url, {
            method: 'POST',
            headers: { 'X-CSRFToken': csrf, 'X-Requested-With': 'XMLHttpRequest' },
          })
            .then(parseJsonSafe)
            .then(function (res) {
              btnDel.disabled = false;
              if (!res.ok || !res.data || !res.data.ok) {
                setFeedback((res.data && res.data.error) || 'No se pudo eliminar.', true);
                return;
              }
              tr.dataset.medId = '';
              btnDel.hidden = true;
              var numInp = tr.querySelector('.js-num');
              var denInp = tr.querySelector('.js-den');
              var obsInp = tr.querySelector('.js-obs');
              if (numInp) numInp.value = '';
              if (denInp) denInp.value = '';
              if (obsInp) obsInp.value = '';
              tr.querySelectorAll('.js-var-input').forEach(function (inp) {
                inp.value = '';
              });
              var resCell = tr.querySelector('.js-res-cell');
              if (resCell) resCell.innerHTML = '<strong>—</strong>';
              var semCell = tr.querySelector('.js-sem-cell');
              if (semCell) semCell.innerHTML = badgeHtmlFor('', false);
              serie.forEach(function (pt) {
                if (Number(pt.numero) === numPer) {
                  pt.valor = null;
                  pt.semaforo = '';
                }
              });
              drawChart();
              refreshUltimoFromSerie();
              updateRachaUI(res.data.racha);
              setFeedback('Medición eliminada.', false);
            })
            .catch(function () {
              btnDel.disabled = false;
              setFeedback('Error de conexión al eliminar.', true);
            });
        });
      }
    });

    // Guardar ficha técnica SGC-FOR-018 + botón flotante ancla
    var btnSaveFicha = document.getElementById('ind-btn-save-ficha');
    var fichaMsg = document.getElementById('ind-ficha-msg');
    var secFicha = document.getElementById('sec-ficha-018');
    var fabWrap = document.getElementById('ind-fab-ficha-wrap');
    var fabLink = document.getElementById('ind-fab-ficha-018');
    var fabDismiss = document.getElementById('ind-fab-ficha-dismiss');
    var fabCount = document.getElementById('ind-fab-ficha-count');
    var statusBadge = document.getElementById('ind-ficha-status-badge');
    var fabDescartado = false;
    var highlightTimer = null;

    function primerCampoVacioFicha() {
      var pref = fabWrap ? (fabWrap.dataset.primerInput || '') : '';
      if (pref) {
        var elPref = document.getElementById(pref);
        if (elPref) return elPref;
      }
      var ids = ['f018_umbral', 'f018_tendencia', 'f018_que', 'f018_como', 'f018_para_que', 'f018_glosario', 'f018_fuente', 'f018_resp_pa', 'f018_impacto'];
      for (var i = 0; i < ids.length; i++) {
        var el = document.getElementById(ids[i]);
        if (el && !(el.value || '').trim()) return el;
      }
      return null;
    }

    function abrirYEnfocarFicha018(conScroll) {
      if (!secFicha) return;
      secFicha.open = true;
      if (conScroll) {
        secFicha.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }
      secFicha.classList.remove('is-highlight-pulse');
      void secFicha.offsetWidth;
      secFicha.classList.add('is-highlight-pulse');
      if (highlightTimer) clearTimeout(highlightTimer);
      highlightTimer = setTimeout(function () {
        secFicha.classList.remove('is-highlight-pulse');
      }, 1600);
      var targetInput = primerCampoVacioFicha();
      if (targetInput) {
        setTimeout(function () {
          try { targetInput.focus({ preventScroll: true }); } catch (e) { targetInput.focus(); }
        }, 350);
      }
    }

    function syncEstadoFicha018(info) {
      if (!info) return;
      var completa = Boolean(info.completa);
      var faltantes = Number(info.total_faltantes || 0);
      if (statusBadge) {
        statusBadge.className = 'badge ' + (completa ? 'badge--success' : 'badge--warning');
        statusBadge.textContent = completa ? 'Completa ✓' : ('Incompleta · faltan ' + String(faltantes));
      }
      if (fabWrap) {
        fabWrap.dataset.completa = completa ? 'true' : 'false';
        fabWrap.dataset.primerInput = info.primer_input_id || '';
        if (fabCount) fabCount.textContent = String(faltantes);
        if (completa) {
          fabWrap.hidden = true;
        } else if (!fabDescartado) {
          fabWrap.hidden = false;
        }
      }
    }

    if (fabLink) {
      fabLink.addEventListener('click', function (e) {
        e.preventDefault();
        abrirYEnfocarFicha018(true);
      });
    }

    if (fabDismiss && fabWrap) {
      fabDismiss.addEventListener('click', function () {
        fabDescartado = true;
        fabWrap.hidden = true;
      });
    }

    if (fabWrap && secFicha && 'IntersectionObserver' in window) {
      var obsFicha = new IntersectionObserver(function (entries) {
        entries.forEach(function (entry) {
          fabWrap.classList.toggle('is-hidden-scroll', entry.isIntersecting);
        });
      }, { threshold: 0.15 });
      obsFicha.observe(secFicha);
    }

    if (window.location.hash === '#sec-ficha-018' && secFicha) {
      abrirYEnfocarFicha018(true);
    }
    if (btnSaveFicha && apiFicha) {
      btnSaveFicha.addEventListener('click', function () {
        var val = function (id) {
          var el = document.getElementById(id);
          return el ? el.value : '';
        };
        var payload = {
          anio: anio,
          empresa: empresa,
          umbral_amarillo: val('f018_umbral'),
          tendencia_esperada: val('f018_tendencia'),
          objetivo_que: val('f018_que'),
          objetivo_como: val('f018_como'),
          objetivo_para_que: val('f018_para_que'),
          glosario: val('f018_glosario'),
          fuente_datos: val('f018_fuente'),
          responsable_planes_accion: val('f018_resp_pa'),
          impacto_resultado: val('f018_impacto'),
        };
        btnSaveFicha.disabled = true;
        fetch(apiFicha, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': csrf,
            'X-Requested-With': 'XMLHttpRequest',
          },
          body: JSON.stringify(payload),
        })
          .then(parseJsonSafe)
          .then(function (res) {
            btnSaveFicha.disabled = false;
            if (!res.ok || !res.data || !res.data.ok) {
              if (fichaMsg) {
                fichaMsg.className = 'alert alert--danger';
                fichaMsg.textContent = (res.data && res.data.error) || 'No se pudo guardar la ficha.';
                fichaMsg.hidden = false;
              }
              return;
            }
            root.dataset.umbralAmarillo = payload.umbral_amarillo || '';
            var rEl = document.getElementById('ind-kpi-rango');
            if (rEl) rEl.textContent = res.data.rango_display ? ('Rango: ' + res.data.rango_display) : '';
            if (res.data.alertas) {
              var vEl = document.getElementById('ind-leg-verde');
              var aEl = document.getElementById('ind-leg-amarillo');
              var rjEl = document.getElementById('ind-leg-rojo');
              if (vEl) vEl.textContent = res.data.alertas.verde;
              if (aEl) aEl.textContent = res.data.alertas.amarillo;
              if (rjEl) rjEl.textContent = res.data.alertas.rojo;
            }
            if (res.data.mediciones_semaforo) {
              var mapaSem = res.data.mediciones_semaforo;
              rows.forEach(function (tr) {
                var pKey = String(tr.dataset.periodo);
                if (Object.prototype.hasOwnProperty.call(mapaSem, pKey)) {
                  var semCell = tr.querySelector('.js-sem-cell');
                  if (semCell) semCell.innerHTML = badgeHtmlFor(mapaSem[pKey], false);
                }
              });
              serie.forEach(function (pt) {
                var pKey = String(pt.numero);
                if (Object.prototype.hasOwnProperty.call(mapaSem, pKey)) {
                  pt.semaforo = mapaSem[pKey];
                }
              });
            }
            drawChart();
            refreshUltimoFromSerie();
            updateRachaUI(res.data.racha);
            syncEstadoFicha018(res.data.ficha_018);
            if (fichaMsg) {
              fichaMsg.className = 'alert alert--success';
              fichaMsg.textContent = 'Ficha técnica SGC-FOR-018 guardada y semáforo recalculado.';
              fichaMsg.hidden = false;
            }
          })
          .catch(function () {
            btnSaveFicha.disabled = false;
            if (fichaMsg) {
              fichaMsg.className = 'alert alert--danger';
              fichaMsg.textContent = 'Error de conexión al guardar la ficha.';
              fichaMsg.hidden = false;
            }
          });
      });
    }

    drawChart();
  }

  document.addEventListener('DOMContentLoaded', init);
})();
