/* ==========================================================================
   POLIDOC — Motor OOP de controles y validación para formularios dinámicos
   Reutilizable en todas las vistas que incluyan _formato_dinamico.html.
   ========================================================================== */
(function (global) {
  'use strict';

  var PATRON_NUMERO_ESTRICTO = /^[+-]?\d+(?:[.,]\d+)?$/;
  var PATRON_NUMERO_BANDA = /-?\d+(?:[.,]\d+)?/;
  var PORTAL_ID = 'polidoc-combo-num-portal';

  /** Utilidades puras de validación y parseo de celdas. */
  class ValidadorCelda {
    static extraerNumeroBanda(texto) {
      if (texto === null || texto === undefined || texto === '') return null;
      var m = String(texto).trim().match(PATRON_NUMERO_BANDA);
      if (!m) return null;
      var num = Number(m[0].replace(',', '.'));
      return Number.isFinite(num) ? num : null;
    }

    static limitesDeColumna(col, matrizCfg) {
      var minVal = (col.min_valor !== undefined && col.min_valor !== null && col.min_valor !== '')
        ? Number(col.min_valor)
        : null;
      var maxVal = (col.max_valor !== undefined && col.max_valor !== null && col.max_valor !== '')
        ? Number(col.max_valor)
        : null;
      if (!Number.isFinite(minVal)) minVal = null;
      if (!Number.isFinite(maxVal)) maxVal = null;

      var etiquetasPermitidas = [];
      if (matrizCfg && matrizCfg.mapa_filas && col.clave === (matrizCfg.clave_banda || 'banda')) {
        Object.keys(matrizCfg.mapa_filas).forEach(function (k) {
          var t = String(k).trim();
          if (t) etiquetasPermitidas.push(t);
        });
      }
      if ((minVal === null || maxVal === null) && etiquetasPermitidas.length > 0) {
        var vals = etiquetasPermitidas
          .map(function (etq) { return ValidadorCelda.extraerNumeroBanda(etq); })
          .filter(function (n) { return n !== null; });
        if (vals.length > 0) {
          if (minVal === null) minVal = Math.min.apply(null, vals);
          if (maxVal === null) maxVal = Math.max.apply(null, vals);
        }
      }

      var permitirNeg = Boolean(col.permitir_negativos) || (minVal !== null && minVal < 0);
      return {
        minValor: minVal,
        maxValor: maxVal,
        permitirNegativos: permitirNeg,
        soloEntero: String(col.tipo || '').trim().toLowerCase() === 'entero',
        etiquetasPermitidas: etiquetasPermitidas,
      };
    }

    static normalizarNumero(valor, reglas) {
      var crudo = (valor === null || valor === undefined) ? '' : String(valor).trim();
      if (!crudo) {
        return { valido: true, vacio: true, numero: null, normalizado: '', mensaje: '' };
      }

      // Compatibilidad con etiquetas históricas como "(-20°C)" o "4°"
      var etqOriginal = null;
      var lowerCrudo = crudo.toLowerCase();
      (reglas.etiquetasPermitidas || []).some(function (etq) {
        if (etq.toLowerCase() === lowerCrudo) {
          etqOriginal = etq;
          return true;
        }
        return false;
      });

      var numero = null;
      var esEtiqueta = false;
      if (etqOriginal !== null) {
        numero = ValidadorCelda.extraerNumeroBanda(etqOriginal);
        esEtiqueta = true;
      } else {
        if (!PATRON_NUMERO_ESTRICTO.test(crudo)) {
          return {
            valido: false,
            vacio: false,
            numero: null,
            normalizado: crudo,
            mensaje: 'Solo se permiten valores numéricos.',
          };
        }
        numero = Number(crudo.replace(',', '.'));
      }

      if (numero === null || !Number.isFinite(numero)) {
        return {
          valido: false,
          vacio: false,
          numero: null,
          normalizado: crudo,
          mensaje: 'Ingrese un número válido.',
        };
      }

      if (reglas.soloEntero && !Number.isInteger(numero)) {
        return {
          valido: false,
          vacio: false,
          numero: numero,
          normalizado: crudo,
          mensaje: 'Debe ser un número entero.',
        };
      }

      if (!reglas.permitirNegativos && numero < 0) {
        return {
          valido: false,
          vacio: false,
          numero: numero,
          normalizado: crudo,
          mensaje: 'No se permiten valores negativos.',
        };
      }

      if (reglas.minValor !== null && reglas.maxValor !== null) {
        if (numero < reglas.minValor || numero > reglas.maxValor) {
          return {
            valido: false,
            vacio: false,
            numero: numero,
            normalizado: crudo,
            mensaje: 'Debe estar entre ' + reglas.minValor + ' y ' + reglas.maxValor + '.',
          };
        }
      } else if (reglas.minValor !== null && numero < reglas.minValor) {
        return {
          valido: false,
          vacio: false,
          numero: numero,
          normalizado: crudo,
          mensaje: 'Debe ser mayor o igual a ' + reglas.minValor + '.',
        };
      } else if (reglas.maxValor !== null && numero > reglas.maxValor) {
        return {
          valido: false,
          vacio: false,
          numero: numero,
          normalizado: crudo,
          mensaje: 'Debe ser menor o igual a ' + reglas.maxValor + '.',
        };
      }

      return {
        valido: true,
        vacio: false,
        numero: numero,
        normalizado: esEtiqueta ? etqOriginal : crudo.replace(',', '.'),
        mensaje: '',
      };
    }

    static esEscrituraParcialNumerica(crudo, permitirNegativos) {
      if (crudo === '-' || crudo === '+') {
        return permitirNegativos || crudo === '+';
      }
      return /^[+-]?\d*[.,]$/.test(crudo) && (permitirNegativos || !crudo.startsWith('-'));
    }

    static normalizarSiNo(v) {
      if (v === true) return 'si';
      if (v === false) return 'no';
      var low = String(v === undefined || v === null ? '' : v).trim().toLowerCase();
      if (low === 'si' || low === 'sí' || low === 's' || low === '1' || low === 'true' || low === 'x') return 'si';
      if (low === 'no' || low === 'n' || low === '0' || low === 'false') return 'no';
      return '';
    }
  }

  /** Menú flotante único montado en document.body para evitar clipping de overflow-x. */
  class MenuPortalCombo {
    constructor() {
      this.el = null;
      this.owner = null;
      this.items = [];
      this.activeIdx = -1;
      this._boundDocClick = this._onDocMouseDown.bind(this);
      this._boundScrollResize = this._onRepositionOrClose.bind(this);
    }

    _ensureEl() {
      if (this.el) return this.el;
      var existente = document.getElementById(PORTAL_ID);
      if (existente) {
        this.el = existente;
        return this.el;
      }
      var div = document.createElement('div');
      div.id = PORTAL_ID;
      div.className = 'combo-num-menu';
      div.setAttribute('role', 'listbox');
      div.hidden = true;
      document.body.appendChild(div);
      this.el = div;
      return this.el;
    }

    open(control, sections, filtro, manualHint) {
      var menu = this._ensureEl();
      if (this.owner && this.owner !== control) {
        this.owner._setExpanded(false);
      }
      this.owner = control;
      this.items = [];
      this.activeIdx = -1;
      menu.innerHTML = '';

      var query = String(filtro || '').trim().toLowerCase();
      var total = 0;

      sections.forEach(function (sec) {
        var filtrados = sec.opciones.filter(function (op) {
          if (!query) return true;
          return op.toLowerCase().indexOf(query) !== -1;
        });
        if (!filtrados.length) return;

        var title = document.createElement('div');
        title.className = 'combo-num-group-title';
        title.textContent = sec.titulo;
        menu.appendChild(title);

        filtrados.forEach(function (valorOp) {
          var item = document.createElement('button');
          item.type = 'button';
          item.className = 'combo-num-item';
          item.setAttribute('role', 'option');
          item.dataset.valor = valorOp;
          item.textContent = valorOp;
          if (valorOp.toLowerCase() === query) {
            item.classList.add('is-selected');
          }
          var idx = this.items.length;
          item.addEventListener('mousedown', function (e) {
            e.preventDefault();
            if (this.owner) {
              this.owner.selectFromMenu(valorOp);
            }
          }.bind(this));
          item.addEventListener('mouseenter', function () {
            this.setActive(idx);
          }.bind(this));
          menu.appendChild(item);
          this.items.push(item);
          total += 1;
        }.bind(this));
      }.bind(this));

      if (manualHint) {
        var hint = document.createElement('div');
        hint.className = 'combo-num-hint';
        hint.textContent = manualHint;
        menu.appendChild(hint);
      }

      if (!total && !manualHint) {
        var vacio = document.createElement('div');
        vacio.className = 'combo-num-empty';
        vacio.textContent = 'Escribe un número válido para este campo.';
        menu.appendChild(vacio);
      }

      menu.hidden = false;
      control._setExpanded(true);
      this.position(control.wrapEl || control.inputEl);

      if (!this._listenersBound) {
        document.addEventListener('mousedown', this._boundDocClick);
        window.addEventListener('resize', this._boundScrollResize);
        window.addEventListener('scroll', this._boundScrollResize, true);
        this._listenersBound = true;
      }
    }

    position(anchorEl) {
      if (!this.el || this.el.hidden || !anchorEl) return;
      var rect = anchorEl.getBoundingClientRect();
      var vw = window.innerWidth || document.documentElement.clientWidth;
      var vh = window.innerHeight || document.documentElement.clientHeight;
      var width = Math.max(rect.width, 165);
      if (width > vw - 16) width = vw - 16;

      var left = Math.min(Math.max(8, rect.left), vw - width - 8);
      this.el.style.width = width + 'px';
      this.el.style.left = left + 'px';

      var menuHeight = Math.min(this.el.scrollHeight || 220, 240);
      var spaceBelow = vh - rect.bottom - 8;
      var spaceAbove = rect.top - 8;

      if (spaceBelow >= 140 || spaceBelow >= spaceAbove) {
        this.el.style.top = (rect.bottom + 3) + 'px';
        this.el.style.maxHeight = Math.max(110, Math.min(240, spaceBelow)) + 'px';
      } else {
        var maxH = Math.max(110, Math.min(240, spaceAbove));
        var topPos = Math.max(8, rect.top - Math.min(menuHeight, maxH) - 3);
        this.el.style.top = topPos + 'px';
        this.el.style.maxHeight = maxH + 'px';
      }
    }

    moveSelection(delta) {
      if (!this.isOpen() || !this.items.length) return;
      var next = this.activeIdx + delta;
      if (next < 0) next = this.items.length - 1;
      if (next >= this.items.length) next = 0;
      this.setActive(next);
    }

    setActive(idx) {
      this.items.forEach(function (it, i) {
        it.classList.toggle('is-active', i === idx);
      });
      this.activeIdx = idx;
      if (idx >= 0 && this.items[idx]) {
        this.items[idx].scrollIntoView({ block: 'nearest' });
      }
    }

    getActiveValue() {
      if (this.activeIdx >= 0 && this.items[this.activeIdx]) {
        return this.items[this.activeIdx].dataset.valor || '';
      }
      return null;
    }

    isOpenFor(control) {
      return Boolean(this.el && !this.el.hidden && this.owner === control);
    }

    isOpen() {
      return Boolean(this.el && !this.el.hidden);
    }

    close() {
      if (this.el) this.el.hidden = true;
      if (this.owner) {
        this.owner._setExpanded(false);
        this.owner = null;
      }
      this.items = [];
      this.activeIdx = -1;
    }

    _onDocMouseDown(e) {
      if (!this.isOpen()) return;
      if (this.el && this.el.contains(e.target)) return;
      if (this.owner && this.owner.el && this.owner.el.contains(e.target)) return;
      this.close();
    }

    _onRepositionOrClose(e) {
      if (!this.isOpen()) return;
      if (e && e.target && this.el && (e.target === this.el || this.el.contains(e.target))) {
        return;
      }
      if (e && e.type === 'resize') {
        this.close();
        return;
      }
      // Si el scroll proviene del contenedor horizontal de tabla o página, reposicionar o cerrar
      if (this.owner && this.owner.wrapEl) {
        var r = this.owner.wrapEl.getBoundingClientRect();
        var vh = window.innerHeight || document.documentElement.clientHeight;
        if (r.bottom < 0 || r.top > vh) {
          this.close();
        } else {
          this.position(this.owner.wrapEl);
        }
      } else {
        this.close();
      }
    }
  }

  var PORTAL_COMBO = new MenuPortalCombo();

  /** Clase base para cada control de celda de una tabla dinámica. */
  class ControlCelda {
    constructor(colDef, valorInicial, ctx) {
      this.col = colDef || {};
      this.valorInicial = valorInicial;
      this.ctx = ctx || {};
      this.el = null;
      this.inputEl = null;
      this.tdEl = null;
      this.errorMensaje = '';
    }

    attachTd(td) {
      this.tdEl = td;
    }

    getValue() {
      return this.inputEl ? String(this.inputEl.value || '') : '';
    }

    setValue(val) {
      if (this.inputEl) {
        this.inputEl.value = (val === null || val === undefined) ? '' : String(val);
      }
    }

    focus() {
      if (this.inputEl && typeof this.inputEl.focus === 'function') {
        this.inputEl.focus();
      }
    }

    validar() {
      return { valido: true, mensaje: '' };
    }

    marcarEstado(res) {
      this.errorMensaje = res && !res.valido ? (res.mensaje || '') : '';
      var invalido = Boolean(res && !res.valido);
      if (this.tdEl) {
        this.tdEl.classList.toggle('celda-invalida', invalido);
        if (invalido && this.errorMensaje) {
          this.tdEl.title = this.errorMensaje;
        } else {
          this.tdEl.removeAttribute('title');
        }
      }
      if (this.inputEl) {
        this.inputEl.setAttribute('aria-invalid', invalido ? 'true' : 'false');
      }
    }

    _notifyChange() {
      if (typeof this.ctx.onChange === 'function') {
        this.ctx.onChange(this);
      }
    }

    render() {
      return this.el;
    }
  }

  class ControlSoloLectura extends ControlCelda {
    constructor(colDef, valorInicial, ctx) {
      super(colDef, valorInicial, ctx);
      var wrap = document.createElement('span');
      var valFijo = (valorInicial !== undefined && valorInicial !== null) ? String(valorInicial) : '';
      var lbl = document.createElement('span');
      lbl.textContent = valFijo;
      lbl.style.fontWeight = '600';
      var hid = document.createElement('input');
      hid.type = 'hidden';
      hid.dataset.col = this.col.clave;
      hid.value = valFijo;
      wrap.appendChild(lbl);
      wrap.appendChild(hid);
      this.el = wrap;
      this.inputEl = hid;
    }
  }

  class ControlTexto extends ControlCelda {
    constructor(colDef, valorInicial, ctx) {
      super(colDef, valorInicial, ctx);
      var inp = document.createElement('input');
      inp.type = 'text';
      inp.dataset.col = this.col.clave;
      inp.autocomplete = 'off';
      if (valorInicial !== undefined && valorInicial !== null && valorInicial !== '') {
        inp.value = String(valorInicial);
      }
      inp.addEventListener('input', this._notifyChange.bind(this));
      this.el = inp;
      this.inputEl = inp;
    }
  }

  class ControlTextarea extends ControlCelda {
    constructor(colDef, valorInicial, ctx) {
      super(colDef, valorInicial, ctx);
      var ta = document.createElement('textarea');
      ta.rows = 2;
      ta.dataset.col = this.col.clave;
      ta.autocomplete = 'off';
      if (valorInicial !== undefined && valorInicial !== null && valorInicial !== '') {
        ta.value = String(valorInicial);
      }
      ta.addEventListener('input', this._notifyChange.bind(this));
      this.el = ta;
      this.inputEl = ta;
    }
  }

  class ControlFecha extends ControlCelda {
    constructor(colDef, valorInicial, ctx) {
      super(colDef, valorInicial, ctx);
      var inp = document.createElement('input');
      inp.type = 'date';
      inp.dataset.col = this.col.clave;
      inp.autocomplete = 'off';
      if (valorInicial !== undefined && valorInicial !== null && valorInicial !== '') {
        inp.value = String(valorInicial);
      }
      inp.addEventListener('change', this._notifyChange.bind(this));
      this.el = inp;
      this.inputEl = inp;
    }
  }

  class ControlHora extends ControlCelda {
    constructor(colDef, valorInicial, ctx) {
      super(colDef, valorInicial, ctx);
      var inp = document.createElement('input');
      inp.type = 'time';
      inp.dataset.col = this.col.clave;
      inp.autocomplete = 'off';
      if (valorInicial !== undefined && valorInicial !== null && valorInicial !== '') {
        inp.value = String(valorInicial);
      }
      inp.addEventListener('change', this._notifyChange.bind(this));
      this.el = inp;
      this.inputEl = inp;
    }
  }

  class ControlSiNo extends ControlCelda {
    constructor(colDef, valorInicial, ctx) {
      super(colDef, valorInicial, ctx);
      var sel = document.createElement('select');
      sel.dataset.col = this.col.clave;
      sel.autocomplete = 'off';
      [['', '—'], ['si', 'Sí'], ['no', 'No']].forEach(function (par) {
        var optEl = document.createElement('option');
        optEl.value = par[0];
        optEl.textContent = par[1];
        sel.appendChild(optEl);
      });
      if (valorInicial !== undefined && valorInicial !== null && valorInicial !== '') {
        sel.value = ValidadorCelda.normalizarSiNo(valorInicial);
      }
      sel.addEventListener('change', this._notifyChange.bind(this));
      this.el = sel;
      this.inputEl = sel;
    }
  }

  class ControlSelect extends ControlCelda {
    constructor(colDef, valorInicial, ctx) {
      super(colDef, valorInicial, ctx);
      var sel = document.createElement('select');
      sel.dataset.col = this.col.clave;
      sel.autocomplete = 'off';
      var optVacia = document.createElement('option');
      optVacia.value = '';
      optVacia.textContent = 'Seleccione…';
      sel.appendChild(optVacia);
      (this.col.opciones || []).forEach(function (op) {
        var optEl = document.createElement('option');
        if (op && typeof op === 'object') {
          optEl.value = (op.valor !== undefined && op.valor !== null)
            ? String(op.valor)
            : String(op.etiqueta || '');
          optEl.textContent = String(
            (op.etiqueta !== undefined && op.etiqueta !== null) ? op.etiqueta : optEl.value
          );
        } else {
          optEl.value = String(op);
          optEl.textContent = String(op);
        }
        sel.appendChild(optEl);
      });
      if (valorInicial !== undefined && valorInicial !== null && valorInicial !== '') {
        sel.value = String(valorInicial);
      }
      sel.addEventListener('change', this._notifyChange.bind(this));
      this.el = sel;
      this.inputEl = sel;
    }
  }

  class ControlComboTexto extends ControlCelda {
    constructor(colDef, valorInicial, ctx) {
      super(colDef, valorInicial, ctx);
      var inp = document.createElement('input');
      inp.type = 'text';
      inp.dataset.col = this.col.clave;
      inp.autocomplete = 'off';
      if (Array.isArray(this.col.opciones) && this.col.opciones.length) {
        var listId = 'dl_' + (this.ctx.campoClave || 'tbl') + '_' + this.col.clave;
        if (!document.getElementById(listId) && this.ctx.hostContainer) {
          var dl = document.createElement('datalist');
          dl.id = listId;
          this.col.opciones.forEach(function (op) {
            var optEl = document.createElement('option');
            optEl.value = (op && typeof op === 'object')
              ? String((op.valor !== undefined && op.valor !== null) ? op.valor : (op.etiqueta || ''))
              : String(op);
            dl.appendChild(optEl);
          });
          this.ctx.hostContainer.appendChild(dl);
        }
        inp.setAttribute('list', listId);
      }
      if (valorInicial !== undefined && valorInicial !== null && valorInicial !== '') {
        inp.value = String(valorInicial);
      }
      inp.addEventListener('input', this._notifyChange.bind(this));
      this.el = inp;
      this.inputEl = inp;
    }
  }

  class ControlNumerico extends ControlCelda {
    constructor(colDef, valorInicial, ctx) {
      super(colDef, valorInicial, ctx);
      this.reglas = ValidadorCelda.limitesDeColumna(this.col, this.ctx.matrizCfg);
      if (this._shouldBuildStandardInput()) {
        this._buildNativeNumericInput(valorInicial);
      }
    }

    _shouldBuildStandardInput() {
      return true;
    }

    _buildNativeNumericInput(valorInicial) {
      var inp = document.createElement('input');
      inp.type = 'number';
      inp.step = this.reglas.soloEntero ? '1' : 'any';
      if (this.reglas.minValor !== null) {
        inp.min = String(this.reglas.minValor);
      } else if (!this.reglas.permitirNegativos) {
        inp.min = '0';
      }
      if (this.reglas.maxValor !== null) {
        inp.max = String(this.reglas.maxValor);
      }
      inp.dataset.col = this.col.clave;
      inp.autocomplete = 'off';
      if (valorInicial !== undefined && valorInicial !== null && valorInicial !== '') {
        inp.value = String(valorInicial);
      }
      inp.addEventListener('input', function () {
        var res = this.validar();
        this.marcarEstado(res);
        this._notifyChange();
      }.bind(this));
      inp.addEventListener('blur', function () {
        var res = this.validar();
        this.marcarEstado(res);
        this._notifyChange();
      }.bind(this));
      this.el = inp;
      this.inputEl = inp;
    }

    validar() {
      var crudo = this.getValue();
      var res = ValidadorCelda.normalizarNumero(crudo, this.reglas);
      if (!res.valido) {
        var etq = this.col.etiqueta || this.col.clave;
        return { valido: false, mensaje: etq + ': ' + res.mensaje, normalizado: res.normalizado };
      }
      return { valido: true, mensaje: '', normalizado: res.normalizado };
    }
  }

  /** Combobox reutilizable: permite elegir sugerencias recientes/referencias O escribir un número a mano. */
  class ControlComboNumerico extends ControlNumerico {
    _shouldBuildStandardInput() {
      return false;
    }

    constructor(colDef, valorInicial, ctx) {
      super(colDef, valorInicial, ctx);
      this.sugerenciasRecientes = Array.isArray(this.ctx.sugerenciasCol)
        ? this.ctx.sugerenciasCol.map(function (v) { return String(v).trim(); }).filter(Boolean)
        : [];
      this.opcionesReferencia = this._extraerOpciones(this.col.opciones || []);
      this._buildCombobox(valorInicial);
    }

    _extraerOpciones(opciones) {
      var list = [];
      opciones.forEach(function (op) {
        var txt = (op && typeof op === 'object')
          ? String((op.valor !== undefined && op.valor !== null) ? op.valor : (op.etiqueta || ''))
          : String(op);
        txt = txt.trim();
        if (txt) list.push(txt);
      });
      return list;
    }

    _buildCombobox(valorInicial) {
      var wrap = document.createElement('div');
      wrap.className = 'combo-num-wrap';

      var inp = document.createElement('input');
      inp.type = 'text';
      inp.className = 'combo-num-input';
      inp.dataset.col = this.col.clave;
      inp.autocomplete = 'off';
      // En móviles: text si admite negativos (algunos teclados numéricos ocultan '-') o decimal si >= 0
      inp.setAttribute('inputmode', this.reglas.permitirNegativos ? 'text' : 'decimal');
      inp.setAttribute('aria-autocomplete', 'list');
      inp.setAttribute('aria-expanded', 'false');
      if (this.reglas.minValor !== null && this.reglas.maxValor !== null) {
        inp.placeholder = this.reglas.minValor + ' a ' + this.reglas.maxValor;
      } else {
        inp.placeholder = 'Escribe o elige…';
      }
      if (valorInicial !== undefined && valorInicial !== null && valorInicial !== '') {
        inp.value = String(valorInicial);
      }

      var toggle = document.createElement('button');
      toggle.type = 'button';
      toggle.className = 'combo-num-toggle';
      toggle.tabIndex = -1;
      toggle.setAttribute('aria-label', 'Mostrar sugerencias recientes y bandas');
      toggle.setAttribute('aria-expanded', 'false');
      toggle.innerHTML = '<i class="fa-solid fa-chevron-down" aria-hidden="true"></i>';

      wrap.appendChild(inp);
      wrap.appendChild(toggle);
      this.el = wrap;
      this.wrapEl = wrap;
      this.inputEl = inp;
      this.toggleBtn = toggle;

      inp.addEventListener('focus', function () {
        this._openMenu(true);
      }.bind(this));

      inp.addEventListener('click', function () {
        if (!PORTAL_COMBO.isOpenFor(this)) {
          this._openMenu(true);
        }
      }.bind(this));

      inp.addEventListener('input', function () {
        var crudo = inp.value.trim();
        if (crudo && ValidadorCelda.esEscrituraParcialNumerica(crudo, this.reglas.permitirNegativos)) {
          this.marcarEstado({ valido: true, mensaje: '' });
        } else {
          var res = this.validar();
          this.marcarEstado(res);
        }
        this._openMenu(false);
        this._notifyChange();
      }.bind(this));

      inp.addEventListener('blur', function () {
        var crudo = inp.value.trim();
        var res = this.validar();
        if (crudo && res.valido && res.normalizado !== undefined && res.normalizado !== crudo) {
          inp.value = res.normalizado;
        }
        this.marcarEstado(res);
        this._notifyChange();
        window.setTimeout(function () {
          if (PORTAL_COMBO.isOpenFor(this) && document.activeElement !== inp) {
            PORTAL_COMBO.close();
          }
        }.bind(this), 120);
      }.bind(this));

      inp.addEventListener('keydown', function (e) {
        if (e.key === 'ArrowDown') {
          e.preventDefault();
          if (!PORTAL_COMBO.isOpenFor(this)) {
            this._openMenu(true);
          }
          PORTAL_COMBO.moveSelection(1);
        } else if (e.key === 'ArrowUp') {
          e.preventDefault();
          if (!PORTAL_COMBO.isOpenFor(this)) {
            this._openMenu(true);
          }
          PORTAL_COMBO.moveSelection(-1);
        } else if (e.key === 'Enter') {
          if (PORTAL_COMBO.isOpenFor(this)) {
            e.preventDefault();
            var activo = PORTAL_COMBO.getActiveValue();
            if (activo !== null) {
              this.selectFromMenu(activo);
            } else {
              PORTAL_COMBO.close();
            }
          }
        } else if (e.key === 'Escape') {
          if (PORTAL_COMBO.isOpenFor(this)) {
            e.preventDefault();
            PORTAL_COMBO.close();
          }
        }
      }.bind(this));

      toggle.addEventListener('mousedown', function (e) {
        e.preventDefault();
        if (PORTAL_COMBO.isOpenFor(this)) {
          PORTAL_COMBO.close();
        } else {
          inp.focus();
          this._openMenu(true);
        }
      }.bind(this));
    }

    _buildSections() {
      var sections = [];
      var vistos = {};
      var recientesUnicos = [];
      this.sugerenciasRecientes.forEach(function (v) {
        var k = v.toLowerCase();
        if (!vistos[k]) {
          vistos[k] = true;
          recientesUnicos.push(v);
        }
      });
      if (recientesUnicos.length) {
        sections.push({ titulo: 'Respuestas recientes', opciones: recientesUnicos });
      }
      var refsUnicas = [];
      this.opcionesReferencia.forEach(function (v) {
        var k = v.toLowerCase();
        if (!vistos[k]) {
          vistos[k] = true;
          refsUnicas.push(v);
        }
      });
      if (refsUnicas.length) {
        sections.push({
          titulo: recientesUnicos.length ? 'Bandas de referencia' : 'Opciones sugeridas',
          opciones: refsUnicas,
        });
      }
      return { sections: sections, vistos: vistos };
    }

    _openMenu(mostrarTodasSiCoincide) {
      var data = this._buildSections();
      var rawVal = this.getValue().trim();
      var filtro = rawVal;
      if (mostrarTodasSiCoincide && rawVal && data.vistos[rawVal.toLowerCase()]) {
        filtro = '';
      }
      var manualHint = '';
      if (rawVal) {
        var check = ValidadorCelda.normalizarNumero(rawVal, this.reglas);
        if (!check.valido && !ValidadorCelda.esEscrituraParcialNumerica(rawVal, this.reglas.permitirNegativos)) {
          manualHint = '⚠ ' + check.mensaje;
        } else if (check.valido && !data.vistos[check.normalizado.toLowerCase()]) {
          manualHint = 'Valor manual válido: ' + check.normalizado;
        }
      }
      PORTAL_COMBO.open(this, data.sections, filtro, manualHint);
    }

    selectFromMenu(valor) {
      this.setValue(valor);
      PORTAL_COMBO.close();
      var res = this.validar();
      this.marcarEstado(res);
      this._notifyChange();
    }

    _setExpanded(flag) {
      var state = flag ? 'true' : 'false';
      if (this.inputEl) this.inputEl.setAttribute('aria-expanded', state);
      if (this.toggleBtn) this.toggleBtn.setAttribute('aria-expanded', state);
    }
  }

  /** Factory OOP de controles por tipo de columna. */
  class RegistroControles {
    static crear(colDef, valorInicial, ctx) {
      if (colDef && colDef.solo_lectura) {
        return new ControlSoloLectura(colDef, valorInicial, ctx);
      }
      var tipo = String((colDef && colDef.tipo) || '').trim().toLowerCase();
      if (tipo === 'si_no') return new ControlSiNo(colDef, valorInicial, ctx);
      if (tipo === 'select' || tipo === 'marca_opciones') return new ControlSelect(colDef, valorInicial, ctx);
      if (tipo === 'textarea') return new ControlTextarea(colDef, valorInicial, ctx);
      if (tipo === 'fecha') return new ControlFecha(colDef, valorInicial, ctx);
      if (tipo === 'hora') return new ControlHora(colDef, valorInicial, ctx);
      if (tipo === 'entero' || tipo === 'numero') {
        var tieneSug = Boolean(colDef.sugerencias_recientes)
          || (Array.isArray(colDef.opciones) && colDef.opciones.length > 0)
          || (ctx && Array.isArray(ctx.sugerenciasCol) && ctx.sugerenciasCol.length > 0);
        if (tieneSug) {
          return new ControlComboNumerico(colDef, valorInicial, ctx);
        }
        return new ControlNumerico(colDef, valorInicial, ctx);
      }
      if (tipo === 'combo') return new ControlComboTexto(colDef, valorInicial, ctx);
      return new ControlTexto(colDef, valorInicial, ctx);
    }
  }

  /** Controlador de una tabla dinámica completa (filas, validaciones y JSON hidden). */
  class TablaDinamica {
    constructor(configScriptEl) {
      var cfg = JSON.parse(configScriptEl.textContent || '{}');
      this.clave = cfg.clave;
      this.columnas = Array.isArray(cfg.columnas) ? cfg.columnas : [];
      this.storedData = cfg.stored_data;
      this.filasFijas = Array.isArray(cfg.filas_fijas) ? cfg.filas_fijas : [];
      this.colFijaClave = cfg.columna_fija || '';
      this.esFijas = this.filasFijas.length > 0;
      this.maxFilas = Number(cfg.max_filas) || 0;
      this.matrizCfg = (cfg.matriz_puntos && typeof cfg.matriz_puntos === 'object') ? cfg.matriz_puntos : null;
      this.sugerencias = (cfg.sugerencias && typeof cfg.sugerencias === 'object') ? cfg.sugerencias : {};

      this.tableEl = document.querySelector('.formato-tabla[data-campo="' + this.clave + '"]');
      this.tbodyEl = this.tableEl ? this.tableEl.querySelector('.tabla-body') : null;
      this.containerEl = this.tableEl ? this.tableEl.closest('.formato-tabla-container') : null;
      this.addBtnEl = document.querySelector('.tabla-add-btn[data-campo="' + this.clave + '"]');
      this.sortBtnEl = document.querySelector('.tabla-sort-btn[data-campo="' + this.clave + '"]');
      this.hiddenEl = document.querySelector('.tabla-json[data-campo="' + this.clave + '"]');
      this.errorsEl = document.querySelector('.formato-tabla-errors[data-campo="' + this.clave + '"]');

      this.filas = []; // [{ tr, controles: ControlCelda[] }]
    }

    init() {
      if (!this.tableEl || !this.tbodyEl) return false;
      if (this.tableEl.dataset.pdInitialized === '1') return false;
      this.tableEl.dataset.pdInitialized = '1';

      if (this.esFijas && this.addBtnEl) {
        this.addBtnEl.style.display = 'none';
      }

      if (this.addBtnEl && this.addBtnEl.dataset.pdBound !== '1') {
        this.addBtnEl.dataset.pdBound = '1';
        this.addBtnEl.addEventListener('click', this.addRowDesdeBoton.bind(this));
      }
      if (this.sortBtnEl && this.sortBtnEl.dataset.pdBound !== '1') {
        this.sortBtnEl.dataset.pdBound = '1';
        this.sortBtnEl.addEventListener('click', this.ordenarPorDia.bind(this));
      }

      global.addTablaRow = global.addTablaRow || {};
      global.addTablaRow[this.clave] = this.addRowDesdeBoton.bind(this);

      if (this.esFijas) {
        var baseArr = Array.isArray(this.storedData) ? this.storedData : [];
        this.filasFijas.forEach(function (etq, idx) {
          var rowData = (baseArr[idx] && typeof baseArr[idx] === 'object')
            ? Object.assign({}, baseArr[idx])
            : {};
          if (this.colFijaClave) rowData[this.colFijaClave] = etq;
          this.addRow(rowData);
        }.bind(this));
      } else if (Array.isArray(this.storedData) && this.storedData.length > 0) {
        this.storedData.forEach(function (row) { this.addRow(row); }.bind(this));
      } else {
        this.addRow(null);
      }

      this.syncAddButton();
      return true;
    }

    addRow(data) {
      if (!data && this.esFijas && this.filas.length >= this.filasFijas.length) return;
      if (this.maxFilas && this.tbodyEl.children.length >= this.maxFilas) return;

      var tr = document.createElement('tr');
      var numTd = document.createElement('td');
      numTd.className = 'row-num';
      tr.appendChild(numTd);

      var controlesFila = [];
      var filaObj = { tr: tr, controles: controlesFila };

      this.columnas.forEach(function (col) {
        var td = document.createElement('td');
        var valInicial = (data && data[col.clave] !== undefined) ? data[col.clave] : '';
        var ctrl = RegistroControles.crear(col, valInicial, {
          campoClave: this.clave,
          matrizCfg: this.matrizCfg,
          sugerenciasCol: this.sugerencias[col.clave] || [],
          hostContainer: this.containerEl || this.tableEl.parentNode,
          onChange: function () {
            if (this.errorsEl && !this.errorsEl.hidden) {
              this.validar({ mostrarErrores: true });
            } else if (this.matrizCfg) {
              this._validarDiasDuplicadosMatriz();
            }
          }.bind(this),
        });
        ctrl.attachTd(td);
        td.appendChild(ctrl.render());
        tr.appendChild(td);
        controlesFila.push(ctrl);
      }.bind(this));

      var rmTd = document.createElement('td');
      if (!this.esFijas) {
        var rmBtn = document.createElement('button');
        rmBtn.type = 'button';
        rmBtn.className = 'btn-remove-row';
        rmBtn.setAttribute('aria-label', 'Eliminar fila');
        rmBtn.innerHTML = '&times;';
        rmBtn.addEventListener('click', function () {
          tr.remove();
          this.filas = this.filas.filter(function (f) { return f !== filaObj; });
          this.renumberRows();
          this.syncAddButton();
          if (this.errorsEl && !this.errorsEl.hidden) {
            this.validar({ mostrarErrores: true });
          } else if (this.matrizCfg) {
            this._validarDiasDuplicadosMatriz();
          }
        }.bind(this));
        rmTd.appendChild(rmBtn);
      }
      tr.appendChild(rmTd);

      this.tbodyEl.appendChild(tr);
      this.filas.push(filaObj);
      this.renumberRows();
      this.syncAddButton();
      return filaObj;
    }

    siguienteDiaDisponible() {
      if (!this.matrizCfg) return '';
      var claveDia = this.matrizCfg.clave_dia || 'dia';
      var diasMax = Math.max(1, Number(this.matrizCfg.dias_max) || 31);
      var usados = {};
      var maxDia = 0;
      var hayAlguno = false;

      this.filas.forEach(function (filaObj) {
        var cDia = this._controlPorClave(filaObj, claveDia);
        if (!cDia) return;
        var num = Number(cDia.getValue().trim().replace(',', '.'));
        if (Number.isInteger(num) && num >= 1 && num <= diasMax) {
          usados[num] = true;
          if (num > maxDia) maxDia = num;
          hayAlguno = true;
        }
      }.bind(this));

      if (!hayAlguno) return '';
      if (maxDia + 1 <= diasMax) return String(maxDia + 1);
      for (var d = 1; d <= diasMax; d++) {
        if (!usados[d]) return String(d);
      }
      return '';
    }

    addRowDesdeBoton() {
      var data = null;
      var enfocarBanda = false;
      if (this.matrizCfg) {
        var sigDia = this.siguienteDiaDisponible();
        if (sigDia) {
          data = {};
          data[this.matrizCfg.clave_dia || 'dia'] = sigDia;
          enfocarBanda = true;
        }
      }
      var filaNueva = this.addRow(data);
      if (!filaNueva) return;
      var claveFoco = enfocarBanda ? (this.matrizCfg.clave_banda || 'banda') : '';
      var ctrlFoco = (claveFoco ? this._controlPorClave(filaNueva, claveFoco) : null)
        || filaNueva.controles[0];
      if (ctrlFoco) ctrlFoco.focus();
    }

    ordenarPorDia() {
      if (!this.matrizCfg || this.filas.length < 2) return;
      PORTAL_COMBO.close();
      var claveDia = this.matrizCfg.clave_dia || 'dia';
      var diasMax = Math.max(1, Number(this.matrizCfg.dias_max) || 31);

      var conIndice = this.filas.map(function (filaObj, idx) {
        var cDia = this._controlPorClave(filaObj, claveDia);
        var raw = cDia ? cDia.getValue().trim().replace(',', '.') : '';
        var num = raw !== '' ? Number(raw) : NaN;
        var claveOrden = (Number.isInteger(num) && num >= 1 && num <= diasMax)
          ? num
          : (diasMax + 1);
        return { filaObj: filaObj, orden: claveOrden, idx: idx };
      }.bind(this));

      conIndice.sort(function (a, b) {
        if (a.orden !== b.orden) return a.orden - b.orden;
        return a.idx - b.idx;
      });

      this.filas = conIndice.map(function (item) {
        this.tbodyEl.appendChild(item.filaObj.tr);
        return item.filaObj;
      }.bind(this));

      this.renumberRows();
      if (this.errorsEl && !this.errorsEl.hidden) {
        this.validar({ mostrarErrores: true });
      } else {
        this._validarDiasDuplicadosMatriz();
      }
    }

    renumberRows() {
      if (!this.tbodyEl) return;
      this.tbodyEl.querySelectorAll('tr').forEach(function (row, i) {
        var num = row.querySelector('.row-num');
        if (num) num.textContent = i + 1;
      });
    }

    syncAddButton() {
      if (this.addBtnEl && !this.esFijas && this.maxFilas) {
        this.addBtnEl.disabled = this.tbodyEl.children.length >= this.maxFilas;
      }
      if (this.sortBtnEl) {
        this.sortBtnEl.disabled = this.filas.length < 2;
      }
    }

    serializar() {
      var result = [];
      this.filas.forEach(function (filaObj) {
        var obj = {};
        filaObj.controles.forEach(function (ctrl) {
          var key = ctrl.col && ctrl.col.clave;
          if (!key) return;
          var val = ctrl.getValue();
          obj[key] = val;
        });
        var hasValues = this.esFijas || Object.values(obj).some(function (v) { return String(v).trim(); });
        if (hasValues) result.push(obj);
      }.bind(this));
      if (this.hiddenEl) {
        this.hiddenEl.value = JSON.stringify(result);
      }
      return result;
    }

    _controlPorClave(filaObj, clave) {
      for (var i = 0; i < filaObj.controles.length; i++) {
        if (filaObj.controles[i].col && filaObj.controles[i].col.clave === clave) {
          return filaObj.controles[i];
        }
      }
      return null;
    }

    _validarDiasDuplicadosMatriz() {
      if (!this.matrizCfg) return [];
      var claveDia = this.matrizCfg.clave_dia || 'dia';
      var vistos = {};
      var errores = [];
      this.filas.forEach(function (filaObj, idx) {
        var ctrlDia = this._controlPorClave(filaObj, claveDia);
        if (!ctrlDia) return;
        var resDia = ctrlDia.validar();
        if (!resDia.valido) {
          ctrlDia.marcarEstado(resDia);
          return;
        }
        var txt = ctrlDia.getValue().trim();
        if (!txt) {
          ctrlDia.marcarEstado({ valido: true, mensaje: '' });
          return;
        }
        var numDia = Number(txt.replace(',', '.'));
        if (vistos[numDia]) {
          var msg = 'Fila ' + (idx + 1) + ': el día ' + numDia + ' está repetido.';
          ctrlDia.marcarEstado({ valido: false, mensaje: msg });
          errores.push({ mensaje: msg, control: ctrlDia });
        } else {
          vistos[numDia] = true;
          ctrlDia.marcarEstado({ valido: true, mensaje: '' });
        }
      }.bind(this));
      return errores;
    }

    validar(opts) {
      var mostrarErrores = !opts || opts.mostrarErrores !== false;
      var errores = [];
      var primerInvalido = null;
      var claveDia = this.matrizCfg ? (this.matrizCfg.clave_dia || 'dia') : '';
      var claveBanda = this.matrizCfg ? (this.matrizCfg.clave_banda || 'banda') : '';
      var diasVistos = {};

      this.filas.forEach(function (filaObj, idx) {
        var numFila = idx + 1;
        var filaTieneAlgo = filaObj.controles.some(function (c) {
          return !c.col.solo_lectura && c.getValue().trim() !== '';
        });

        filaObj.controles.forEach(function (ctrl) {
          var res = ctrl.validar();
          if (!res.valido) {
            ctrl.marcarEstado(res);
            errores.push('Fila ' + numFila + ' (' + res.mensaje + ')');
            if (!primerInvalido) primerInvalido = ctrl;
          } else {
            ctrl.marcarEstado({ valido: true, mensaje: '' });
          }
        });

        if (this.matrizCfg && filaTieneAlgo) {
          var cDia = this._controlPorClave(filaObj, claveDia);
          var cBanda = this._controlPorClave(filaObj, claveBanda);
          var vDia = cDia ? cDia.getValue().trim() : '';
          var vBanda = cBanda ? cBanda.getValue().trim() : '';

          if ((vDia !== '') !== (vBanda !== '')) {
            var ctrlFaltante = vDia === '' ? cDia : cBanda;
            var msgPar = 'Debe completar día y valor.';
            if (ctrlFaltante) {
              ctrlFaltante.marcarEstado({ valido: false, mensaje: msgPar });
              if (!primerInvalido) primerInvalido = ctrlFaltante;
            }
            errores.push('Fila ' + numFila + ': ' + msgPar);
          }

          if (cDia && vDia !== '' && cDia.validar().valido) {
            var diaNum = Number(vDia.replace(',', '.'));
            if (diasVistos[diaNum]) {
              var msgDup = 'El día ' + diaNum + ' está repetido.';
              cDia.marcarEstado({ valido: false, mensaje: msgDup });
              errores.push('Fila ' + numFila + ': ' + msgDup);
              if (!primerInvalido) primerInvalido = cDia;
            } else {
              diasVistos[diaNum] = true;
            }
          }
        }
      }.bind(this));

      if (mostrarErrores) {
        this._renderErrores(errores);
      }

      return {
        valido: errores.length === 0,
        errores: errores,
        primerInvalido: primerInvalido,
      };
    }

    _renderErrores(errores) {
      if (!this.errorsEl) return;
      if (!errores.length) {
        this.errorsEl.hidden = true;
        this.errorsEl.innerHTML = '';
        return;
      }
      var maxMostrar = errores.slice(0, 4);
      var ul = document.createElement('ul');
      maxMostrar.forEach(function (err) {
        var li = document.createElement('li');
        li.textContent = err;
        ul.appendChild(li);
      });
      if (errores.length > maxMostrar.length) {
        var extra = document.createElement('li');
        extra.textContent = '…y ' + (errores.length - maxMostrar.length) + ' error(es) más.';
        ul.appendChild(extra);
      }
      this.errorsEl.innerHTML = '';
      this.errorsEl.appendChild(ul);
      this.errorsEl.hidden = false;
    }

    estaActivaParaSubmit(form) {
      if (!this.tableEl || !form.contains(this.tableEl)) return false;
      if (this.tableEl.closest('fieldset:disabled')) return false;
      return true;
    }
  }

  /** Coordinador global de tablas dinámicas y validación previa al submit. */
  class ValidadorFormularioDinamico {
    constructor() {
      this.tablas = [];
    }

    init() {
      document.querySelectorAll('script.formato-tabla-config').forEach(function (scriptEl) {
        var clave = scriptEl.dataset.campo;
        if (!clave) return;
        var tabla = new TablaDinamica(scriptEl);
        if (tabla.init()) {
          this.tablas.push(tabla);
          this._bindForm(tabla);
        }
      }.bind(this));
    }

    _bindForm(tabla) {
      if (!tabla.tbodyEl) return;
      var form = tabla.tbodyEl.closest('form');
      if (!form || form.dataset.pdSubmitBound === '1') return;
      form.dataset.pdSubmitBound = '1';

      form.addEventListener('submit', function (e) {
        PORTAL_COMBO.close();
        var primerInvalido = null;
        var hayErrores = false;

        this.tablas.forEach(function (t) {
          if (!t.estaActivaParaSubmit(form)) return;
          t.serializar();
          var res = t.validar({ mostrarErrores: true });
          if (!res.valido) {
            hayErrores = true;
            if (!primerInvalido && res.primerInvalido) {
              primerInvalido = res.primerInvalido;
            }
          }
        });

        if (hayErrores) {
          e.preventDefault();
          if (primerInvalido) {
            if (primerInvalido.el && typeof primerInvalido.el.scrollIntoView === 'function') {
              primerInvalido.el.scrollIntoView({ behavior: 'smooth', block: 'center' });
            }
            primerInvalido.focus();
          }
        }
      }.bind(this));
    }
  }

  var manager = global.PolidocFormatoDinamico || {
    ValidadorCelda: ValidadorCelda,
    ControlCelda: ControlCelda,
    ControlNumerico: ControlNumerico,
    ControlComboNumerico: ControlComboNumerico,
    RegistroControles: RegistroControles,
    TablaDinamica: TablaDinamica,
    _manager: new ValidadorFormularioDinamico(),
    init: function () {
      this._manager.init();
    },
  };

  global.PolidocFormatoDinamico = manager;

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function () {
      manager.init();
    });
  } else {
    manager.init();
  }
})(window);
