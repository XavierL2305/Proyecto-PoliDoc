/**
 * POLIDOC - Portada Institucional (/)
 * Controla:
 *   1. Estado del header al hacer scroll y Tilt-to-Flat del hero
 *   2. Scrollytelling fijado con barra de progreso y transiciones suaves entre cards
 *   3. Haz de escaneo IA completo top->bottom en la fase Asesor IA
 *   4. Carrusel horizontal animado para Módulos habilitados (con pausa/controles)
 *   5. Reveal progresivo al bajar el scroll y sello SVG HMAC-SHA256
 */
(function () {
  'use strict';

  var prefersReduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (!prefersReduced) {
    document.documentElement.classList.add('portada-js');
  }

  function initThemeButton() {
    var btn = document.getElementById('portada-theme-toggle');
    if (!btn) return;
    var syncAria = function () {
      var isDark = document.documentElement.getAttribute('data-theme') === 'dark';
      btn.setAttribute('aria-pressed', isDark ? 'true' : 'false');
    };
    syncAria();
    btn.addEventListener('click', function () {
      if (typeof window.toggleTheme === 'function') {
        window.toggleTheme();
      } else {
        var cur = document.documentElement.getAttribute('data-theme');
        var next = cur === 'dark' ? 'light' : 'dark';
        document.documentElement.setAttribute('data-theme', next);
        try {
          localStorage.setItem('theme', next);
        } catch (err) {
          /* almacenamiento bloqueado */
        }
      }
      syncAria();
    });
  }

  function initHeaderAndTilt() {
    var header = document.querySelector('.portada-header');
    var shell = document.querySelector('.portada-preview-shell');
    var ticking = false;

    var update = function () {
      ticking = false;
      var y = window.scrollY || window.pageYOffset || 0;
      if (header) {
        header.classList.toggle('is-scrolled', y > 16);
      }
      if (shell) {
        if (prefersReduced || window.innerWidth < 768) {
          shell.style.setProperty('--tilt-deg', '0deg');
          shell.style.setProperty('--tilt-y', '0px');
        } else {
          var progress = Math.min(1, Math.max(0, y / 260));
          var deg = (6 * (1 - progress)).toFixed(2);
          var ty = (12 * (1 - progress)).toFixed(2);
          shell.style.setProperty('--tilt-deg', deg + 'deg');
          shell.style.setProperty('--tilt-y', ty + 'px');
        }
      }
    };

    update();
    window.addEventListener('scroll', function () {
      if (!ticking) {
        ticking = true;
        window.requestAnimationFrame(update);
      }
    }, { passive: true });
    window.addEventListener('resize', update, { passive: true });
  }

  function initScrollytelling() {
    var runway = document.querySelector('.portada-scroll-runway');
    var sticky = document.querySelector('.portada-scroll-sticky');
    var progressFill = document.querySelector('.portada-scroll-progress-fill');
    var stepButtons = Array.prototype.slice.call(
      document.querySelectorAll('.portada-step-btn[data-phase-trigger]')
    );
    var mobileTabs = Array.prototype.slice.call(
      document.querySelectorAll('.portada-mobile-tab[data-phase-trigger]')
    );
    var panels = Array.prototype.slice.call(
      document.querySelectorAll('.portada-stage-panel[data-phase]')
    );
    if (!panels.length) return;

    var phaseIds = panels.map(function (p) {
      return p.getAttribute('data-phase');
    });
    var activePhase = null;
    var manualLockUntil = 0;
    var leaveTimers = {};
    var pulseTimers = {};

    var activatePhase = function (phaseId, forceScan) {
      if (!phaseId) return;
      var changed = activePhase !== phaseId;
      if (!changed && !forceScan) return;
      var prevPhase = activePhase;
      activePhase = phaseId;

      var idx = Math.max(0, phaseIds.indexOf(phaseId));
      if (progressFill && phaseIds.length > 0 && (window.innerWidth < 960 || prefersReduced)) {
        progressFill.style.setProperty('--scroll-progress', String((idx + 1) / phaseIds.length));
      }

      stepButtons.forEach(function (btn) {
        var match = btn.getAttribute('data-phase-trigger') === phaseId;
        btn.classList.toggle('is-active', match);
        btn.setAttribute('aria-current', match ? 'step' : 'false');
      });

      mobileTabs.forEach(function (tab) {
        var match = tab.getAttribute('data-phase-trigger') === phaseId;
        tab.classList.toggle('is-active', match);
        tab.setAttribute('aria-selected', match ? 'true' : 'false');
        tab.setAttribute('tabindex', match ? '0' : '-1');
      });

      panels.forEach(function (panel) {
        var id = panel.getAttribute('data-phase');
        var match = id === phaseId;

        if (leaveTimers[id]) {
          window.clearTimeout(leaveTimers[id]);
          delete leaveTimers[id];
        }
        if (pulseTimers[id]) {
          window.clearTimeout(pulseTimers[id]);
          delete pulseTimers[id];
        }

        if (match) {
          panel.classList.remove('is-leaving');
          panel.classList.add('is-active');
          panel.inert = false;

          if (!prefersReduced && (changed || forceScan)) {
            if (panel.getAttribute('data-phase-ia') === 'true') {
              panel.classList.remove('is-scanning');
              void panel.offsetWidth;
              panel.classList.add('is-scanning');
            } else {
              panel.classList.remove('is-pulsing');
              void panel.offsetWidth;
              panel.classList.add('is-pulsing');
              pulseTimers[id] = window.setTimeout(function () {
                panel.classList.remove('is-pulsing');
              }, 950);
            }
          }
        } else {
          panel.classList.remove('is-scanning', 'is-pulsing');
          if (id === prevPhase && panel.classList.contains('is-active')) {
            panel.classList.remove('is-active');
            panel.classList.add('is-leaving');
            leaveTimers[id] = window.setTimeout(function () {
              panel.classList.remove('is-leaving');
            }, 340);
          } else {
            panel.classList.remove('is-active', 'is-leaving');
          }
          panel.inert = true;
        }
      });
    };

    panels.forEach(function (panel) {
      var beam = panel.querySelector('.portada-ai-scan-beam');
      if (beam) {
        beam.addEventListener('animationend', function () {
          panel.classList.remove('is-scanning');
        });
      }
    });

    function getRunwayMetrics() {
      if (!runway || !sticky) return null;
      var rect = runway.getBoundingClientRect();
      var triggerOffset = 80;
      var maxTravel = Math.max(1, runway.offsetHeight - sticky.offsetHeight);
      return { rect: rect, triggerOffset: triggerOffset, maxTravel: maxTravel };
    }

    stepButtons.forEach(function (btn, idx) {
      btn.addEventListener('click', function () {
        var targetId = btn.getAttribute('data-phase-trigger');
        activatePhase(targetId, true);

        if (window.innerWidth >= 960 && !prefersReduced) {
          var m = getRunwayMetrics();
          if (m) {
            var docTop = (window.scrollY || window.pageYOffset || 0) + m.rect.top;
            var frac = phaseIds.length > 1 ? (idx + 0.2) / phaseIds.length : 0;
            var destY = Math.max(0, docTop - m.triggerOffset + frac * m.maxTravel);
            manualLockUntil = Date.now() + 700;
            window.scrollTo({ top: destY, behavior: 'smooth' });
            if (progressFill) {
              progressFill.style.setProperty(
                '--scroll-progress',
                String(Math.min(1, Math.max(1 / phaseIds.length, (idx + 1) / phaseIds.length)))
              );
            }
          }
        }
      });
    });

    mobileTabs.forEach(function (tab, idx) {
      tab.addEventListener('click', function () {
        activatePhase(tab.getAttribute('data-phase-trigger'), true);
      });
      tab.addEventListener('keydown', function (ev) {
        var nextIdx = null;
        if (ev.key === 'ArrowRight') nextIdx = (idx + 1) % mobileTabs.length;
        if (ev.key === 'ArrowLeft') nextIdx = (idx - 1 + mobileTabs.length) % mobileTabs.length;
        if (nextIdx !== null) {
          ev.preventDefault();
          mobileTabs[nextIdx].focus();
          activatePhase(mobileTabs[nextIdx].getAttribute('data-phase-trigger'), true);
        }
      });
    });

    var scrollTick = false;
    var syncFromRunway = function () {
      scrollTick = false;
      if (prefersReduced || window.innerWidth < 960 || !runway || !sticky) return;
      if (Date.now() < manualLockUntil) return;

      var m = getRunwayMetrics();
      if (!m) return;
      var raw = (m.triggerOffset - m.rect.top) / m.maxTravel;
      var clamped = Math.min(1, Math.max(0, raw));

      if (progressFill) {
        var minStep = 1 / Math.max(1, phaseIds.length);
        progressFill.style.setProperty('--scroll-progress', Math.max(minStep, clamped).toFixed(3));
      }

      var targetIdx = Math.min(phaseIds.length - 1, Math.floor(clamped * phaseIds.length));
      if (clamped >= 0.98) targetIdx = phaseIds.length - 1;
      activatePhase(phaseIds[targetIdx], false);
    };

    window.addEventListener('scroll', function () {
      if (!scrollTick) {
        scrollTick = true;
        window.requestAnimationFrame(syncFromRunway);
      }
    }, { passive: true });
    window.addEventListener('resize', syncFromRunway, { passive: true });

    activatePhase(phaseIds[0], false);
    if (progressFill && phaseIds.length > 0) {
      progressFill.style.setProperty('--scroll-progress', (1 / phaseIds.length).toFixed(3));
    }
  }

  function initModulesCarousel() {
    var viewport = document.querySelector('.portada-carousel-viewport');
    var track = document.querySelector('.portada-carousel-track');
    if (!viewport || !track) return;

    var cards = Array.prototype.slice.call(track.querySelectorAll('.portada-module-card'));
    var prevBtn = document.querySelector('[data-carousel-prev]');
    var nextBtn = document.querySelector('[data-carousel-next]');
    var toggleBtn = document.querySelector('[data-carousel-toggle]');

    if (cards.length < 2) return;

    var hasLoopClones = false;
    if (!prefersReduced) {
      cards.forEach(function (card) {
        var clone = card.cloneNode(true);
        clone.setAttribute('aria-hidden', 'true');
        clone.setAttribute('data-clone', 'true');
        track.appendChild(clone);
      });
      hasLoopClones = true;
    }

    var userPaused = false;
    var hoverPaused = false;
    var focusPaused = false;
    var isDragging = false;
    var touchPausedUntil = 0;
    var rafId = null;
    var inertiaRafId = null;
    var scrollAcc = viewport.scrollLeft || 0;

    var wrapScrollLeft = function (val) {
      if (!hasLoopClones) return Math.max(0, Math.min(viewport.scrollWidth - viewport.clientWidth, val));
      var half = track.scrollWidth / 2;
      if (half <= 0) return val;
      var res = val % half;
      return res < 0 ? res + half : res;
    };

    var stepDistance = function () {
      var firstCard = track.querySelector('.portada-module-card');
      return firstCard ? firstCard.offsetWidth + 20 : 340;
    };

    var syncToggleButton = function () {
      if (!toggleBtn) return;
      toggleBtn.setAttribute('aria-pressed', userPaused ? 'true' : 'false');
      toggleBtn.setAttribute(
        'aria-label',
        userPaused ? 'Reanudar desplazamiento automático' : 'Pausar desplazamiento automático'
      );
    };

    var tick = function () {
      var paused = userPaused || hoverPaused || focusPaused || isDragging || Date.now() < touchPausedUntil;
      if (!paused && !prefersReduced && hasLoopClones) {
        var half = track.scrollWidth / 2;
        if (half > 0) {
          if (Math.abs(viewport.scrollLeft - scrollAcc) > 3) {
            scrollAcc = viewport.scrollLeft;
          }
          scrollAcc += 0.7;
          if (scrollAcc >= half) {
            scrollAcc -= half;
          }
          viewport.scrollLeft = scrollAcc;
        }
      } else if (!isDragging) {
        scrollAcc = viewport.scrollLeft;
      }
      rafId = window.requestAnimationFrame(tick);
    };

    if (!prefersReduced && hasLoopClones) {
      rafId = window.requestAnimationFrame(tick);
    }

    var dragLastX = 0;
    var dragLastTime = 0;
    var dragVelocity = 0;
    var dragScroll = 0;

    var stopInertia = function () {
      if (inertiaRafId !== null) {
        window.cancelAnimationFrame(inertiaRafId);
        inertiaRafId = null;
      }
    };

    viewport.addEventListener('pointerdown', function (ev) {
      if (ev.pointerType === 'touch' || ev.button !== 0) return;
      stopInertia();
      isDragging = true;
      dragLastX = ev.clientX;
      dragLastTime = window.performance ? performance.now() : Date.now();
      dragVelocity = 0;
      dragScroll = viewport.scrollLeft;
      viewport.classList.add('is-dragging');
      if (viewport.setPointerCapture) {
        try {
          viewport.setPointerCapture(ev.pointerId);
        } catch (err) {
          /* captura no soportada */
        }
      }
    });

    viewport.addEventListener('pointermove', function (ev) {
      if (!isDragging) return;
      var now = window.performance ? performance.now() : Date.now();
      var dx = ev.clientX - dragLastX;
      var dt = Math.max(8, now - dragLastTime);
      dragVelocity = dx / dt;
      dragLastX = ev.clientX;
      dragLastTime = now;
      dragScroll = wrapScrollLeft(dragScroll - dx);
      viewport.scrollLeft = dragScroll;
      scrollAcc = viewport.scrollLeft;
    });

    var endDrag = function (ev) {
      if (!isDragging) return;
      isDragging = false;
      viewport.classList.remove('is-dragging');
      if (ev && ev.pointerId !== undefined && viewport.releasePointerCapture) {
        try {
          viewport.releasePointerCapture(ev.pointerId);
        } catch (err) {
          /* ya liberado */
        }
      }
      touchPausedUntil = Date.now() + 1800;

      if (!prefersReduced && Math.abs(dragVelocity) > 0.08) {
        var glide = Math.max(-24, Math.min(24, -dragVelocity * 14));
        var glideStep = function () {
          glide *= 0.9;
          if (Math.abs(glide) < 0.35) {
            inertiaRafId = null;
            return;
          }
          dragScroll = wrapScrollLeft(viewport.scrollLeft + glide);
          viewport.scrollLeft = dragScroll;
          scrollAcc = viewport.scrollLeft;
          inertiaRafId = window.requestAnimationFrame(glideStep);
        };
        inertiaRafId = window.requestAnimationFrame(glideStep);
      }
    };

    viewport.addEventListener('pointerup', endDrag);
    viewport.addEventListener('pointercancel', endDrag);
    viewport.addEventListener('lostpointercapture', endDrag);

    viewport.addEventListener('mouseenter', function () { hoverPaused = true; });
    viewport.addEventListener('mouseleave', function () { hoverPaused = false; });
    viewport.addEventListener('focusin', function () { focusPaused = true; });
    viewport.addEventListener('focusout', function () { focusPaused = false; });
    viewport.addEventListener('touchstart', function () { touchPausedUntil = Date.now() + 4000; }, { passive: true });
    viewport.addEventListener('keydown', function (ev) {
      if (ev.key === 'ArrowRight') {
        ev.preventDefault();
        shiftBy(1);
      } else if (ev.key === 'ArrowLeft') {
        ev.preventDefault();
        shiftBy(-1);
      }
    });

    if (toggleBtn) {
      syncToggleButton();
      toggleBtn.addEventListener('click', function () {
        userPaused = !userPaused;
        syncToggleButton();
      });
    }

    var shiftBy = function (dir) {
      stopInertia();
      var step = stepDistance();
      touchPausedUntil = Date.now() + 2500;
      if (hasLoopClones) {
        var half = track.scrollWidth / 2;
        if (dir < 0 && viewport.scrollLeft <= 4 && half > 0) {
          viewport.scrollLeft += half;
        } else if (dir > 0 && viewport.scrollLeft >= half - 4 && half > 0) {
          viewport.scrollLeft -= half;
        }
      }
      viewport.scrollBy({ left: dir * step, behavior: prefersReduced ? 'auto' : 'smooth' });
    };

    if (prevBtn) prevBtn.addEventListener('click', function () { shiftBy(-1); });
    if (nextBtn) nextBtn.addEventListener('click', function () { shiftBy(1); });

    window.addEventListener('pagehide', function () {
      stopInertia();
      if (rafId !== null) window.cancelAnimationFrame(rafId);
    });
  }

  function initScrollReveal() {
    var items = Array.prototype.slice.call(document.querySelectorAll('[data-reveal]'));
    if (!items.length) return;
    if (prefersReduced || !('IntersectionObserver' in window)) {
      items.forEach(function (el) { el.classList.add('is-revealed'); });
      return;
    }

    var obs = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (entry.isIntersecting) {
          entry.target.classList.add('is-revealed');
          obs.unobserve(entry.target);
        }
      });
    }, { threshold: 0.12, rootMargin: '0px 0px -36px 0px' });

    items.forEach(function (el) { obs.observe(el); });
  }

  function initHmacSeal() {
    var box = document.querySelector('.portada-hmac-box');
    if (!box) return;
    if (prefersReduced || !('IntersectionObserver' in window)) {
      box.classList.add('is-verified');
      return;
    }
    var obs = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (entry.isIntersecting) {
          box.classList.add('is-verified');
          obs.disconnect();
        }
      });
    }, { threshold: 0.35 });
    obs.observe(box);
  }

  document.addEventListener('DOMContentLoaded', function () {
    initThemeButton();
    initHeaderAndTilt();
    initScrollytelling();
    initModulesCarousel();
    initScrollReveal();
    initHmacSeal();
  });
})();
