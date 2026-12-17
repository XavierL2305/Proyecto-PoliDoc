(function () {
  'use strict';

  var state = {
    open: false,
    busy: false,
    loadedHistory: false,
    conversacionUuid: '',
    navConfig: null,
    apiUrls: null,
    pageContext: null,
    closeTimer: null,
  };

  function prefersReducedMotion() {
    return !!(
      window.matchMedia &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches
    );
  }

  function parseJsonNode(id) {
    var node = document.getElementById(id);
    if (!node || !node.textContent) return null;
    try {
      return JSON.parse(node.textContent);
    } catch (e) {
      return null;
    }
  }

  function getCsrfToken() {
    var input = document.getElementById('asesor-iso-csrf');
    if (input && input.value) return input.value;
    var match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return match ? decodeURIComponent(match[1]) : '';
  }

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function clearNode(node) {
    while (node && node.firstChild) {
      node.removeChild(node.firstChild);
    }
  }

  function copyText(text, btn) {
    if (!text) return;
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () {
        if (!btn) return;
        var prev = btn.textContent;
        btn.textContent = 'Copiado';
        setTimeout(function () { btn.textContent = prev; }, 1500);
      });
    }
  }

  function scrollChatToBottom() {
    var scroller = document.getElementById('asesor-chat-scroll');
    if (scroller) {
      scroller.scrollTop = scroller.scrollHeight;
    }
  }

  function setBusy(busy) {
    state.busy = !!busy;
    var drawer = document.getElementById('asesor-iso-drawer');
    var sendBtn = document.getElementById('asesor-chat-send');
    if (drawer) drawer.classList.toggle('is-thinking', state.busy);
    if (sendBtn) sendBtn.disabled = state.busy;
    document.querySelectorAll('.asesor-prompt-chip').forEach(function (chip) {
      chip.disabled = state.busy;
    });
  }

  function updateQuotaLabel(cuota) {
    var lbl = document.getElementById('asesor-quota-label');
    if (!lbl || !cuota) return;
    if (cuota.limite && cuota.limite > 0) {
      lbl.textContent = 'Hoy: ' + cuota.usados_hoy + ' / ' + cuota.limite;
    } else {
      lbl.textContent = 'Hoy: ' + cuota.usados_hoy;
    }
  }

  function badgeClassPrioridad(prioridad) {
    if (prioridad === 'alta') return 'badge badge--danger';
    if (prioridad === 'media') return 'badge badge--warning';
    return 'badge badge--success';
  }

  function badgeClassEstado(valor) {
    if (valor === 'critico' || valor === 'bajo') return 'badge badge--danger';
    if (valor === 'atencion' || valor === 'medio') return 'badge badge--warning';
    return 'badge badge--success';
  }

  function appendBullets(container, titulo, items, plainLines) {
    if (!Array.isArray(items) || !items.length) return;
    container.appendChild(el('div', 'asesor-sec-label', titulo));
    var ul = el('ul', 'asesor-bullets');
    plainLines.push('\n' + titulo + ':');
    items.forEach(function (item) {
      if (!item) return;
      ul.appendChild(el('li', null, item));
      plainLines.push('  - ' + item);
    });
    container.appendChild(ul);
  }

  function appendFindings(container, hallazgos, plainLines) {
    if (!Array.isArray(hallazgos) || !hallazgos.length) return;
    container.appendChild(el('div', 'asesor-sec-label', 'Hallazgos ISO'));
    hallazgos.forEach(function (item) {
      if (!item || typeof item !== 'object') return;
      var prio = ['alta', 'media', 'baja'].indexOf(item.prioridad) !== -1 ? item.prioridad : 'media';
      var card = el('div', 'asesor-finding asesor-finding--' + prio);

      var hd = el('div', 'asesor-finding-hd');
      hd.appendChild(el('strong', null, item.titulo || 'Hallazgo'));
      var chips = el('div', 'asesor-chips');
      chips.appendChild(el('span', badgeClassPrioridad(prio), prio));
      if (item.clausula_iso) {
        chips.appendChild(el('span', 'asesor-chip', 'ISO ' + item.clausula_iso));
      }
      hd.appendChild(chips);
      card.appendChild(hd);

      if (item.detalle) card.appendChild(el('p', null, item.detalle));
      if (item.accion_sugerida) {
        card.appendChild(el('div', 'asesor-action-note', 'Sugerencia: ' + item.accion_sugerida));
      }
      container.appendChild(card);

      plainLines.push(
        '- [' + prio.toUpperCase() + ' | ISO ' + (item.clausula_iso || 'N/A') + '] ' +
        (item.titulo || '') + ': ' + (item.detalle || '')
      );
    });
  }

  function appendStructuredContent(bubble, tipo, msg, plainLines) {
    var datos = (msg && typeof msg.datos === 'object' && msg.datos) ? msg.datos : {};
    var textoPrincipal = datos.respuesta || datos.resumen_ejecutivo || msg.texto || '';

    var topBadges = el('div', 'asesor-chips');
    if (tipo === 'dpr' && datos.nivel_madurez) {
      topBadges.appendChild(el('span', badgeClassEstado(datos.nivel_madurez), 'Madurez: ' + datos.nivel_madurez));
    }
    if (tipo === 'briefing_9_3' && datos.estado_general) {
      topBadges.appendChild(el('span', badgeClassEstado(datos.estado_general), 'Estado SGC: ' + datos.estado_general));
    }
    if (Array.isArray(datos.clausulas_iso)) {
      datos.clausulas_iso.forEach(function (cl) {
        topBadges.appendChild(el('span', 'asesor-chip', 'ISO ' + cl));
      });
    }
    if (topBadges.childNodes.length) {
      bubble.appendChild(topBadges);
    }

    if (textoPrincipal) {
      bubble.appendChild(el('p', 'asesor-text-main', textoPrincipal));
      plainLines.push(textoPrincipal);
    }

    if (tipo === 'briefing_9_3') {
      appendBullets(bubble, 'Prioridades Dirección', datos.prioridades_direccion, plainLines);
    }
    if (tipo === 'chat_iso') {
      appendBullets(bubble, 'Acciones sugeridas', datos.acciones_sugeridas, plainLines);
    }

    appendFindings(bubble, datos.hallazgos, plainLines);

    if (Array.isArray(datos.cruces_foda_sugeridos) && datos.cruces_foda_sugeridos.length) {
      bubble.appendChild(el('div', 'asesor-sec-label', 'Cruces FODA sugeridos'));
      datos.cruces_foda_sugeridos.forEach(function (c) {
        if (!c || typeof c !== 'object') return;
        var card = el('div', 'asesor-draft-card');
        var hd = el('div', 'asesor-draft-hd');
        hd.appendChild(el('span', 'badge badge--info', c.tipo_cruce || 'FODA'));
        if (c.factores) hd.appendChild(el('span', 'asesor-chip', c.factores));
        card.appendChild(hd);
        card.appendChild(el('p', 'asesor-text-main', c.estrategia || ''));
        bubble.appendChild(card);
        plainLines.push('[' + (c.tipo_cruce || '') + ' ' + (c.factores || '') + '] ' + (c.estrategia || ''));
      });
    }

    if (Array.isArray(datos.borradores_ptr_pao) && datos.borradores_ptr_pao.length) {
      bubble.appendChild(el('div', 'asesor-sec-label', 'Borradores PTR / PAO'));
      datos.borradores_ptr_pao.forEach(function (b) {
        if (!b || typeof b !== 'object') return;
        var card = el('div', 'asesor-draft-card');
        var hd = el('div', 'asesor-draft-hd');
        var left = el('div', 'asesor-chips');
        left.appendChild(el('span', b.tipo === 'PTR' ? 'badge badge--warning' : 'badge badge--primary', b.tipo || 'PLAN'));
        if (b.factor_codigo) left.appendChild(el('span', 'asesor-chip', b.factor_codigo));
        hd.appendChild(left);

        var textoBorrador =
          (b.tipo || 'PLAN') + ' (' + (b.factor_codigo || '') + '): ' + (b.estrategia || '') +
          (Array.isArray(b.acciones_sugeridas) && b.acciones_sugeridas.length
            ? '\nAcciones:\n- ' + b.acciones_sugeridas.join('\n- ')
            : '');
        var copyB = el('button', 'asesor-mini-copy', 'Copiar');
        copyB.type = 'button';
        copyB.addEventListener('click', function () { copyText(textoBorrador, copyB); });
        hd.appendChild(copyB);
        card.appendChild(hd);

        if (b.estrategia) card.appendChild(el('p', 'asesor-text-main', b.estrategia));
        if (Array.isArray(b.acciones_sugeridas) && b.acciones_sugeridas.length) {
          var ul = el('ul', 'asesor-bullets');
          b.acciones_sugeridas.forEach(function (acc) { ul.appendChild(el('li', null, acc)); });
          card.appendChild(ul);
        }
        bubble.appendChild(card);
        plainLines.push(textoBorrador);
      });
    }

    if (tipo === 'briefing_9_3') {
      appendBullets(bubble, 'Agenda Revisión 9.3', datos.agenda_revision_9_3, plainLines);
    }

    appendBullets(bubble, 'Brechas de evidencia', datos.brechas_evidencia, plainLines);

    // Enlaces clicables a documentos citados dentro del alcance real del usuario
    var refs = Array.isArray(msg.referencias_disponibles) ? msg.referencias_disponibles : [];
    var citados = Array.isArray(datos.codigos_citados) ? datos.codigos_citados : [];
    var refsMostrar = refs;
    if (citados.length && refs.length) {
      var upperSet = new Set(citados.map(function (c) { return String(c).toUpperCase(); }));
      var filtrados = refs.filter(function (r) { return upperSet.has(String(r.codigo || '').toUpperCase()); });
      if (filtrados.length) refsMostrar = filtrados;
    }
    if (refsMostrar.length) {
      bubble.appendChild(el('div', 'asesor-sec-label', 'Documentos relacionados'));
      var refWrap = el('div', 'asesor-chips');
      refsMostrar.slice(0, 6).forEach(function (r) {
        if (!r || !r.url || !r.codigo) return;
        var a = el('a', 'asesor-ref-link');
        a.href = r.url;
        a.title = r.nombre || r.codigo;
        a.appendChild(el('i', 'fa-solid fa-file-lines'));
        a.appendChild(document.createTextNode(r.codigo));
        refWrap.appendChild(a);
      });
      bubble.appendChild(refWrap);
    }
  }

  function appendUserBubble(texto) {
    var list = document.getElementById('asesor-messages');
    var welcome = document.getElementById('asesor-welcome');
    if (welcome) welcome.hidden = true;
    if (!list) return;

    var wrap = el('div', 'asesor-msg asesor-msg--usuario');
    wrap.appendChild(el('div', 'asesor-bubble', texto));
    list.appendChild(wrap);
    scrollChatToBottom();
  }

  function appendThinkingBubble() {
    var list = document.getElementById('asesor-messages');
    var welcome = document.getElementById('asesor-welcome');
    if (welcome) welcome.hidden = true;
    if (!list) return null;

    var wrap = el('div', 'asesor-msg asesor-msg--asesor');
    var bubble = el('div', 'asesor-bubble');
    var dots = el('div', 'asesor-typing');
    dots.appendChild(el('span', 'asesor-typing-dot'));
    dots.appendChild(el('span', 'asesor-typing-dot'));
    dots.appendChild(el('span', 'asesor-typing-dot'));
    dots.appendChild(el('span', 'asesor-action-note', 'Analizando PoliDoc con ISO 9001…'));
    bubble.appendChild(dots);
    wrap.appendChild(bubble);
    list.appendChild(wrap);
    scrollChatToBottom();
    return wrap;
  }

  function appendAssistantBubble(tipo, payload) {
    var list = document.getElementById('asesor-messages');
    var welcome = document.getElementById('asesor-welcome');
    if (welcome) welcome.hidden = true;
    if (!list) return;

    var wrap = el('div', 'asesor-msg asesor-msg--asesor');
    var bubble = el('div', 'asesor-bubble');
    var plainLines = [];
    appendStructuredContent(bubble, tipo, payload, plainLines);
    wrap.appendChild(bubble);

    var meta = el('div', 'asesor-msg-meta');
    var info = [];
    if (payload.modelo) info.push(payload.modelo);
    if (payload.latencia_ms) info.push(payload.latencia_ms + ' ms');
    meta.appendChild(el('span', null, info.join(' · ') || 'Asesor ISO'));

    if (plainLines.length) {
      var copyBtn = el('button', 'asesor-mini-copy', 'Copiar');
      copyBtn.type = 'button';
      copyBtn.addEventListener('click', function () {
        copyText(plainLines.join('\n'), copyBtn);
      });
      meta.appendChild(copyBtn);
    }
    wrap.appendChild(meta);
    list.appendChild(wrap);
    scrollChatToBottom();
  }

  function appendErrorBubble(errorText) {
    var list = document.getElementById('asesor-messages');
    if (!list) return;
    var wrap = el('div', 'asesor-msg asesor-msg--asesor');
    wrap.appendChild(el('div', 'asesor-bubble asesor-msg-error', errorText || 'No se pudo completar la consulta.'));
    list.appendChild(wrap);
    scrollChatToBottom();
  }

  function renderPrompts() {
    var container = document.getElementById('asesor-quick-prompts');
    var ctxChip = document.getElementById('asesor-context-chip');
    if (!container) return;
    clearNode(container);

    if (state.pageContext && state.pageContext.url) {
      if (ctxChip) {
        ctxChip.textContent = state.pageContext.codigo || state.pageContext.tipo;
        ctxChip.hidden = false;
      }
      var ctxBtn = el('button', 'asesor-prompt-chip asesor-prompt-chip--context');
      ctxBtn.type = 'button';
      ctxBtn.appendChild(el('i', 'fa-solid fa-stethoscope'));
      ctxBtn.appendChild(document.createTextNode(state.pageContext.etiqueta_accion || 'Analizar vista actual'));
      ctxBtn.addEventListener('click', function () {
        triggerEndpointAction(
          state.pageContext.tipo,
          state.pageContext.url,
          state.pageContext.etiqueta_accion || 'Analizar vista actual',
          state.pageContext.anio ? { anio: state.pageContext.anio } : {}
        );
      });
      container.appendChild(ctxBtn);
    } else if (ctxChip) {
      ctxChip.hidden = true;
    }

    var prompts = (state.navConfig && Array.isArray(state.navConfig.prompts_predefinidos))
      ? state.navConfig.prompts_predefinidos
      : [];
    prompts.forEach(function (p) {
      if (!p || !p.etiqueta) return;
      if (p.tipo === 'briefing_9_3' && state.pageContext && state.pageContext.tipo === 'briefing_9_3') {
        return; // Ya aparece como botón contextual arriba
      }
      var chip = el('button', 'asesor-prompt-chip');
      chip.type = 'button';
      if (p.icono) chip.appendChild(el('i', 'fa-solid ' + p.icono));
      chip.appendChild(document.createTextNode(p.etiqueta));
      chip.addEventListener('click', function () {
        if (p.tipo === 'briefing_9_3' && state.apiUrls && state.apiUrls.briefing_9_3) {
          triggerEndpointAction(
            'briefing_9_3',
            state.apiUrls.briefing_9_3,
            p.etiqueta,
            { anio: state.navConfig.anio_actual }
          );
        } else if (p.texto) {
          sendChatMessage(p.texto);
        }
      });
      container.appendChild(chip);
    });
  }

  async function triggerEndpointAction(tipo, url, userLabel, extraPayload) {
    if (state.busy || !url) return;
    appendUserBubble(userLabel);
    var thinking = appendThinkingBubble();
    setBusy(true);

    try {
      var payload = Object.assign({}, extraPayload || {});
      if (state.conversacionUuid) payload.conversacion_uuid = state.conversacionUuid;

      var resp = await fetch(url, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': getCsrfToken(),
          'X-Requested-With': 'XMLHttpRequest',
        },
        body: JSON.stringify(payload),
        credentials: 'same-origin',
      });
      var data = await resp.json();
      if (thinking && thinking.parentNode) thinking.parentNode.removeChild(thinking);

      if (resp.ok && data.ok) {
        if (data.conversacion_uuid) state.conversacionUuid = data.conversacion_uuid;
        if (data.cuota) updateQuotaLabel(data.cuota);
        appendAssistantBubble(tipo, data);
      } else {
        appendErrorBubble(data.error || 'No se pudo completar el análisis ISO.');
      }
    } catch (e) {
      if (thinking && thinking.parentNode) thinking.parentNode.removeChild(thinking);
      appendErrorBubble('Error de conexión con el servidor.');
    } finally {
      setBusy(false);
    }
  }

  async function sendChatMessage(texto) {
    var limpio = String(texto || '').trim();
    if (state.busy || !limpio || !state.apiUrls || !state.apiUrls.chat) return;

    appendUserBubble(limpio);
    var thinking = appendThinkingBubble();
    setBusy(true);

    try {
      var payload = { mensaje: limpio };
      if (state.conversacionUuid) payload.conversacion_uuid = state.conversacionUuid;
      if (state.pageContext) {
        payload.contexto_tipo = state.pageContext.tipo || '';
        payload.contexto_codigo = state.pageContext.codigo || '';
      }

      var resp = await fetch(state.apiUrls.chat, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': getCsrfToken(),
          'X-Requested-With': 'XMLHttpRequest',
        },
        body: JSON.stringify(payload),
        credentials: 'same-origin',
      });
      var data = await resp.json();
      if (thinking && thinking.parentNode) thinking.parentNode.removeChild(thinking);

      if (resp.ok && data.ok) {
        if (data.conversacion_uuid) state.conversacionUuid = data.conversacion_uuid;
        if (data.cuota) updateQuotaLabel(data.cuota);
        appendAssistantBubble('chat_iso', data);
      } else {
        appendErrorBubble(data.error || 'No se pudo responder la consulta.');
      }
    } catch (e) {
      if (thinking && thinking.parentNode) thinking.parentNode.removeChild(thinking);
      appendErrorBubble('Error de conexión con el servidor.');
    } finally {
      setBusy(false);
    }
  }

  function renderConversationMessages(conv) {
    var list = document.getElementById('asesor-messages');
    var welcome = document.getElementById('asesor-welcome');
    if (!list) return;
    clearNode(list);

    if (!conv || !Array.isArray(conv.mensajes) || !conv.mensajes.length) {
      if (welcome) welcome.hidden = false;
      state.conversacionUuid = '';
      return;
    }

    state.conversacionUuid = conv.uuid || '';
    if (welcome) welcome.hidden = true;
    conv.mensajes.forEach(function (m) {
      if (m.rol === 'usuario') {
        appendUserBubble(m.texto || '');
      } else {
        appendAssistantBubble(m.tipo_respuesta || 'chat_iso', m);
      }
    });
  }

  function renderHistoryList(conversaciones) {
    var list = document.getElementById('asesor-history-list');
    if (!list) return;
    clearNode(list);

    if (!Array.isArray(conversaciones) || !conversaciones.length) {
      list.appendChild(el('p', 'asesor-action-note', 'Aún no tienes conversaciones guardadas.'));
      return;
    }

    conversaciones.forEach(function (c) {
      var btn = el('button', 'asesor-history-item' + (c.uuid === state.conversacionUuid ? ' is-current' : ''));
      btn.type = 'button';
      btn.appendChild(el('span', 'asesor-history-title', c.titulo || 'Conversación'));
      btn.appendChild(el('span', 'asesor-history-date', c.actualizada_en || ''));
      btn.addEventListener('click', function () {
        loadHistory(c.uuid);
        var panel = document.getElementById('asesor-history-panel');
        var toggle = document.getElementById('asesor-history-toggle');
        if (panel) panel.hidden = true;
        if (toggle) toggle.setAttribute('aria-expanded', 'false');
      });
      list.appendChild(btn);
    });
  }

  async function loadHistory(convUuid) {
    if (!state.apiUrls || !state.apiUrls.historial) return;
    var url = state.apiUrls.historial + (convUuid ? '?conversacion=' + encodeURIComponent(convUuid) : '');
    try {
      var resp = await fetch(url, { credentials: 'same-origin' });
      var data = await resp.json();
      if (!resp.ok || !data.ok) return;
      state.loadedHistory = true;
      if (data.cuota) updateQuotaLabel(data.cuota);
      renderConversationMessages(data.conversacion_actual);
      renderHistoryList(data.conversaciones);
    } catch (e) {
      // Historial silencioso
    }
  }

  function openDrawer() {
    var drawer = document.getElementById('asesor-iso-drawer');
    var backdrop = document.getElementById('asesor-iso-backdrop');
    var navBtn = document.getElementById('asesor-iso-nav-btn');
    if (!drawer) return;

    if (state.closeTimer) {
      clearTimeout(state.closeTimer);
      state.closeTimer = null;
    }

    drawer.inert = false;
    drawer.setAttribute('aria-hidden', 'false');
    if (backdrop) backdrop.setAttribute('aria-hidden', 'false');

    drawer.classList.remove('is-opening');
    void drawer.offsetWidth;
    drawer.classList.add('is-open', 'is-opening');
    if (backdrop) backdrop.classList.add('is-open');
    state.open = true;

    if (navBtn) {
      navBtn.classList.add('is-active');
      navBtn.setAttribute('aria-expanded', 'true');
    }

    if (!state.loadedHistory) {
      loadHistory('');
    }
    var input = document.getElementById('asesor-chat-input');
    if (input) {
      setTimeout(function () { input.focus(); }, 200);
    }
  }

  function closeDrawer() {
    var drawer = document.getElementById('asesor-iso-drawer');
    var backdrop = document.getElementById('asesor-iso-backdrop');
    var navBtn = document.getElementById('asesor-iso-nav-btn');
    if (!drawer || !state.open) return;

    if (state.closeTimer) {
      clearTimeout(state.closeTimer);
      state.closeTimer = null;
    }

    if (document.activeElement && drawer.contains(document.activeElement)) {
      document.activeElement.blur();
    }

    drawer.classList.remove('is-open');
    if (backdrop) backdrop.classList.remove('is-open');
    drawer.inert = true;
    drawer.setAttribute('aria-hidden', 'true');
    if (backdrop) backdrop.setAttribute('aria-hidden', 'true');
    state.open = false;

    if (navBtn) {
      navBtn.classList.remove('is-active');
      navBtn.setAttribute('aria-expanded', 'false');
    }

    var delay = prefersReducedMotion() ? 0 : 380;
    state.closeTimer = setTimeout(function () {
      state.closeTimer = null;
      if (state.open) return;
      drawer.classList.remove('is-opening');
    }, delay);
  }

  document.addEventListener('DOMContentLoaded', function () {
    state.navConfig = parseJsonNode('asesor-nav-config');
    state.apiUrls = parseJsonNode('asesor-api-urls');
    state.pageContext = parseJsonNode('asesor-page-context');

    var navBtn = document.getElementById('asesor-iso-nav-btn');
    var backdrop = document.getElementById('asesor-iso-backdrop');
    var closeBtn = document.getElementById('asesor-drawer-close');
    var newBtn = document.getElementById('asesor-new-chat-btn');
    var histToggle = document.getElementById('asesor-history-toggle');
    var histPanel = document.getElementById('asesor-history-panel');
    var form = document.getElementById('asesor-chat-form');
    var input = document.getElementById('asesor-chat-input');

    renderPrompts();

    if (navBtn) {
      navBtn.addEventListener('click', function () {
        if (state.open) closeDrawer();
        else openDrawer();
      });
    }
    if (backdrop) backdrop.addEventListener('click', closeDrawer);
    if (closeBtn) closeBtn.addEventListener('click', closeDrawer);

    if (newBtn) {
      newBtn.addEventListener('click', function () {
        var list = document.getElementById('asesor-messages');
        var welcome = document.getElementById('asesor-welcome');
        if (list) clearNode(list);
        if (welcome) welcome.hidden = false;
        state.conversacionUuid = '';
        if (histPanel) histPanel.hidden = true;
        if (histToggle) histToggle.setAttribute('aria-expanded', 'false');
      });
    }

    if (histToggle && histPanel) {
      histToggle.addEventListener('click', function () {
        var nextHidden = !histPanel.hidden;
        histPanel.hidden = nextHidden;
        histToggle.setAttribute('aria-expanded', nextHidden ? 'false' : 'true');
        if (!nextHidden) {
          loadHistory(state.conversacionUuid);
        }
      });
    }

    if (form && input) {
      form.addEventListener('submit', function (ev) {
        ev.preventDefault();
        var txt = input.value;
        if (!txt.trim() || state.busy) return;
        input.value = '';
        input.style.height = 'auto';
        sendChatMessage(txt);
      });

      input.addEventListener('keydown', function (ev) {
        if (ev.key === 'Enter' && !ev.shiftKey) {
          ev.preventDefault();
          form.dispatchEvent(new Event('submit', { cancelable: true }));
        }
      });

      input.addEventListener('input', function () {
        input.style.height = 'auto';
        input.style.height = Math.min(110, input.scrollHeight) + 'px';
      });
    }

    document.addEventListener('keydown', function (ev) {
      if (ev.key === 'Escape' && state.open) {
        closeDrawer();
      }
    });
  });
})();
