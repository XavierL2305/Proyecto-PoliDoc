/* Control ligero de pestañas internas en /inicio/ */
(function () {
  'use strict';

  function initTabsContainer(container) {
    var btns = container.querySelectorAll('[data-dash-tab-btn]');
    var panes = container.querySelectorAll('[data-dash-tab-pane]');
    if (!btns.length || !panes.length) return;

    function activate(targetKey) {
      for (var i = 0; i < btns.length; i++) {
        var btn = btns[i];
        var active = btn.getAttribute('data-dash-tab-btn') === targetKey;
        btn.classList.toggle('is-active', active);
        btn.setAttribute('aria-selected', active ? 'true' : 'false');
      }
      for (var j = 0; j < panes.length; j++) {
        var pane = panes[j];
        var show = pane.getAttribute('data-dash-tab-pane') === targetKey;
        pane.hidden = !show;
      }
    }

    for (var i = 0; i < btns.length; i++) {
      btns[i].addEventListener('click', function () {
        activate(this.getAttribute('data-dash-tab-btn'));
      });
    }
  }

  document.addEventListener('DOMContentLoaded', function () {
    var groups = document.querySelectorAll('[data-dash-tabs]');
    for (var i = 0; i < groups.length; i++) {
      initTabsContainer(groups[i]);
    }
  });
})();
