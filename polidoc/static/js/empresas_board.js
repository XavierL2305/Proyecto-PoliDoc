(function () {
  'use strict';

  var root = document.getElementById('emp-board-root');
  var catEl = document.getElementById('emp-board-empresas-data');
  if (!root || !catEl) return;

  var moverUrl = root.dataset.moverUrl;
  var empresas = JSON.parse(catEl.textContent || '[]');
  var statusEl = document.getElementById('emp-board-status');
  var searchEl = document.getElementById('emp-board-search');
  var orphanTray = document.getElementById('emp-orphan-tray');
  var modalEl = document.getElementById('emp-move-modal');
  var modalTitle = document.getElementById('emp-move-title');
  var modalOptions = document.getElementById('emp-move-options');
  var modalClose = document.getElementById('emp-move-close');

  var draggedCard = null;
  var cardModalActual = null;
  var moving = false;

  function getCsrfToken() {
    var inp = root.querySelector('input[name="csrfmiddlewaretoken"]') || document.querySelector('input[name="csrfmiddlewaretoken"]');
    if (inp && inp.value) return inp.value;
    var cookies = document.cookie ? document.cookie.split(';') : [];
    for (var i = 0; i < cookies.length; i++) {
      var c = cookies[i].trim();
      if (c.indexOf('csrftoken=') === 0) return decodeURIComponent(c.substring(10));
    }
    return '';
  }

  function setStatus(msg, tone) {
    if (!statusEl) return;
    statusEl.textContent = msg;
    statusEl.className = 'emp-status' + (tone ? (' emp-status--' + tone) : '');
  }

  function findDropZone(empresaId) {
    var val = empresaId === null || empresaId === undefined ? '' : String(empresaId);
    var zones = root.querySelectorAll('.emp-drop-zone');
    for (var i = 0; i < zones.length; i++) {
      if ((zones[i].dataset.empresaId || '') === val) return zones[i];
    }
    return null;
  }

  function refreshCountsAndStates() {
    var orphanCount = 0;
    root.querySelectorAll('.emp-drop-zone').forEach(function (zone) {
      var empId = zone.dataset.empresaId || '';
      var count = zone.querySelectorAll('.emp-dept-card').length;
      zone.classList.toggle('is-empty-zone', count === 0);
      root.querySelectorAll('.js-emp-count').forEach(function (badge) {
        if ((badge.dataset.countFor || '') === empId) {
          badge.textContent = String(count);
        }
      });
      if (empId === '') orphanCount = count;
    });

    if (orphanTray) {
      orphanTray.classList.toggle('has-orphans', orphanCount > 0);
      orphanTray.classList.toggle('is-empty', orphanCount === 0);
      var hint = orphanTray.querySelector('.js-orphan-hint');
      if (hint) {
        hint.textContent = orphanCount > 0
          ? 'Arrastra cada tarjeta o pulsa «Mover» para ubicarla en su empresa.'
          : 'Todos los departamentos tienen empresa asignada · Suelta una tarjeta aquí si deseas desasignarla.';
      }
    }
    var orphanSub = document.getElementById('emp-orphan-sub');
    if (orphanSub) orphanSub.textContent = orphanCount + ' sin empresa';
  }

  function insertarEnZona(zone, card) {
    var emptyMsg = zone.querySelector('.emp-empty-msg');
    if (emptyMsg) zone.insertBefore(card, emptyMsg);
    else zone.appendChild(card);
  }

  function moverDepartamento(card, targetEmpresaId) {
    if (!card || moving) return;
    var destVal = targetEmpresaId === null || targetEmpresaId === undefined ? '' : String(targetEmpresaId);
    var prevVal = card.dataset.empresaId || '';
    if (destVal === prevVal) {
      cerrarModal();
      return;
    }

    var targetZone = findDropZone(destVal);
    if (!targetZone) return;

    var prevZone = card.parentNode;
    var prevNext = card.nextSibling;

    insertarEnZona(targetZone, card);
    card.dataset.empresaId = destVal;
    refreshCountsAndStates();
    cerrarModal();
    if (typeof card.scrollIntoView === 'function') {
      card.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    }

    var codDepto = card.dataset.deptoCodigo || '';
    setStatus('Moviendo ' + codDepto + '…', '');
    moving = true;

    fetch(moverUrl, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': getCsrfToken(),
      },
      body: JSON.stringify({
        departamento_id: Number(card.dataset.deptoId),
        empresa_id: destVal ? Number(destVal) : null,
      }),
    })
      .then(function (resp) {
        var ctype = resp.headers.get('content-type') || '';
        if (ctype.indexOf('application/json') === -1) {
          throw new Error('Tu sesión expiró o no tienes permisos (HTTP ' + resp.status + ').');
        }
        return resp.json().then(function (data) {
          if (!resp.ok || !data.ok) throw new Error(data.error || 'No se pudo mover el departamento.');
          return data;
        });
      })
      .then(function (data) {
        setStatus(
          codDepto + ' asignado a ' + (data.empresa_codigo || 'Sin empresa asignada') + '.',
          'ok'
        );
      })
      .catch(function (err) {
        if (prevZone) prevZone.insertBefore(card, prevNext);
        card.dataset.empresaId = prevVal;
        refreshCountsAndStates();
        setStatus(err.message || 'Error al mover el departamento.', 'err');
      })
      .finally(function () {
        moving = false;
      });
  }

  function abrirModalMover(card) {
    if (!modalEl || !modalOptions || !modalTitle) return;
    cardModalActual = card;
    var cod = card.dataset.deptoCodigo || '';
    var nom = card.dataset.deptoNombre || '';
    var actual = card.dataset.empresaId || '';
    modalTitle.textContent = 'Mover ' + cod + ' — ' + nom;
    modalOptions.innerHTML = '';

    empresas.forEach(function (emp) {
      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'emp-move-opt' + (String(emp.id) === actual ? ' is-current' : '');
      btn.dataset.targetEmpId = String(emp.id);

      var left = document.createElement('span');
      left.style.display = 'inline-flex';
      left.style.alignItems = 'center';
      left.style.gap = '.5rem';

      var swatch = document.createElement('span');
      swatch.className = 'emp-swatch';
      swatch.style.backgroundColor = emp.color || '#0284C7';
      left.appendChild(swatch);

      var txt = document.createElement('span');
      txt.textContent = emp.codigo + ' — ' + emp.nombre;
      left.appendChild(txt);
      btn.appendChild(left);

      if (String(emp.id) === actual) {
        var tag = document.createElement('span');
        tag.className = 'badge badge--info';
        tag.textContent = 'Actual';
        btn.appendChild(tag);
      }
      modalOptions.appendChild(btn);
    });

    var btnOrphan = document.createElement('button');
    btnOrphan.type = 'button';
    btnOrphan.className = 'emp-move-opt' + (actual === '' ? ' is-current' : '');
    btnOrphan.dataset.targetEmpId = '';
    var spOrphan = document.createElement('span');
    spOrphan.textContent = 'Dejar sin empresa asignada (bandeja superior)';
    btnOrphan.appendChild(spOrphan);
    if (actual === '') {
      var tagAct = document.createElement('span');
      tagAct.className = 'badge badge--warning';
      tagAct.textContent = 'Actual';
      btnOrphan.appendChild(tagAct);
    }
    modalOptions.appendChild(btnOrphan);

    modalEl.hidden = false;
  }

  function cerrarModal() {
    if (modalEl) modalEl.hidden = true;
    cardModalActual = null;
  }

  if (modalOptions) {
    modalOptions.addEventListener('click', function (ev) {
      var opt = ev.target.closest('.emp-move-opt');
      if (!opt || !cardModalActual) return;
      moverDepartamento(cardModalActual, opt.dataset.targetEmpId || '');
    });
  }
  if (modalClose) modalClose.addEventListener('click', cerrarModal);
  if (modalEl) {
    modalEl.addEventListener('click', function (ev) {
      if (ev.target === modalEl) cerrarModal();
    });
  }
  document.addEventListener('keydown', function (ev) {
    if (ev.key === 'Escape' && modalEl && !modalEl.hidden) cerrarModal();
  });

  // Drag & Drop nativo en escritorio
  root.addEventListener('dragstart', function (ev) {
    var card = ev.target.closest('.emp-dept-card');
    if (!card || moving) return;
    draggedCard = card;
    card.classList.add('is-dragging');
    root.classList.add('is-board-dragging');
    if (ev.dataTransfer) {
      ev.dataTransfer.effectAllowed = 'move';
      ev.dataTransfer.setData('text/plain', card.dataset.deptoId || '');
    }
  });

  root.addEventListener('dragend', function () {
    if (draggedCard) draggedCard.classList.remove('is-dragging');
    draggedCard = null;
    root.classList.remove('is-board-dragging');
    root.querySelectorAll('.js-drop-wrapper.is-drag-over').forEach(function (w) {
      w.classList.remove('is-drag-over');
    });
  });

  root.querySelectorAll('.js-drop-wrapper').forEach(function (wrapper) {
    wrapper.addEventListener('dragover', function (ev) {
      if (!draggedCard) return;
      ev.preventDefault();
      if (ev.dataTransfer) ev.dataTransfer.dropEffect = 'move';
      wrapper.classList.add('is-drag-over');
    });
    wrapper.addEventListener('dragleave', function (ev) {
      if (!wrapper.contains(ev.relatedTarget)) {
        wrapper.classList.remove('is-drag-over');
      }
    });
    wrapper.addEventListener('drop', function (ev) {
      if (!draggedCard) return;
      ev.preventDefault();
      wrapper.classList.remove('is-drag-over');
      moverDepartamento(draggedCard, wrapper.dataset.empresaId || '');
    });
  });

  // Clicks: abrir selector móvil/teclado o plegar columna en móvil
  root.addEventListener('click', function (ev) {
    var moveBtn = ev.target.closest('.js-open-move');
    if (moveBtn) {
      var card = moveBtn.closest('.emp-dept-card');
      if (card) abrirModalMover(card);
      return;
    }
    var toggleBtn = ev.target.closest('.js-toggle-emp-col');
    if (toggleBtn) {
      var col = toggleBtn.closest('.emp-col');
      if (!col) return;
      var collapsed = col.classList.toggle('is-collapsed-mobile');
      toggleBtn.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
      toggleBtn.innerHTML = collapsed
        ? '<i class="fa-solid fa-chevron-down"></i> Expandir'
        : '<i class="fa-solid fa-chevron-up"></i> Plegar';
    }
  });

  // Buscador rápido en vivo
  if (searchEl) {
    searchEl.addEventListener('input', function () {
      var q = (searchEl.value || '').trim().toLowerCase();
      root.querySelectorAll('.emp-dept-card').forEach(function (card) {
        var match = !q || (card.dataset.search || '').indexOf(q) !== -1;
        card.hidden = !match;
      });
      if (q) {
        root.querySelectorAll('.emp-col.is-collapsed-mobile').forEach(function (col) {
          if (col.querySelector('.emp-dept-card:not([hidden])')) {
            col.classList.remove('is-collapsed-mobile');
          }
        });
      }
    });
  }
})();
