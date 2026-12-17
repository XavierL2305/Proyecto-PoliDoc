(function () {
  'use strict';

  function getCsrfToken() {
    const input = document.querySelector('#form-ia-config input[name="csrfmiddlewaretoken"]');
    if (input && input.value) return input.value;
    const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return match ? decodeURIComponent(match[1]) : '';
  }

  function showFeedback(message, isOk) {
    const box = document.getElementById('ia-conexion-feedback');
    if (!box) return;
    box.hidden = false;
    box.className = 'ia-feedback ' + (isOk ? 'ia-feedback--ok' : 'ia-feedback--error');
    box.textContent = message;
  }

  function toggleCustomInput(selectEl) {
    const targetId = selectEl.getAttribute('data-custom-target');
    if (!targetId) return;
    const wrap = document.getElementById(targetId);
    if (!wrap) return;
    wrap.hidden = selectEl.value !== '__custom__';
  }

  function resolveSelectedModel(selectEl, customEl) {
    if (!selectEl) return '';
    if (selectEl.value === '__custom__') {
      return (customEl && customEl.value ? customEl.value.trim() : '');
    }
    return selectEl.value.trim();
  }

  async function runConnectionTest(url, modelId, btn) {
    if (!url) return;
    const originalHtml = btn ? btn.innerHTML : '';
    if (btn) {
      btn.disabled = true;
      btn.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i>';
    }
    try {
      const formData = new FormData();
      if (modelId) formData.append('modelo', modelId);
      const resp = await fetch(url, {
        method: 'POST',
        headers: { 'X-CSRFToken': getCsrfToken() },
        body: formData,
        credentials: 'same-origin',
      });
      const data = await resp.json();
      if (resp.ok && data.ok) {
        showFeedback(
          'Conexión OK con "' + data.modelo + '" (' + data.ms + ' ms): ' + (data.texto || 'OK'),
          true
        );
      } else {
        showFeedback(
          'Error al probar "' + (data.modelo || modelId || 'modelo') + '": ' + (data.error || 'Error desconocido'),
          false
        );
      }
    } catch (err) {
      showFeedback('No se pudo contactar al servidor para probar la conexión IA.', false);
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.innerHTML = originalHtml;
      }
    }
  }

  function appendApiModelsToSelects(modelos) {
    if (!Array.isArray(modelos)) return;
    document.querySelectorAll('.js-model-select').forEach(function (selectEl) {
      const currentVal = selectEl.value;
      const existing = new Set(Array.from(selectEl.options).map(function (opt) { return opt.value; }));
      const customOpt = Array.from(selectEl.options).find(function (opt) { return opt.value === '__custom__'; });

      modelos.forEach(function (modelId) {
        if (existing.has(modelId)) return;
        const opt = document.createElement('option');
        opt.value = modelId;
        opt.textContent = modelId + ' (Gemini API)';
        if (customOpt) {
          selectEl.insertBefore(opt, customOpt);
        } else {
          selectEl.appendChild(opt);
        }
        existing.add(modelId);
      });
      selectEl.value = currentVal;
    });
  }

  async function refreshModelsCatalog(btn) {
    const url = btn.getAttribute('data-url');
    if (!url) return;
    const originalHtml = btn.innerHTML;
    btn.disabled = true;
    btn.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i> Consultando Gemini...';
    try {
      const resp = await fetch(url, {
        method: 'POST',
        headers: { 'X-CSRFToken': getCsrfToken() },
        credentials: 'same-origin',
      });
      const data = await resp.json();
      if (resp.ok && data.ok) {
        appendApiModelsToSelects(data.modelos || []);
        const tsEl = document.getElementById('ia-catalogo-timestamp');
        if (tsEl && data.actualizado_en) {
          tsEl.textContent =
            'Última sincronización: ' + data.actualizado_en +
            ' (' + (data.modelos ? data.modelos.length : 0) + ' modelos compatibles en caché).';
        }
        showFeedback(
          'Catálogo actualizado: ' + (data.modelos ? data.modelos.length : 0) +
          ' modelos compatibles (' + (data.total_descartados || 0) + ' especializados/obsoletos omitidos).',
          true
        );
      } else {
        showFeedback('No se pudo actualizar el catálogo: ' + (data.error || 'Error desconocido'), false);
      }
    } catch (err) {
      showFeedback('Error de red al consultar los modelos disponibles en Gemini.', false);
    } finally {
      btn.disabled = false;
      btn.innerHTML = originalHtml;
    }
  }

  document.addEventListener('DOMContentLoaded', function () {
    document.querySelectorAll('.js-model-select').forEach(function (selectEl) {
      toggleCustomInput(selectEl);
      selectEl.addEventListener('change', function () {
        toggleCustomInput(selectEl);
      });
    });

    const btnPrincipal = document.getElementById('btn-probar-ia-principal');
    if (btnPrincipal) {
      btnPrincipal.addEventListener('click', function () {
        const selectEl = document.getElementById('id_modelo_principal');
        const customEl = document.getElementById('id_modelo_principal_custom');
        const modelId = resolveSelectedModel(selectEl, customEl);
        runConnectionTest(btnPrincipal.getAttribute('data-url'), modelId, btnPrincipal);
      });
    }

    document.querySelectorAll('.js-test-model').forEach(function (btn) {
      btn.addEventListener('click', function () {
        const selectEl = document.getElementById(btn.getAttribute('data-select-id'));
        const customEl = document.getElementById(btn.getAttribute('data-custom-id'));
        const modelId = resolveSelectedModel(selectEl, customEl);
        if (!modelId) {
          showFeedback('Selecciona o escribe un modelo antes de probarlo.', false);
          return;
        }
        runConnectionTest(btn.getAttribute('data-url'), modelId, btn);
      });
    });

    const btnRefresh = document.getElementById('btn-actualizar-modelos');
    if (btnRefresh) {
      btnRefresh.addEventListener('click', function () {
        refreshModelsCatalog(btnRefresh);
      });
    }

    const ctxArea = document.getElementById('id_contexto_institucional');
    const ctxCounter = document.getElementById('ia-ctx-counter');
    if (ctxArea && ctxCounter) {
      const updateCounter = function () {
        ctxCounter.textContent = (ctxArea.value ? ctxArea.value.length : 0) + ' / 1500';
      };
      updateCounter();
      ctxArea.addEventListener('input', updateCounter);
    }
  });
})();
