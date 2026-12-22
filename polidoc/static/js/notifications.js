document.addEventListener('DOMContentLoaded', function () {
    const notificationsBtn = document.getElementById('notifications-btn');
    const notifCount = document.getElementById('notif-count');

    if (!notificationsBtn) return;

    // Crear dropdown
    const dropdown = document.createElement('div');
    dropdown.className = 'notifications-dropdown';
    dropdown.id = 'notifications-dropdown';

    const header = document.createElement('div');
    header.className = 'notifications-header';

    const headerTitle = document.createElement('h4');
    headerTitle.textContent = 'Notificaciones';
    header.appendChild(headerTitle);

    const markAllBtn = document.createElement('button');
    markAllBtn.className = 'btn btn--ghost btn--sm';
    markAllBtn.id = 'mark-all-read';
    markAllBtn.textContent = 'Marcar todas como leídas';
    header.appendChild(markAllBtn);

    dropdown.appendChild(header);

    const list = document.createElement('div');
    list.className = 'notifications-list';
    list.id = 'notifications-list';
    const loading = document.createElement('div');
    loading.className = 'notifications-loading';
    loading.textContent = 'Cargando...';
    list.appendChild(loading);
    dropdown.appendChild(list);

    notificationsBtn.parentElement.appendChild(dropdown);

    // Toggle
    notificationsBtn.addEventListener('click', function (e) {
        e.stopPropagation();
        dropdown.classList.toggle('active');
        if (dropdown.classList.contains('active')) {
            loadNotifications();
        }
    });

    // Cerrar al hacer click fuera
    document.addEventListener('click', function (e) {
        if (!dropdown.contains(e.target) && !notificationsBtn.contains(e.target)) {
            dropdown.classList.remove('active');
        }
    });

    // Marcar todas como leídas
    markAllBtn.addEventListener('click', function () {
        fetch('/api/notificaciones/leer-todas/', {
            method: 'POST',
            headers: { 'X-CSRFToken': getCookie('csrftoken') },
        })
            .then(function (r) { return r.json(); })
            .then(function (data) {
                if (data.status === 'ok') loadNotifications();
            })
            .catch(function () { });
    });

    var lastKnownUnread = null;
    var notifInterval = null;
    var maintCountdownTimer = null;
    var maintRecheckTimer = null;
    var maintCountdownEndMs = null;
    var lastInteractionTs = Date.now();
    var lastInteractionRecordedTs = lastInteractionTs;
    var VALID_MAINT_LEVELS = { warning: true, danger: true, info: true };

    function recordInteraction() {
        var now = Date.now();
        if (now - lastInteractionRecordedTs < 5000) return;
        lastInteractionRecordedTs = now;
        lastInteractionTs = now;
    }

    ['pointerdown', 'keydown', 'scroll'].forEach(function (ev) {
        document.addEventListener(ev, recordInteraction, { passive: true, capture: true });
    });

    function formatCountdown(totalSec) {
        var s = Math.max(0, Math.floor(totalSec));
        var h = Math.floor(s / 3600);
        var m = Math.floor((s % 3600) / 60);
        var sec = s % 60;
        var mm = String(m).padStart(2, '0');
        var ss = String(sec).padStart(2, '0');
        return h > 0 ? (h + ':' + mm + ':' + ss) : (mm + ':' + ss);
    }

    function stopMaintenanceCountdown() {
        if (maintCountdownTimer !== null) {
            clearInterval(maintCountdownTimer);
            maintCountdownTimer = null;
        }
        if (maintRecheckTimer !== null) {
            clearTimeout(maintRecheckTimer);
            maintRecheckTimer = null;
        }
        maintCountdownEndMs = null;
        var el = document.getElementById('app-maintenance-countdown');
        if (el) {
            el.hidden = true;
            el.textContent = '';
        }
    }

    function startMaintenanceCountdown(segundosRestantes) {
        var el = document.getElementById('app-maintenance-countdown');
        var seg = Number(segundosRestantes);
        if (!el || !isFinite(seg) || seg <= 0) {
            stopMaintenanceCountdown();
            return;
        }
        if (maintCountdownTimer !== null) {
            clearInterval(maintCountdownTimer);
            maintCountdownTimer = null;
        }
        if (maintRecheckTimer !== null) {
            clearTimeout(maintRecheckTimer);
            maintRecheckTimer = null;
        }
        maintCountdownEndMs = Date.now() + seg * 1000;

        function tick() {
            var rem = Math.max(0, Math.ceil((maintCountdownEndMs - Date.now()) / 1000));
            el.textContent = rem > 0 ? ('Faltan ' + formatCountdown(rem)) : '00:00';
            el.hidden = false;
            if (rem <= 0) {
                if (maintCountdownTimer !== null) {
                    clearInterval(maintCountdownTimer);
                    maintCountdownTimer = null;
                }
                if (maintRecheckTimer === null) {
                    maintRecheckTimer = setTimeout(function () {
                        maintRecheckTimer = null;
                        loadNotificationCount();
                    }, 1200);
                }
            }
        }
        tick();
        maintCountdownTimer = setInterval(tick, 1000);
    }

    function syncMaintenanceBanner(aviso) {
        var banner = document.getElementById('app-maintenance-banner');
        var textEl = document.getElementById('app-maintenance-text');
        if (!banner || !textEl) return;

        var activo = Boolean(aviso && aviso.activo && aviso.mensaje);
        if (activo) {
            var nivel = VALID_MAINT_LEVELS[aviso.nivel] ? aviso.nivel : 'warning';
            banner.className = 'app-maintenance app-maintenance--' + nivel;
            textEl.textContent = String(aviso.mensaje);
            banner.hidden = false;
            startMaintenanceCountdown(aviso.segundos_restantes);
        } else {
            banner.hidden = true;
            textEl.textContent = '';
            stopMaintenanceCountdown();
        }
        document.dispatchEvent(new CustomEvent('polidoc:mantenimiento-change', {
            detail: activo ? aviso : null,
        }));
    }

    window.polidocSyncMaintenanceBanner = syncMaintenanceBanner;

    (function initMaintenanceCountdown() {
        var banner = document.getElementById('app-maintenance-banner');
        if (banner && !banner.hidden && banner.dataset.restantes) {
            startMaintenanceCountdown(Number(banner.dataset.restantes));
        }
    })();

    function updateBadge(count) {
        var total = Number(count) || 0;
        notifCount.textContent = total;
        notifCount.style.display = total > 0 ? 'flex' : 'none';
    }

    function startPolling() {
        if (notifInterval !== null) return;
        notifInterval = setInterval(function () {
            if (!document.hidden) loadNotificationCount();
        }, 30000);
    }

    function stopPolling() {
        if (notifInterval !== null) {
            clearInterval(notifInterval);
            notifInterval = null;
        }
    }

    // Cargar solo el contador al inicio y pausar completamente en segundo plano
    if (!document.hidden) {
        loadNotificationCount();
        startPolling();
    }

    document.addEventListener('visibilitychange', function () {
        if (document.hidden) {
            stopPolling();
        } else {
            loadNotificationCount();
            startPolling();
        }
    });

    function loadNotificationCount() {
        var idleSeg = Math.max(0, Math.floor((Date.now() - lastInteractionTs) / 1000));
        var ruta = encodeURIComponent(window.location.pathname || '/');
        fetch('/api/notificaciones/?solo_conteo=1&idle_s=' + idleSeg + '&ruta=' + ruta)
            .then(function (r) {
                if (!r.ok) throw new Error(r.status);
                return r.json();
            })
            .then(function (data) {
                syncMaintenanceBanner(data.mantenimiento);
                var nuevoConteo = Number(data.no_leidas) || 0;
                updateBadge(nuevoConteo);
                if (
                    dropdown.classList.contains('active') &&
                    lastKnownUnread !== null &&
                    nuevoConteo !== lastKnownUnread
                ) {
                    loadNotifications();
                }
                lastKnownUnread = nuevoConteo;
            })
            .catch(function () { });
    }

    // ── Cargar notificaciones ──
    function loadNotifications() {
        fetch('/api/notificaciones/')
            .then(function (r) {
                if (!r.ok) throw new Error(r.status);
                return r.json();
            })
            .then(function (data) {
                syncMaintenanceBanner(data.mantenimiento);
                updateBadge(data.no_leidas);
                lastKnownUnread = Number(data.no_leidas) || 0;

                var listEl = document.getElementById('notifications-list');
                if (!listEl) return;
                listEl.innerHTML = '';

                if (!data.notificaciones || data.notificaciones.length === 0) {
                    var empty = document.createElement('div');
                    empty.className = 'notifications-empty';
                    empty.textContent = 'No hay notificaciones';
                    listEl.appendChild(empty);
                    return;
                }

                data.notificaciones.forEach(function (n) {
                    listEl.appendChild(createNotificationItem(n));
                });
            })
            .catch(function () {
                var listEl = document.getElementById('notifications-list');
                if (listEl) {
                    listEl.innerHTML = '';
                    var err = document.createElement('div');
                    err.className = 'notifications-empty';
                    err.textContent = 'Error al cargar notificaciones';
                    listEl.appendChild(err);
                }
            });
    }

    // ── Construir item de notificación (XSS-safe) ──
    function createNotificationItem(n) {
        var item = document.createElement('div');
        item.className = 'notification-item' + (n.leida ? '' : ' unread');
        item.dataset.id = n.id;
        item.dataset.url = n.url_accion || '';

        // Ícono
        var iconWrap = document.createElement('div');
        iconWrap.className = 'notification-icon notification-icon--' + escapeAttr(n.tipo);
        var iconInner = document.createElement('i');
        iconInner.className = 'fa-solid ' + getNotificationIcon(n.tipo);
        iconWrap.appendChild(iconInner);
        item.appendChild(iconWrap);

        // Contenido
        var content = document.createElement('div');
        content.className = 'notification-content';

        var title = document.createElement('div');
        title.className = 'notification-title';
        title.textContent = n.titulo;
        if (n.es_de_otro_departamento) {
            var badge = document.createElement('span');
            badge.className = 'badge-dept';
            badge.textContent = 'Otro depto';
            title.appendChild(badge);
        }
        content.appendChild(title);

        var msg = document.createElement('div');
        msg.className = 'notification-message';
        msg.textContent = n.mensaje;
        content.appendChild(msg);

        var time = document.createElement('div');
        time.className = 'notification-time';
        time.textContent = n.fecha_creacion;
        content.appendChild(time);

        // Botón "Evaluar" para tipos que requieren acción
        if (n.url_accion && requiresAction(n.tipo)) {
            var actions = document.createElement('div');
            actions.className = 'notification-actions';

            var btn = document.createElement('button');
            btn.className = 'notif-btn notif-btn--view';
            btn.textContent = ' Evaluar';
            var btnIcon = document.createElement('i');
            btnIcon.className = 'fa-solid fa-eye';
            btn.insertBefore(btnIcon, btn.firstChild);
            btn.addEventListener('click', function (e) {
                e.stopPropagation();
                window.location.href = n.url_accion;
            });
            actions.appendChild(btn);
            content.appendChild(actions);
        }

        item.appendChild(content);

        // Click en el item → marcar leído + navegar
        item.addEventListener('click', function () {
            markAsRead(n.id);
            if (n.url_accion) window.location.href = n.url_accion;
        });

        return item;
    }

    function requiresAction(tipo) {
        return tipo === 'solicitud_descarga' ||
               tipo === 'solicitud_aprobacion' ||
               tipo === 'planilla_pendiente';
    }

    function markAsRead(id) {
        fetch('/api/notificaciones/' + id + '/leer/', {
            method: 'POST',
            headers: { 'X-CSRFToken': getCookie('csrftoken') },
        })
            .then(function (r) { return r.json(); })
            .then(function (data) {
                if (data.status === 'ok') loadNotifications();
            })
            .catch(function () { });
    }

    // ── Mapa de íconos (font-awesome classes) ──
    function getNotificationIcon(tipo) {
        var icons = {
            solicitud_descarga: 'fa-download',
            aprobacion_descarga: 'fa-circle-check',
            rechazo_descarga: 'fa-circle-xmark',
            documento_asignado: 'fa-file-circle-check',
            solicitud_aprobacion: 'fa-file-circle-plus',
            aprobacion_documento: 'fa-circle-check',
            rechazo_documento: 'fa-circle-xmark',
            planilla_pendiente: 'fa-file-signature',
            nueva_version: 'fa-code-branch',
            propiedad_transferida: 'fa-right-left',
            documento_distribuido: 'fa-share-nodes',
            distribucion_revocada: 'fa-ban',
            cambio_vigencia: 'fa-calendar-check',
            aprobacion_escalada: 'fa-hourglass-half',
            edicion_formato: 'fa-layer-group',
            sistema: 'fa-bell',
        };
        return icons[tipo] || icons.sistema;
    }

    // ── Helpers ──
    function escapeAttr(str) {
        return String(str).replace(/[^a-z0-9_-]/gi, '');
    }

    function getCookie(name) {
        var cookieValue = null;
        if (document.cookie && document.cookie !== '') {
            var cookies = document.cookie.split(';');
            for (var i = 0; i < cookies.length; i++) {
                var cookie = cookies[i].trim();
                if (cookie.substring(0, name.length + 1) === name + '=') {
                    cookieValue = decodeURIComponent(cookie.substring(name.length + 1));
                    break;
                }
            }
        }
        return cookieValue;
    }
});
