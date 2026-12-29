/* === Componente global: barra flotante colapsable de acciones === */
(function (root) {
  'use strict';

  var instances = [];
  var prefersReducedMotion = Boolean(
    root.matchMedia && root.matchMedia('(prefers-reduced-motion: reduce)').matches
  );

  function initBar(bar) {
    if (!bar || bar.dataset.stickyInitialized === '1') return;
    bar.dataset.stickyInitialized = '1';

    var targetForm = (bar.dataset.stickyForm && document.getElementById(bar.dataset.stickyForm))
      || bar.closest('form');
    var toggleBtn = bar.querySelector('[data-sticky-toggle]');
    var dirtyEl = bar.querySelector('[data-sticky-dirty]');

    var sentinel = document.createElement('div');
    sentinel.className = 'sticky-actions-sentinel';
    sentinel.setAttribute('aria-hidden', 'true');
    sentinel.style.cssText = 'height:1px;width:100%;pointer-events:none;';
    if (bar.parentNode) {
      bar.parentNode.insertBefore(sentinel, bar.nextSibling);
    }

    var isStickyMode = bar.classList.contains('is-sticky');
    var userExpanded = !bar.classList.contains('is-collapsed');
    var hasInit = false;
    var animSeq = 0;
    var animTimers = [];
    var dirtyReady = false;
    var isDirty = false;

    function clearAnim() {
      for (var i = 0; i < animTimers.length; i++) {
        clearTimeout(animTimers[i]);
      }
      animTimers = [];
      bar.style.width = '';
      bar.style.height = '';
      bar.style.transition = '';
      bar.classList.remove('is-animating', 'is-content-hidden', 'is-content-reveal');
    }

    function updateToggleMeta(collapsed) {
      if (!toggleBtn) return;
      toggleBtn.setAttribute('aria-expanded', String(!collapsed));
      var lbl = collapsed ? 'Desplegar barra de acciones' : 'Colapsar a la derecha';
      toggleBtn.title = lbl;
      toggleBtn.setAttribute('aria-label', lbl);
    }

    function applyInstant(sticky, collapsed) {
      bar.classList.toggle('is-sticky', Boolean(sticky));
      bar.classList.toggle('is-collapsed', Boolean(sticky && collapsed));
      updateToggleMeta(Boolean(sticky && collapsed));
    }

    function syncState(animate) {
      var wasCollapsed = bar.classList.contains('is-collapsed');
      var targetSticky = Boolean(isStickyMode);
      var targetCollapsed = Boolean(targetSticky && !userExpanded);

      if (!animate || prefersReducedMotion || wasCollapsed === targetCollapsed) {
        animSeq += 1;
        clearAnim();
        applyInstant(targetSticky, targetCollapsed);
        return;
      }

      var seq = ++animSeq;
      var startRect = bar.getBoundingClientRect();
      clearAnim();

      if (wasCollapsed && !targetCollapsed) {
        // Desplegar: 1) Ancho -> 2) Alto -> 3) Contenido en cascada
        applyInstant(targetSticky, false);
        var targetRect = bar.getBoundingClientRect();
        var targetW = Math.ceil(targetRect.width);
        var targetH = Math.ceil(targetRect.height);

        bar.classList.add('is-animating', 'is-content-hidden');
        bar.style.width = Math.ceil(startRect.width) + 'px';
        bar.style.height = Math.ceil(startRect.height) + 'px';
        void bar.offsetWidth;

        bar.style.transition =
          'width 240ms cubic-bezier(0.22, 1, 0.36, 1) 0ms, ' +
          'border-radius 240ms ease 0ms, ' +
          'height 190ms cubic-bezier(0.22, 1, 0.36, 1) 170ms, ' +
          'padding 190ms ease 170ms';
        requestAnimationFrame(function () {
          if (seq !== animSeq) return;
          bar.style.width = targetW + 'px';
          bar.style.height = targetH + 'px';
        });

        animTimers.push(setTimeout(function () {
          if (seq !== animSeq) return;
          bar.classList.remove('is-content-hidden');
          bar.classList.add('is-content-reveal');
        }, 290));

        animTimers.push(setTimeout(function () {
          if (seq !== animSeq) return;
          clearAnim();
        }, 560));
      } else {
        // Colapsar: 1) Ocultar contenido -> 2) Alto -> 3) Ancho -> mostrar círculos
        bar.style.width = Math.ceil(startRect.width) + 'px';
        bar.style.height = Math.ceil(startRect.height) + 'px';
        bar.classList.add('is-animating', 'is-content-hidden');
        updateToggleMeta(true);

        animTimers.push(setTimeout(function () {
          if (seq !== animSeq) return;
          bar.style.width = '';
          bar.style.height = '';
          applyInstant(true, true);
          var colRect = bar.getBoundingClientRect();
          var colW = Math.ceil(colRect.width);
          var colH = Math.ceil(colRect.height);

          bar.style.width = Math.ceil(startRect.width) + 'px';
          bar.style.height = Math.ceil(startRect.height) + 'px';
          void bar.offsetWidth;

          bar.style.transition =
            'height 170ms cubic-bezier(0.4, 0, 0.2, 1) 0ms, ' +
            'padding 170ms ease 0ms, ' +
            'width 240ms cubic-bezier(0.4, 0, 0.2, 1) 110ms, ' +
            'border-radius 240ms ease 110ms';
          requestAnimationFrame(function () {
            if (seq !== animSeq) return;
            bar.style.height = colH + 'px';
            bar.style.width = colW + 'px';
          });
        }, 100));

        animTimers.push(setTimeout(function () {
          if (seq !== animSeq) return;
          bar.classList.remove('is-content-hidden');
        }, 300));

        animTimers.push(setTimeout(function () {
          if (seq !== animSeq) return;
          clearAnim();
        }, 490));
      }
    }

    function markDirty(force) {
      if ((!dirtyReady && !force) || isDirty) return;
      isDirty = true;
      if (!dirtyEl) return;
      dirtyEl.classList.add('is-dirty');
      dirtyEl.title = 'Cambios sin guardar';
      var txt = dirtyEl.querySelector('.sticky-dirty-text');
      if (txt) txt.textContent = 'Cambios sin guardar';
      else dirtyEl.textContent = 'Cambios sin guardar';
    }

    if (toggleBtn) {
      toggleBtn.addEventListener('click', function () {
        userExpanded = !userExpanded;
        syncState(true);
      });
    }

    if (dirtyEl) {
      dirtyEl.addEventListener('click', function () {
        if (isStickyMode && !userExpanded) {
          userExpanded = true;
          syncState(true);
        }
      });
    }

    if (typeof IntersectionObserver !== 'undefined') {
      var scrollRoot = bar.closest('.page-content') || null;
      var observer = new IntersectionObserver(
        function (entries) {
          if (!entries || !entries.length) return;
          if (entries[0].isIntersecting) {
            isStickyMode = false;
            userExpanded = false;
          } else {
            isStickyMode = true;
          }
          var shouldAnim = hasInit;
          hasInit = true;
          syncState(shouldAnim);
        },
        { root: scrollRoot, threshold: 0 }
      );
      observer.observe(sentinel);
    } else {
      isStickyMode = false;
      userExpanded = true;
      syncState(false);
    }

    setTimeout(function () {
      dirtyReady = true;
    }, 150);

    if (targetForm) {
      targetForm.addEventListener('input', function () { markDirty(false); });
      targetForm.addEventListener('change', function () { markDirty(false); });
    }

    instances.push({
      bar: bar,
      targetForm: targetForm,
      markDirty: function () { markDirty(true); },
    });
  }

  function hasOpenModal() {
    var modals = document.querySelectorAll(
      '.modal-overlay, .dpr-modal-overlay, [role="dialog"][aria-modal="true"]'
    );
    for (var i = 0; i < modals.length; i++) {
      var m = modals[i];
      if (m.hidden || (m.closest && m.closest('[hidden]'))) continue;
      var cs = root.getComputedStyle ? root.getComputedStyle(m) : null;
      if (
        cs &&
        cs.display !== 'none' &&
        cs.visibility !== 'hidden' &&
        parseFloat(cs.opacity || '1') > 0 &&
        m.getClientRects().length > 0
      ) {
        return true;
      }
    }
    return false;
  }

  function onGlobalKeydown(ev) {
    if (!(ev.ctrlKey || ev.metaKey) || ev.altKey) return;
    if (String(ev.key || '').toLowerCase() !== 's') return;
    var saveBtn = document.querySelector(
      '[data-sticky-actions] [data-sticky-shortcut="save"]'
    );
    if (!saveBtn || saveBtn.disabled) return;
    ev.preventDefault();
    if (hasOpenModal()) return;
    saveBtn.click();
  }

  function initScrollTopButton() {
    var btn = document.getElementById('btn-scroll-top');
    var stickyBar = document.querySelector('[data-sticky-actions]');
    var scrollEl = document.querySelector('.page-content') || root;
    function getScrollTop() {
      if (scrollEl === root) {
        return root.pageYOffset || document.documentElement.scrollTop || 0;
      }
      return scrollEl.scrollTop || 0;
    }

    var targetBtn = null;
    if (stickyBar) {
      if (btn) btn.hidden = true;
      targetBtn = document.createElement('button');
      targetBtn.type = 'button';
      targetBtn.className = 'sticky-scroll-top';
      targetBtn.setAttribute('aria-label', 'Volver arriba');
      targetBtn.title = 'Volver arriba';
      targetBtn.setAttribute('aria-hidden', 'true');
      targetBtn.tabIndex = -1;
      targetBtn.innerHTML = '<i class="fa-solid fa-arrow-up" aria-hidden="true"></i>';
      var toggleBtn = stickyBar.querySelector('[data-sticky-toggle]');
      if (toggleBtn && toggleBtn.parentNode === stickyBar) {
        stickyBar.insertBefore(targetBtn, toggleBtn.nextSibling);
      } else {
        stickyBar.insertBefore(targetBtn, stickyBar.firstChild);
      }
    } else if (btn) {
      targetBtn = btn;
    } else {
      return;
    }

    var ticking = false;
    function syncVisibility() {
      var show = getScrollTop() > 300;
      targetBtn.classList.toggle('is-visible', show);
      targetBtn.setAttribute('aria-hidden', String(!show));
      targetBtn.tabIndex = show ? 0 : -1;
      ticking = false;
    }
    scrollEl.addEventListener(
      'scroll',
      function () {
        if (!ticking) {
          ticking = true;
          requestAnimationFrame(syncVisibility);
        }
      },
      { passive: true }
    );
    syncVisibility();
    targetBtn.addEventListener('click', function () {
      scrollEl.scrollTo({
        top: 0,
        behavior: prefersReducedMotion ? 'auto' : 'smooth',
      });
    });
  }

  function initAll() {
    var bars = document.querySelectorAll('[data-sticky-actions]');
    for (var i = 0; i < bars.length; i++) {
      initBar(bars[i]);
    }
    initScrollTopButton();
    document.addEventListener('keydown', onGlobalKeydown);
  }

  root.PolidocStickyActions = {
    markDirty: function (target) {
      for (var i = 0; i < instances.length; i++) {
        var inst = instances[i];
        if (!target || inst.bar === target || inst.targetForm === target) {
          inst.markDirty();
        }
      }
    },
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initAll);
  } else {
    initAll();
  }
})(window);
