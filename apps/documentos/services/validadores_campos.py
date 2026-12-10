"""Motor orientado a objetos para validación de campos dinámicos y sugerencias.

Centraliza la validación de campos escalares y celdas de tabla de ``Formato``
siguiendo principios SOLID:

* Cada tipo de campo/columna implementa ``ValidadorCampo`` con una interfaz
  uniforme (``normalizar``, ``validar_valor``).
* ``RegistroValidadores`` desacopla el despacho por tipo (Open/Closed).
* ``ReglaMatrizPuntos`` encapsula las reglas específicas de cuadrículas
  ``día × banda`` (unicidad de días, rango numérico y compatibilidad con
  etiquetas históricas de banda).
* ``sugerencias_recientes_formato`` extrae valores recientes únicamente de los
  registros visibles para el usuario autenticado.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
import json
import math
import re
from typing import Any, Iterable, Sequence


_SI_VALORES = frozenset({'si', 'sí', 's', '1', 'true', 'x'})
_NO_VALORES = frozenset({'no', 'n', '0', 'false'})
_MODOS_EXCEL_MATRIZ = frozenset({'punto', 'valor'})
_PATRON_NUMERO_BANDA = re.compile(r'-?\d+(?:[.,]\d+)?')
_PATRON_NUMERO_ESTRICTO = re.compile(r'^[+-]?\d+(?:[.,]\d+)?$')


def es_valor_vacio(valor: Any) -> bool:
    """True para None, '', [] o cadena en blanco; False para 0 o False."""
    if valor is None or valor == '' or valor == []:
        return True
    if isinstance(valor, str) and not valor.strip():
        return True
    return False


def extraer_numero_banda(texto: Any) -> Decimal | None:
    """Extrae el número principal de una etiqueta de banda o lectura numérica.

    Ejemplos: ``'40'`` -> ``Decimal('40')``, ``'(-20°C)'`` -> ``Decimal('-20')``,
    ``'12°'`` -> ``Decimal('12')``, ``'-18.5'`` -> ``Decimal('-18.5')``.
    """
    if isinstance(texto, bool):
        return None
    if isinstance(texto, (int, Decimal)):
        try:
            dec = Decimal(texto)
        except (InvalidOperation, ValueError):
            return None
        return dec if dec.is_finite() else None
    if isinstance(texto, float):
        if not math.isfinite(texto):
            return None
        return Decimal(str(texto))

    crudo = str(texto or '').strip()
    if not crudo:
        return None
    match = _PATRON_NUMERO_BANDA.search(crudo)
    if not match:
        return None
    token = match.group(0).replace(',', '.')
    try:
        dec = Decimal(token)
    except (InvalidOperation, ValueError):
        return None
    return dec if dec.is_finite() else None


def _decimal_a_primitivo(numero: Decimal) -> int | float:
    """Convierte ``Decimal`` finito a ``int`` (si es exacto entero) o ``float``."""
    if numero == numero.to_integral_value():
        return int(numero)
    return float(numero)


def rango_numerico_de_bandas(
    bandas: Iterable[Any],
) -> tuple[int | float | None, int | float | None, bool]:
    """Deriva ``(min_valor, max_valor, permitir_negativos)`` de una lista de bandas."""
    valores: list[Decimal] = []
    for banda in (bandas or ()):
        num = extraer_numero_banda(banda)
        if num is not None:
            valores.append(num)
    if not valores:
        return None, None, False
    minimo = min(valores)
    maximo = max(valores)
    return (
        _decimal_a_primitivo(minimo),
        _decimal_a_primitivo(maximo),
        minimo < 0,
    )


def resolver_modo_excel_matriz(valor: Any) -> str:
    """Normaliza el modo de exportación en ``matriz_puntos`` (``'punto'`` o ``'valor'``)."""
    txt = str(valor or '').strip().lower()
    return 'valor' if txt == 'valor' else 'punto'


def _formatear_limite(limite: Decimal) -> str:
    """Formatea un ``Decimal`` sin ceros decimales innecesarios para mensajes."""
    if limite == limite.to_integral_value():
        return str(int(limite))
    return format(limite.normalize(), 'f')


def _a_decimal_opcional(valor: Any) -> Decimal | None:
    if valor is None or valor == '' or isinstance(valor, bool):
        return None
    try:
        dec = Decimal(str(valor).strip().replace(',', '.'))
    except (InvalidOperation, ValueError):
        return None
    return dec if dec.is_finite() else None


def normalizar_si_no(bruto: Any) -> str | None:
    """Normaliza un valor sí/no a ``'si'`` o ``'no'`` (o ``None`` si es inválido)."""
    if isinstance(bruto, bool):
        return 'si' if bruto else 'no'
    low = str(bruto or '').strip().lower()
    if low in _SI_VALORES:
        return 'si'
    if low in _NO_VALORES:
        return 'no'
    return None


def normalizar_fecha_str(bruto: Any) -> str | None:
    """Valida YYYY-MM-DD o DD/MM/YYYY y normaliza a ``YYYY-MM-DD``."""
    txt = str(bruto or '').strip()
    for fmt in ('%Y-%m-%d', '%d/%m/%Y'):
        try:
            return datetime.strptime(txt, fmt).strftime('%Y-%m-%d')
        except ValueError:
            continue
    return None


def normalizar_hora_str(bruto: Any) -> str | None:
    """Valida HH:MM o HH:MM:SS (24h) y normaliza a ``HH:MM``."""
    txt = str(bruto or '').strip()
    for fmt in ('%H:%M', '%H:%M:%S'):
        try:
            return datetime.strptime(txt, fmt).strftime('%H:%M')
        except ValueError:
            continue
    return None


def valores_opciones_definicion(definicion: dict | Any) -> list[str]:
    """Lista ordenada de valores válidos declarados en ``opciones`` o ``celdas_marca``."""
    if isinstance(definicion, dict):
        opciones = definicion.get('opciones') or []
        celdas_marca = definicion.get('celdas_marca') or {}
    else:
        opciones = getattr(definicion, 'opciones', None) or []
        celdas_marca = {}

    validos: list[str] = []
    vistos: set[str] = set()
    for opt in opciones:
        if isinstance(opt, dict):
            if 'valor' in opt and opt['valor'] is not None:
                raw = opt['valor']
            else:
                raw = opt.get('etiqueta', opt.get('label', ''))
        else:
            raw = opt
        txt = str(raw).strip()
        if txt and txt not in vistos:
            vistos.add(txt)
            validos.append(txt)

    for clave in celdas_marca:
        txt = str(clave).strip()
        if txt and txt not in vistos:
            vistos.add(txt)
            validos.append(txt)
    return validos


@dataclass(frozen=True)
class ContextoValidacion:
    """Contexto descriptivo del dato validado (escalar o celda de tabla)."""

    etiqueta: str
    fila: int | None = None
    es_columna: bool = False

    def prefijo(self) -> str:
        if self.fila is not None:
            return f'"{self.etiqueta}" (fila {self.fila})'
        return f'El campo "{self.etiqueta}"'


class ValidadorCampo(ABC):
    """Clase base para validadores de campos dinámicos y columnas de tabla."""

    @abstractmethod
    def validar_valor(
        self,
        valor: Any,
        definicion: dict[str, Any],
        ctx: ContextoValidacion,
    ) -> tuple[Any, list[str]]:
        """Valida y normaliza un valor no vacío, devolviendo ``(valor, errores)``."""


class ValidadorTexto(ValidadorCampo):
    """Valida campos de texto libre (`texto`, `textarea`, `combo`)."""

    def validar_valor(
        self,
        valor: Any,
        definicion: dict[str, Any],
        ctx: ContextoValidacion,
    ) -> tuple[Any, list[str]]:
        if isinstance(valor, str):
            return valor.strip(), []
        return str(valor).strip(), []


class ValidadorNumerico(ValidadorCampo):
    """Validador estricto para valores ``entero`` o ``numero`` (con rangos y signo)."""

    def __init__(self, *, solo_entero: bool = False) -> None:
        self.solo_entero = solo_entero

    def _limites(
        self,
        definicion: dict[str, Any],
    ) -> tuple[Decimal | None, Decimal | None, bool, dict[str, str]]:
        min_val = _a_decimal_opcional(definicion.get('min_valor'))
        max_val = _a_decimal_opcional(definicion.get('max_valor'))
        permitir_neg = bool(definicion.get('permitir_negativos')) or (
            min_val is not None and min_val < 0
        )
        etiquetas_map: dict[str, str] = {}
        for etq in (definicion.get('etiquetas_permitidas') or ()):
            txt = str(etq).strip()
            if txt:
                etiquetas_map[txt.lower()] = txt
        return min_val, max_val, permitir_neg, etiquetas_map

    def _parsear_estricto(
        self,
        bruto: Any,
        etiquetas_map: dict[str, str],
    ) -> tuple[Decimal | None, str | None]:
        """Retorna ``(Decimal, etiqueta_original_o_None)`` o ``(None, None)``."""
        if isinstance(bruto, bool):
            return None, None
        if isinstance(bruto, (int, Decimal)):
            try:
                dec = Decimal(bruto)
            except (InvalidOperation, ValueError):
                return None, None
            return (dec, None) if dec.is_finite() else (None, None)
        if isinstance(bruto, float):
            if not math.isfinite(bruto):
                return None, None
            return Decimal(str(bruto)), None

        texto = str(bruto or '').strip()
        if not texto:
            return None, None

        # Compatibilidad con etiquetas históricas de banda (ej. '(-20°C)', '4°')
        etq_original = etiquetas_map.get(texto.lower())
        if etq_original is not None:
            num_etq = extraer_numero_banda(etq_original)
            if num_etq is not None:
                return num_etq, etq_original

        if not _PATRON_NUMERO_ESTRICTO.match(texto):
            return None, None
        try:
            dec = Decimal(texto.replace(',', '.'))
        except (InvalidOperation, ValueError):
            return None, None
        if not dec.is_finite():
            return None, None
        return dec, None

    def validar_valor(
        self,
        valor: Any,
        definicion: dict[str, Any],
        ctx: ContextoValidacion,
    ) -> tuple[Any, list[str]]:
        min_val, max_val, permitir_neg, etiquetas_map = self._limites(definicion)
        numero, etiqueta_matched = self._parsear_estricto(valor, etiquetas_map)
        texto_bruto = str(valor).strip()

        if numero is None:
            return valor, [self._mensaje_tipo(ctx, permitir_neg, texto_bruto)]

        if self.solo_entero and numero != numero.to_integral_value():
            return valor, [self._mensaje_tipo(ctx, permitir_neg, texto_bruto)]

        if not permitir_neg and numero < 0:
            return valor, [self._mensaje_tipo(ctx, False, texto_bruto)]

        if min_val is not None and max_val is not None:
            if numero < min_val or numero > max_val:
                return valor, [
                    f'{ctx.prefijo()}: el valor "{texto_bruto}" debe estar entre '
                    f'{_formatear_limite(min_val)} y {_formatear_limite(max_val)}.',
                ]
        elif min_val is not None and numero < min_val:
            return valor, [
                f'{ctx.prefijo()}: el valor "{texto_bruto}" debe ser mayor o igual a '
                f'{_formatear_limite(min_val)}.',
            ]
        elif max_val is not None and numero > max_val:
            return valor, [
                f'{ctx.prefijo()}: el valor "{texto_bruto}" debe ser menor o igual a '
                f'{_formatear_limite(max_val)}.',
            ]

        if etiqueta_matched is not None:
            return etiqueta_matched, []

        if self.solo_entero or numero == numero.to_integral_value():
            return int(numero), []
        return float(numero), []

    def _mensaje_tipo(
        self,
        ctx: ContextoValidacion,
        permitir_neg: bool,
        texto_bruto: str,
    ) -> str:
        if permitir_neg:
            esperado = 'un número entero' if self.solo_entero else 'un número válido'
        else:
            esperado = (
                'un número entero mayor o igual a 0'
                if self.solo_entero
                else 'un número mayor o igual a 0'
            )
        if ctx.es_columna:
            return f'{ctx.prefijo()} debe ser {esperado} (recibido "{texto_bruto}").'
        return f'{ctx.prefijo()} debe ser {esperado}.'


class ValidadorFecha(ValidadorCampo):
    """Valida fechas en formato ``YYYY-MM-DD`` o ``DD/MM/YYYY``."""

    def validar_valor(
        self,
        valor: Any,
        definicion: dict[str, Any],
        ctx: ContextoValidacion,
    ) -> tuple[Any, list[str]]:
        norm = normalizar_fecha_str(valor)
        if norm is None:
            if ctx.es_columna:
                return valor, [f'{ctx.prefijo()} debe ser una fecha válida.']
            return valor, [f'{ctx.prefijo()} debe tener una fecha válida.']
        return norm, []


class ValidadorHora(ValidadorCampo):
    """Valida horas 24h en formato ``HH:MM`` o ``HH:MM:SS``."""

    def validar_valor(
        self,
        valor: Any,
        definicion: dict[str, Any],
        ctx: ContextoValidacion,
    ) -> tuple[Any, list[str]]:
        norm = normalizar_hora_str(valor)
        if norm is None:
            return valor, [f'{ctx.prefijo()} debe ser una hora válida (HH:MM).']
        return norm, []


class ValidadorSiNo(ValidadorCampo):
    """Valida respuestas dicotómicas Sí/No."""

    def validar_valor(
        self,
        valor: Any,
        definicion: dict[str, Any],
        ctx: ContextoValidacion,
    ) -> tuple[Any, list[str]]:
        norm = normalizar_si_no(valor)
        if norm is None:
            return valor, [f'{ctx.prefijo()} debe ser Sí o No.']
        return norm, []


class ValidadorOpciones(ValidadorCampo):
    """Valida selección única contra ``opciones`` / ``celdas_marca``."""

    def validar_valor(
        self,
        valor: Any,
        definicion: dict[str, Any],
        ctx: ContextoValidacion,
    ) -> tuple[Any, list[str]]:
        validos = valores_opciones_definicion(definicion)
        if not validos:
            return valor, []

        texto = str(valor).strip()
        if texto in validos:
            return texto, []

        if ctx.es_columna:
            por_lower = {v.lower(): v for v in validos}
            match = por_lower.get(texto.lower())
            if match is not None:
                return match, []
            return valor, [
                f'{ctx.prefijo()}: el valor "{texto}" no es válido. '
                f'Opciones: {", ".join(validos)}.',
            ]

        return valor, [
            f'El valor "{texto}" no es válido para "{ctx.etiqueta}". '
            f'Opciones: {", ".join(validos)}',
        ]


class ValidadorCheckboxGrupo(ValidadorCampo):
    """Valida selección múltiple de opciones."""

    def validar_valor(
        self,
        valor: Any,
        definicion: dict[str, Any],
        ctx: ContextoValidacion,
    ) -> tuple[Any, list[str]]:
        lista = valor if isinstance(valor, list) else ([valor] if not es_valor_vacio(valor) else [])
        limpia = [str(v).strip() for v in lista if not es_valor_vacio(v)]
        validos = set(valores_opciones_definicion(definicion))
        if validos:
            invalidos = [v for v in limpia if v not in validos]
            if invalidos:
                return limpia, [
                    f'{ctx.prefijo()}: opciones no válidas ({", ".join(invalidos)}).',
                ]
        return limpia, []


class ReglaMatrizPuntos:
    """Reglas específicas de validación para tablas tipo ``matriz_puntos``."""

    def __init__(self, config_tabla: dict[str, Any], campo_etiqueta: str) -> None:
        self.config_tabla = config_tabla or {}
        self.matriz_cfg = self.config_tabla.get('matriz_puntos') or {}
        self.campo_etiqueta = campo_etiqueta
        self.clave_dia = self.matriz_cfg.get('clave_dia', 'dia')
        self.clave_banda = self.matriz_cfg.get('clave_banda', 'banda')
        try:
            self.dias_max = max(1, int(self.matriz_cfg.get('dias_max', 31)))
        except (TypeError, ValueError):
            self.dias_max = 31
        self.mapa_filas: dict[str, Any] = self.matriz_cfg.get('mapa_filas') or {}
        self.dias_vistos: set[int] = set()

    def enriquecer_definicion_banda(self, col_def: dict[str, Any]) -> dict[str, Any]:
        """Adjunta etiquetas heredadas y rango derivado si la banda es numérica."""
        tipo = str(col_def.get('tipo') or '').strip().lower()
        if tipo not in ('numero', 'entero'):
            return col_def
        copia = dict(col_def)
        if self.mapa_filas:
            copia.setdefault('etiquetas_permitidas', list(self.mapa_filas.keys()))
            if copia.get('min_valor') is None or copia.get('max_valor') is None:
                min_b, max_b, neg_b = rango_numerico_de_bandas(self.mapa_filas.keys())
                if copia.get('min_valor') is None and min_b is not None:
                    copia['min_valor'] = min_b
                if copia.get('max_valor') is None and max_b is not None:
                    copia['max_valor'] = max_b
                if not copia.get('permitir_negativos') and neg_b:
                    copia['permitir_negativos'] = True
        return copia

    def validar_fila(
        self,
        limpia: dict[str, Any],
        numero: int,
        columnas: dict[str, dict[str, Any]],
    ) -> list[str]:
        errores: list[str] = []
        val_dia = limpia.get(self.clave_dia, '')
        val_banda = limpia.get(self.clave_banda, '')
        if (val_dia != '') != (val_banda != ''):
            errores.append(
                f'"{self.campo_etiqueta}" (fila {numero}): debe seleccionar día y valor.',
            )

        if val_dia != '':
            try:
                d_flt = float(str(val_dia).replace(',', '.'))
            except (TypeError, ValueError):
                d_flt = None
            if (
                d_flt is None
                or not math.isfinite(d_flt)
                or not d_flt.is_integer()
                or not (1 <= int(d_flt) <= self.dias_max)
            ):
                errores.append(
                    f'"{self.campo_etiqueta}" (fila {numero}): el día debe estar '
                    f'entre 1 y {self.dias_max}.',
                )
            else:
                dia_int = int(d_flt)
                limpia[self.clave_dia] = dia_int
                if dia_int in self.dias_vistos:
                    errores.append(
                        f'"{self.campo_etiqueta}" (fila {numero}): el día {dia_int} está repetido.',
                    )
                else:
                    self.dias_vistos.add(dia_int)

        col_banda = columnas.get(self.clave_banda) or {}
        tipo_banda = str(col_banda.get('tipo') or 'select').strip().lower()
        if (
            val_banda != ''
            and tipo_banda not in ('numero', 'entero')
            and self.mapa_filas
        ):
            bandas_validas = {str(k).strip().lower() for k in self.mapa_filas}
            if str(val_banda).strip().lower() not in bandas_validas:
                errores.append(
                    f'"{self.campo_etiqueta}" (fila {numero}): el valor "{val_banda}" '
                    f'no corresponde a la cuadrícula.',
                )
        return errores


class ValidadorTabla(ValidadorCampo):
    """Valida tablas dinámicas delegando cada columna a ``RegistroValidadores``."""

    def __init__(self, registro: 'RegistroValidadores') -> None:
        self.registro = registro

    def validar_valor(
        self,
        valor: Any,
        definicion: dict[str, Any],
        ctx: ContextoValidacion,
    ) -> tuple[list[dict[str, Any]], list[str]]:
        errores: list[str] = []
        if valor in (None, ''):
            return [], errores
        if not isinstance(valor, list):
            return [], [f'El campo "{ctx.etiqueta}" tiene un formato de tabla inválido.']

        config = definicion.get('config_tabla') or {}
        filas_fijas = config.get('filas_fijas') or []
        max_filas = config.get('max_filas') or (len(filas_fijas) if filas_fijas else None)

        if filas_fijas and valor and len(valor) != len(filas_fijas):
            errores.append(
                f'"{ctx.etiqueta}" debe contener exactamente {len(filas_fijas)} fila(s) fijas.',
            )
        elif max_filas and len(valor) > max_filas:
            errores.append(
                f'"{ctx.etiqueta}" admite como máximo {max_filas} fila(s); '
                f'se recibieron {len(valor)}.',
            )

        matriz_cfg = config.get('matriz_puntos') or {}
        regla_matriz = ReglaMatrizPuntos(config, ctx.etiqueta) if matriz_cfg else None
        col_fija = str(config.get('columna_fija') or '').strip()
        columnas = {
            col.get('clave'): col
            for col in (config.get('columnas') or [])
            if isinstance(col, dict) and col.get('clave')
        }

        normalizadas: list[dict[str, Any]] = []
        for numero, fila in enumerate(valor, start=1):
            if not isinstance(fila, dict):
                errores.append(f'"{ctx.etiqueta}" fila {numero}: formato inválido.')
                continue
            limpia: dict[str, Any] = {
                clave: (
                    'si' if dato is True
                    else ('no' if dato is False else (str(dato).strip() if dato is not None else ''))
                )
                for clave, dato in fila.items()
            }
            if filas_fijas and col_fija and numero <= len(filas_fijas):
                limpia[col_fija] = str(filas_fijas[numero - 1])

            if regla_matriz is not None:
                errores.extend(regla_matriz.validar_fila(limpia, numero, columnas))

            for clave, col in columnas.items():
                bruto = limpia.get(clave, '')
                if bruto == '':
                    continue
                # En matriz_puntos el día ya fue validado y normalizado por ReglaMatrizPuntos
                if regla_matriz is not None and clave == regla_matriz.clave_dia:
                    continue
                col_ef = (
                    regla_matriz.enriquecer_definicion_banda(col)
                    if regla_matriz is not None and clave == regla_matriz.clave_banda
                    else col
                )

                etiqueta_col = col_ef.get('etiqueta') or clave
                validador = self.registro.obtener(col_ef.get('tipo'))
                col_ctx = ContextoValidacion(
                    etiqueta=etiqueta_col, fila=numero, es_columna=True,
                )
                normalizado, err_col = validador.validar_valor(bruto, col_ef, col_ctx)
                if err_col:
                    errores.extend(err_col)
                    continue
                limpia[clave] = normalizado

            normalizadas.append(limpia)

        if regla_matriz is not None and not errores and normalizadas:
            c_dia = regla_matriz.clave_dia
            fin_orden = regla_matriz.dias_max + 1
            normalizadas.sort(
                key=lambda fila: (
                    fila.get(c_dia)
                    if isinstance(fila.get(c_dia), int) and not isinstance(fila.get(c_dia), bool)
                    else fin_orden
                ),
            )
        return normalizadas, errores


class RegistroValidadores:
    """Registro extensible que resuelve el validador concreto por tipo de campo."""

    def __init__(self) -> None:
        self._validadores: dict[str, ValidadorCampo] = {}
        self._default: ValidadorCampo = ValidadorTexto()

    def registrar(self, tipo: str, validador: ValidadorCampo) -> None:
        clave = str(tipo or '').strip().lower()
        if clave:
            self._validadores[clave] = validador

    def obtener(self, tipo: str | None) -> ValidadorCampo:
        clave = str(tipo or '').strip().lower()
        return self._validadores.get(clave, self._default)


def crear_registro_validadores() -> RegistroValidadores:
    """Construye el registro estándar con todos los tipos soportados por PoliDoc."""
    reg = RegistroValidadores()
    reg.registrar('texto', ValidadorTexto())
    reg.registrar('textarea', ValidadorTexto())
    reg.registrar('combo', ValidadorTexto())
    reg.registrar('entero', ValidadorNumerico(solo_entero=True))
    reg.registrar('numero', ValidadorNumerico(solo_entero=False))
    reg.registrar('fecha', ValidadorFecha())
    reg.registrar('hora', ValidadorHora())
    reg.registrar('si_no', ValidadorSiNo())
    reg.registrar('select', ValidadorOpciones())
    reg.registrar('marca_opciones', ValidadorOpciones())
    reg.registrar('checkbox_grupo', ValidadorCheckboxGrupo())
    reg.registrar('tabla', ValidadorTabla(reg))
    return reg


REGISTRO_VALIDADORES = crear_registro_validadores()


def definicion_desde_campo(campo: Any) -> dict[str, Any]:
    """Extrae un dict de definición uniforme a partir de un modelo ``CampoFormato``."""
    config = getattr(campo, 'config_tabla', None) or {}
    return {
        'clave': getattr(campo, 'clave', ''),
        'etiqueta': getattr(campo, 'etiqueta', ''),
        'tipo': getattr(campo, 'tipo', 'texto'),
        'requerido': bool(getattr(campo, 'requerido', False)),
        'opciones': getattr(campo, 'opciones', None) or [],
        'config_tabla': config,
        'permitir_negativos': bool(config.get('permitir_negativos')),
        'min_valor': config.get('min_valor'),
        'max_valor': config.get('max_valor'),
    }


def sugerencias_recientes_formato(
    formato: Any,
    usuario: Any,
    limite: int = 12,
    muestra: int = 50,
) -> dict[str, dict[str, list[str]]]:
    """Recolecta respuestas recientes por ``(campo.clave, col.clave)`` respetando permisos.

    Solo inspecciona registros devueltos por ``registros_visibles(usuario)`` para
    evitar filtrar datos de registros confidenciales o de otros departamentos.
    """
    if formato is None or usuario is None or not getattr(usuario, 'is_authenticated', False):
        return {}

    columnas_objetivo: dict[str, set[str]] = {}
    for campo in formato.get_todos_los_campos():
        if getattr(campo, 'tipo', '') != 'tabla':
            continue
        config = getattr(campo, 'config_tabla', None) or {}
        matriz_cfg = config.get('matriz_puntos') or {}
        clave_banda = str(matriz_cfg.get('clave_banda') or '').strip() if matriz_cfg else ''
        cols_campo: set[str] = set()
        for col in (config.get('columnas') or []):
            if not isinstance(col, dict):
                continue
            c_clave = str(col.get('clave') or '').strip()
            if not c_clave:
                continue
            if col.get('sugerencias_recientes') or (clave_banda and c_clave == clave_banda):
                cols_campo.add(c_clave)
        if cols_campo:
            columnas_objetivo[campo.clave] = cols_campo

    if not columnas_objetivo:
        return {}

    from ..models import RegistroFormato
    from .registros import registros_visibles

    acumulado: dict[str, dict[str, list[str]]] = {
        c_clave: {col_clave: [] for col_clave in cols}
        for c_clave, cols in columnas_objetivo.items()
    }
    vistos: dict[str, dict[str, set[str]]] = {
        c_clave: {col_clave: set() for col_clave in cols}
        for c_clave, cols in columnas_objetivo.items()
    }

    ids_visibles = (
        registros_visibles(usuario)
        .filter(formato=formato)
        .values('pk')
    )
    registros_qs = (
        RegistroFormato.objects.filter(pk__in=ids_visibles)
        .order_by('-creado', '-id')
        .values_list('respuestas', flat=True)[:muestra]
    )

    for resp in registros_qs:
        if not isinstance(resp, dict):
            continue
        for c_clave, cols in columnas_objetivo.items():
            filas = resp.get(c_clave)
            if not isinstance(filas, list):
                continue
            for fila in reversed(filas):
                if not isinstance(fila, dict):
                    continue
                for col_clave in cols:
                    lista_col = acumulado[c_clave][col_clave]
                    if len(lista_col) >= limite:
                        continue
                    bruto = fila.get(col_clave)
                    if es_valor_vacio(bruto):
                        continue
                    texto = str(bruto).strip()
                    key_low = texto.lower()
                    if key_low in vistos[c_clave][col_clave]:
                        continue
                    vistos[c_clave][col_clave].add(key_low)
                    lista_col.append(texto)

    resultado: dict[str, dict[str, list[str]]] = {}
    for c_clave, cols_dict in acumulado.items():
        filtradas = {k: v for k, v in cols_dict.items() if v}
        if filtradas:
            resultado[c_clave] = filtradas
    return resultado


def _validar_modo_excel_matriz(
    campo: Any,
    raw_modo: Any,
) -> tuple[str | None, str | None]:
    """Valida el parámetro ``campo_<clave>__modo_excel`` en tablas ``matriz_puntos``."""
    config = getattr(campo, 'config_tabla', None) or {}
    if getattr(campo, 'tipo', '') != 'tabla' or not config.get('matriz_puntos'):
        return None, None
    if es_valor_vacio(raw_modo):
        return None, None
    texto = str(raw_modo).strip().lower()
    if texto not in _MODOS_EXCEL_MATRIZ:
        return None, (
            f'El modo de exportación en Excel para "{campo.etiqueta}" no es válido '
            '(usa "punto" o "valor").'
        )
    if texto == 'valor':
        return 'valor', None
    return None, None


def _parsear_post_tabla(raw: Any, etiqueta: str) -> tuple[Any, str | None]:
    if isinstance(raw, str) and raw.strip():
        try:
            return json.loads(raw), None
        except (json.JSONDecodeError, TypeError):
            return [], f'El campo "{etiqueta}" tiene datos de tabla inválidos.'
    return (raw if isinstance(raw, list) else []), None


def tabla_fijas_sin_datos(campo: Any, valor: Any) -> bool:
    """True si la tabla con ``filas_fijas`` tiene todas sus columnas editables vacías."""
    config = getattr(campo, 'config_tabla', None) or {}
    if not config.get('filas_fijas') or not isinstance(valor, list):
        return False
    editables = [
        col.get('clave')
        for col in (config.get('columnas') or [])
        if isinstance(col, dict)
        and col.get('clave')
        and not col.get('solo_lectura')
        and not col.get('preservar')
    ]
    if not editables:
        return False
    for fila in valor:
        if isinstance(fila, dict) and any(not es_valor_vacio(fila.get(k)) for k in editables):
            return False
    return True


def validar_respuestas_post(
    formato: Any,
    data: Any,
    reglas_cruzadas_fn=None,
    *,
    parcial: bool = False,
    registro: RegistroValidadores = REGISTRO_VALIDADORES,
) -> tuple[dict[str, Any], list[str]]:
    """Valida las respuestas enviadas por POST contra un ``Formato``."""
    respuestas: dict[str, Any] = {}
    errores: list[str] = []

    for campo in formato.get_todos_los_campos():
        raw_val = data.get(f'campo_{campo.clave}', '')
        valor: Any = raw_val.strip() if isinstance(raw_val, str) else raw_val

        if campo.tipo == 'checkbox_grupo':
            if hasattr(data, 'getlist'):
                valores = data.getlist(f'campo_{campo.clave}')
            else:
                valores = valor if isinstance(valor, list) else [valor]
            valor = [v for v in valores if v]

        definicion = definicion_desde_campo(campo)

        if campo.tipo == 'tabla':
            raw = data.get(f'campo_{campo.clave}', '[]')
            valor, err_json = _parsear_post_tabla(raw, campo.etiqueta)
            if err_json:
                errores.append(err_json)
                continue
            ctx_tabla = ContextoValidacion(etiqueta=campo.etiqueta)
            valor, errores_tabla = registro.obtener('tabla').validar_valor(
                valor, definicion, ctx_tabla,
            )
            errores.extend(errores_tabla)

            modo_excel, err_modo = _validar_modo_excel_matriz(
                campo, data.get(f'campo_{campo.clave}__modo_excel'),
            )
            if err_modo:
                errores.append(err_modo)
            elif modo_excel == 'valor':
                respuestas[f'{campo.clave}__modo_excel'] = 'valor'

        es_auto = campo.origen != 'usuario'
        vacio = es_valor_vacio(valor)
        if campo.tipo == 'tabla' and not vacio and tabla_fijas_sin_datos(campo, valor):
            vacio = True

        if campo.requerido and vacio and not parcial and not es_auto:
            errores.append(f'El campo "{campo.etiqueta}" es obligatorio.')
            continue

        if not vacio and campo.tipo in ('fecha', 'entero', 'numero', 'select'):
            # Nota: select solo valida si tiene opciones declaradas
            if campo.tipo == 'select' and not campo.opciones:
                pass
            else:
                ctx = ContextoValidacion(etiqueta=campo.etiqueta)
                valor_norm, err_campo = registro.obtener(campo.tipo).validar_valor(
                    valor, definicion, ctx,
                )
                if err_campo:
                    errores.extend(err_campo)
                    if campo.tipo in ('fecha', 'entero', 'numero'):
                        continue
                else:
                    valor = valor_norm

        if not es_valor_vacio(valor):
            respuestas[campo.clave] = valor

    if reglas_cruzadas_fn is not None:
        errores.extend(reglas_cruzadas_fn(formato, respuestas, parcial=parcial))
    return respuestas, errores


def validar_respuestas_dict(
    formato: Any,
    respuestas: dict[str, Any],
    reglas_cruzadas_fn=None,
    registro: RegistroValidadores = REGISTRO_VALIDADORES,
) -> list[str]:
    """Valida un dict de respuestas guardadas contra las reglas del ``Formato``."""
    errores: list[str] = []
    resp_dict = respuestas if isinstance(respuestas, dict) else {}

    for campo in formato.get_todos_los_campos():
        if campo.origen != 'usuario':
            continue
        valor = resp_dict.get(campo.clave, '')
        if isinstance(valor, list):
            valor = [v for v in valor if v not in (None, '')]
        if not isinstance(valor, list) and campo.tipo == 'checkbox_grupo':
            valor = []

        vacio = es_valor_vacio(valor)
        if campo.tipo == 'tabla' and not vacio and tabla_fijas_sin_datos(campo, valor):
            vacio = True

        if campo.requerido and vacio:
            errores.append(f'El campo "{campo.etiqueta}" es obligatorio.')
            continue

        definicion = definicion_desde_campo(campo)

        if not vacio and campo.tipo in ('fecha', 'entero', 'numero'):
            ctx = ContextoValidacion(etiqueta=campo.etiqueta)
            _, err_campo = registro.obtener(campo.tipo).validar_valor(
                valor, definicion, ctx,
            )
            errores.extend(err_campo)

        if not vacio and campo.tipo == 'select' and campo.opciones:
            opt_vals = valores_opciones_definicion(campo)
            if str(valor).strip() not in opt_vals:
                errores.append(
                    f'El valor "{valor}" no es válido para "{campo.etiqueta}".',
                )

        if campo.tipo == 'tabla':
            ctx_tabla = ContextoValidacion(etiqueta=campo.etiqueta)
            _, errores_tabla = registro.obtener('tabla').validar_valor(
                valor, definicion, ctx_tabla,
            )
            errores.extend(errores_tabla)
            _, err_modo = _validar_modo_excel_matriz(
                campo, resp_dict.get(f'{campo.clave}__modo_excel'),
            )
            if err_modo:
                errores.append(err_modo)

    if reglas_cruzadas_fn is not None:
        errores.extend(reglas_cruzadas_fn(formato, resp_dict, parcial=False))
    return errores


def _parsear_limite_config(
    raw: Any,
    *,
    solo_entero: bool,
    etiqueta: str,
    nombre_limite: str,
) -> tuple[Decimal | None, str | None]:
    """Parsea estrictamente un límite ``min_valor``/``max_valor`` de configuración."""
    if es_valor_vacio(raw):
        return None, None
    if isinstance(raw, bool):
        return None, f'{etiqueta}: el valor {nombre_limite} debe ser un número válido.'
    if isinstance(raw, (int, Decimal)):
        try:
            dec = Decimal(raw)
        except (InvalidOperation, ValueError):
            dec = None
    elif isinstance(raw, float):
        dec = Decimal(str(raw)) if math.isfinite(raw) else None
    else:
        txt = str(raw).strip()
        if not _PATRON_NUMERO_ESTRICTO.match(txt):
            dec = None
        else:
            try:
                dec = Decimal(txt.replace(',', '.'))
            except (InvalidOperation, ValueError):
                dec = None
    if dec is None or not dec.is_finite():
        return None, (
            f'{etiqueta}: el valor {nombre_limite} ("{raw}") debe ser un número válido.'
        )
    if solo_entero and dec != dec.to_integral_value():
        return None, f'{etiqueta}: el valor {nombre_limite} debe ser un número entero.'
    return dec, None


def _validar_reglas_numericas_def(
    defin: dict[str, Any],
    *,
    solo_entero: bool,
    etiqueta: str,
) -> list[str]:
    """Valida y normaliza ``min_valor``, ``max_valor`` y ``permitir_negativos``."""
    errores: list[str] = []
    min_dec, err_min = _parsear_limite_config(
        defin.get('min_valor'), solo_entero=solo_entero,
        etiqueta=etiqueta, nombre_limite='mínimo',
    )
    if err_min:
        errores.append(err_min)
    elif min_dec is not None:
        defin['min_valor'] = _decimal_a_primitivo(min_dec)
    else:
        defin.pop('min_valor', None)

    max_dec, err_max = _parsear_limite_config(
        defin.get('max_valor'), solo_entero=solo_entero,
        etiqueta=etiqueta, nombre_limite='máximo',
    )
    if err_max:
        errores.append(err_max)
    elif max_dec is not None:
        defin['max_valor'] = _decimal_a_primitivo(max_dec)
    else:
        defin.pop('max_valor', None)

    if min_dec is not None and max_dec is not None and min_dec > max_dec:
        errores.append(
            f'{etiqueta}: el valor mínimo ({_formatear_limite(min_dec)}) '
            f'no puede ser mayor que el máximo ({_formatear_limite(max_dec)}).',
        )

    if (min_dec is not None and min_dec < 0) or bool(defin.get('permitir_negativos')):
        defin['permitir_negativos'] = True
    else:
        defin.pop('permitir_negativos', None)

    return errores


def normalizar_y_validar_config_campo(
    tipo: str | None,
    config_tabla: Any,
) -> tuple[dict[str, Any], list[str]]:
    """Valida y normaliza ``config_tabla`` al guardar un campo en el Constructor."""
    if config_tabla in (None, ''):
        cfg: dict[str, Any] = {}
    elif isinstance(config_tabla, str):
        try:
            parsed = json.loads(config_tabla)
        except (json.JSONDecodeError, TypeError):
            return {}, ['La configuración avanzada del campo (JSON) no es válida.']
        if isinstance(parsed, list):
            cfg = {'columnas': parsed}
        elif isinstance(parsed, dict):
            cfg = dict(parsed)
        else:
            return {}, ['La configuración avanzada del campo debe ser un objeto JSON.']
    elif isinstance(config_tabla, list):
        cfg = {'columnas': list(config_tabla)}
    elif isinstance(config_tabla, dict):
        cfg = dict(config_tabla)
    else:
        return {}, ['La configuración avanzada del campo tiene un tipo inválido.']

    tipo_norm = str(tipo or '').strip().lower()
    errores: list[str] = []

    if tipo_norm in ('entero', 'numero'):
        errores.extend(
            _validar_reglas_numericas_def(
                cfg, solo_entero=(tipo_norm == 'entero'), etiqueta='Campo numérico',
            ),
        )
        return cfg, errores

    if tipo_norm == 'tabla':
        raw_cols = cfg.get('columnas')
        cols_norm: list[dict[str, Any]] = []
        por_clave: dict[str, dict[str, Any]] = {}
        if isinstance(raw_cols, list):
            for idx, raw_col in enumerate(raw_cols, start=1):
                if not isinstance(raw_col, dict):
                    continue
                col = dict(raw_col)
                c_tipo = str(col.get('tipo') or '').strip().lower()
                c_etq = str(col.get('etiqueta') or col.get('clave') or f'Columna {idx}').strip()
                if c_tipo in ('entero', 'numero'):
                    errores.extend(
                        _validar_reglas_numericas_def(
                            col,
                            solo_entero=(c_tipo == 'entero'),
                            etiqueta=f'Columna "{c_etq}"',
                        ),
                    )
                    if col.get('sugerencias_recientes'):
                        col['sugerencias_recientes'] = True
                    else:
                        col.pop('sugerencias_recientes', None)
                else:
                    col.pop('min_valor', None)
                    col.pop('max_valor', None)
                    col.pop('permitir_negativos', None)
                    col.pop('sugerencias_recientes', None)
                cols_norm.append(col)
                if col.get('clave'):
                    por_clave[str(col['clave'])] = col
            cfg['columnas'] = cols_norm

        if isinstance(cfg.get('bloques_columnas'), list):
            bloques_norm = []
            for raw_blk in cfg['bloques_columnas']:
                if not isinstance(raw_blk, dict):
                    bloques_norm.append(raw_blk)
                    continue
                blk = dict(raw_blk)
                if isinstance(blk.get('columnas'), list):
                    blk_cols = []
                    for raw_bc in blk['columnas']:
                        if not isinstance(raw_bc, dict):
                            blk_cols.append(raw_bc)
                            continue
                        bc = dict(raw_bc)
                        edit = por_clave.get(str(bc.get('clave') or ''))
                        if edit is not None:
                            for attr in (
                                'min_valor', 'max_valor',
                                'permitir_negativos', 'sugerencias_recientes',
                            ):
                                if attr in edit:
                                    bc[attr] = edit[attr]
                                else:
                                    bc.pop(attr, None)
                        blk_cols.append(bc)
                    blk['columnas'] = blk_cols
                bloques_norm.append(blk)
            cfg['bloques_columnas'] = bloques_norm

    return cfg, errores
