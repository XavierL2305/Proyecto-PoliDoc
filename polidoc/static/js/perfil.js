/**
 * POLIDOC - Perfil de usuario
 * Gestiona pestañas (incluyendo resolución de #hash a su panel) y foto de perfil.
 */
(function () {
  'use strict';

  var root = document.getElementById('profile-page-root');
  if (!root) return;

  var tabButtons = Array.prototype.slice.call(
    root.querySelectorAll('.profile-tab-btn[data-tab]')
  );
  var tabPanels = Array.prototype.slice.call(
    root.querySelectorAll('.profile-tab-panel[data-tab-panel]')
  );

  function activateTab(tabId) {
    if (!tabButtons.length || !tabPanels.length) return false;
    var hasPanel = tabPanels.some(function (panel) {
      return panel.getAttribute('data-tab-panel') === tabId;
    });
    if (!hasPanel) {
      tabId = tabPanels[0].getAttribute('data-tab-panel');
    }

    tabButtons.forEach(function (btn) {
      var isActive = btn.getAttribute('data-tab') === tabId;
      btn.classList.toggle('active', isActive);
      btn.setAttribute('aria-selected', isActive ? 'true' : 'false');
    });

    tabPanels.forEach(function (panel) {
      var isActive = panel.getAttribute('data-tab-panel') === tabId;
      panel.classList.toggle('active', isActive);
      panel.setAttribute('aria-hidden', isActive ? 'false' : 'true');
    });
    return true;
  }

  function resolveHash(hash, shouldScroll) {
    if (!hash || hash.length < 2 || hash.charAt(0) !== '#') return false;
    var target = document.getElementById(hash.slice(1));
    if (!target) return false;

    var panel = target.closest('.profile-tab-panel[data-tab-panel]');
    if (panel) {
      activateTab(panel.getAttribute('data-tab-panel'));
    }
    if (shouldScroll) {
      window.requestAnimationFrame(function () {
        target.scrollIntoView({ behavior: 'smooth', block: 'start' });
      });
    }
    return true;
  }

  tabButtons.forEach(function (btn) {
    btn.addEventListener('click', function () {
      activateTab(btn.getAttribute('data-tab'));
    });
  });

  root.querySelectorAll('.profile-anchor-link').forEach(function (link) {
    link.addEventListener('click', function (e) {
      var href = link.getAttribute('href') || '';
      if (resolveHash(href, true)) {
        e.preventDefault();
      }
    });
  });

  window.addEventListener('hashchange', function () {
    resolveHash(window.location.hash, true);
  });

  if (!resolveHash(window.location.hash, true)) {
    var initialTab = root.getAttribute('data-initial-tab') || 'cuenta';
    activateTab(initialTab);
  }

  /* ---------- foto de perfil ---------- */
  var fileInput = document.getElementById('id_foto_perfil_hero');
  var photoForm = document.getElementById('form-foto-perfil');
  var preview = document.getElementById('foto-preview');
  var placeholder = document.getElementById('foto-preview-placeholder');
  var errorEl = document.getElementById('foto-error');
  var btnEliminar = document.getElementById('btn-eliminar-foto');

  var allowedTypes = ['image/jpeg', 'image/jpg', 'image/png', 'image/gif', 'image/webp'];
  var maxSize = 5 * 1024 * 1024;

  function showPhotoError(message) {
    if (!errorEl) return;
    errorEl.textContent = message;
    errorEl.hidden = !message;
  }

  if (fileInput && photoForm) {
    fileInput.addEventListener('change', function () {
      showPhotoError('');
      if (!fileInput.files || !fileInput.files[0]) return;

      var file = fileInput.files[0];
      if (allowedTypes.indexOf(file.type) === -1) {
        showPhotoError('Formato no permitido. Use JPG, JPEG, PNG, GIF o WEBP.');
        fileInput.value = '';
        return;
      }
      if (file.size > maxSize) {
        showPhotoError('La imagen excede 5MB. Use una imagen más pequeña.');
        fileInput.value = '';
        return;
      }

      var reader = new FileReader();
      reader.onload = function (e) {
        if (preview) {
          preview.src = e.target.result;
          preview.hidden = false;
        }
        if (placeholder) {
          placeholder.hidden = true;
        }
        if (typeof photoForm.requestSubmit === 'function') {
          photoForm.requestSubmit();
        } else {
          photoForm.submit();
        }
      };
      reader.readAsDataURL(file);
    });
  }

  if (btnEliminar) {
    btnEliminar.addEventListener('click', function () {
      if (!window.confirm('¿Estás seguro de eliminar tu foto de perfil?')) return;
      var deleteUrl = root.getAttribute('data-delete-photo-url');
      var csrfToken = root.getAttribute('data-csrf-token') || '';
      if (!deleteUrl) return;

      fetch(deleteUrl, {
        method: 'POST',
        headers: {
          'X-CSRFToken': csrfToken,
          'Content-Type': 'application/json'
        }
      })
        .then(function (r) { return r.json(); })
        .then(function (data) {
          if (data && data.ok) {
            window.location.reload();
          }
        })
        .catch(function () {
          showPhotoError('No se pudo eliminar la foto. Inténtalo de nuevo.');
        });
    });
  }
})();
