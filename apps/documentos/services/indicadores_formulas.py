"""Motor seguro (AST + Decimal) para fórmulas multivariables de indicadores ISO 9001.

Permite definir fórmulas con variables ``A..F`` (p. ej. ``((A - B) / A) * 100``,
``((A - B) / C) * 100``, ``((A + B) / C) * 100``, ``(A / (B / C)) * 100``) sin usar
``eval()`` ni ``exec()``.
"""
from __future__ import annotations

import ast
import math
import re
from decimal import Decimal, DecimalException, InvalidOperation
from typing import Any

CLAVES_VARIABLE_VALIDAS: tuple[str, ...] = ('A', 'B', 'C', 'D', 'E', 'F')
MAX_NODOS_AST = 60
MAX_LEN_EXPRESION = 200
MAX_ABS_RESULTADO = Decimal('10000000000')

PLANTILLAS_FORMULA: tuple[dict[str, Any], ...] = (
    {
        'clave': 'resta_sobre_a_pct',
        'titulo': '((A − B) / A) × 100',
        'expresion': '((A - B) / A) * 100',
        'variables': ('A', 'B'),
        'ejemplo': 'Ej. Contracción de inventario',
    },
    {
        'clave': 'resta_sobre_c_pct',
        'titulo': '((A − B) / C) × 100',
        'expresion': '((A - B) / C) * 100',
        'variables': ('A', 'B', 'C'),
        'ejemplo': 'Ej. Diferencia sobre total',
    },
    {
        'clave': 'suma_sobre_c_pct',
        'titulo': '((A + B) / C) × 100',
        'expresion': '((A + B) / C) * 100',
        'variables': ('A', 'B', 'C'),
        'ejemplo': 'Ej. Satisfechos + Muy satisfechos / Total',
    },
    {
        'clave': 'a_sobre_b_div_c_pct',
        'titulo': '(A / (B / C)) × 100',
        'expresion': '(A / (B / C)) * 100',
        'variables': ('A', 'B', 'C'),
        'ejemplo': 'Ej. Consumo respecto a razón base',
    },
)

_OPERADORES_BINARIOS_OK = (ast.Add, ast.Sub, ast.Mult, ast.Div)
_OPERADORES_UNARIOS_OK = (ast.UAdd, ast.USub)
_RE_VAR_SOLA = re.compile(r'\b([A-F])\b')


def normalizar_expresion_formula(raw: str) -> str:
    """Convierte operadores Unicode comunes (``×``, ``−``, ``÷``) a ASCII."""
    txt = str(raw or '').strip()
    txt = (
        txt.replace('×', '*')
        .replace('·', '*')
        .replace('−', '-')
        .replace('–', '-')
        .replace('—', '-')
        .replace('÷', '/')
    )
    return ' '.join(txt.split())


def _validar_nodo_ast(node: ast.AST, claves_ok: set[str]) -> tuple[int, set[str], str | None]:
    """Recorre recursivamente el AST aplicando whitelist estricta."""
    nodos = 1
    usadas: set[str] = set()

    if isinstance(node, ast.Expression):
        sub_n, sub_u, err = _validar_nodo_ast(node.body, claves_ok)
        return nodos + sub_n, sub_u, err

    if isinstance(node, ast.BinOp):
        if not isinstance(node.op, _OPERADORES_BINARIOS_OK):
            return nodos, usadas, 'Solo se permiten los operadores +, -, *, / y paréntesis.'
        n_l, u_l, err = _validar_nodo_ast(node.left, claves_ok)
        if err:
            return nodos + n_l, usadas, err
        n_r, u_r, err = _validar_nodo_ast(node.right, claves_ok)
        return nodos + n_l + n_r, u_l | u_r, err

    if isinstance(node, ast.UnaryOp):
        if not isinstance(node.op, _OPERADORES_UNARIOS_OK):
            return nodos, usadas, 'Operador unario no permitido en la fórmula.'
        n_o, u_o, err = _validar_nodo_ast(node.operand, claves_ok)
        return nodos + n_o, u_o, err

    if isinstance(node, ast.Constant):
        val = node.value
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            return nodos, usadas, 'Solo se permiten constantes numéricas en la fórmula.'
        if not math.isfinite(float(val)):
            return nodos, usadas, 'La constante numérica en la fórmula debe ser finita.'
        return nodos, usadas, None

    if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
        clave = node.id
        if clave not in claves_ok:
            return nodos, usadas, f'La variable "{clave}" no está declarada en la fórmula.'
        return nodos, {clave}, None

    return nodos, usadas, 'La expresión contiene elementos o funciones no permitidas.'


def validar_config_formula(raw_config: Any) -> tuple[dict[str, Any], list[str]]:
    """Valida ``config_formula`` devolviendo ``(config_normalizada, errores)``."""
    if raw_config in (None, '', {}):
        return {}, []
    if not isinstance(raw_config, dict):
        return {}, ['La configuración de fórmula multivariable no es válida.']

    expresion_raw = raw_config.get('expresion')
    variables_raw = raw_config.get('variables')
    if not expresion_raw and not variables_raw:
        return {}, []

    errores: list[str] = []
    if not isinstance(variables_raw, list) or not (1 <= len(variables_raw) <= len(CLAVES_VARIABLE_VALIDAS)):
        return {}, ['Debes declarar entre 1 y 6 variables (A..F) para la fórmula multivariable.']

    vars_limpias: list[dict[str, str]] = []
    claves_vistas: set[str] = set()
    for idx, item in enumerate(variables_raw, start=1):
        if not isinstance(item, dict):
            errores.append(f'La variable #{idx} tiene formato inválido.')
            continue
        clave = str(item.get('clave') or '').strip().upper()
        etiqueta = str(item.get('etiqueta') or '').strip()[:200]
        if clave not in CLAVES_VARIABLE_VALIDAS:
            errores.append(f'Clave de variable inválida: "{clave}". Usa A..F.')
            continue
        if clave in claves_vistas:
            errores.append(f'La variable "{clave}" está duplicada.')
            continue
        if not etiqueta:
            errores.append(f'Debes escribir la descripción/etiqueta de la variable {clave}.')
            continue
        claves_vistas.add(clave)
        vars_limpias.append({'clave': clave, 'etiqueta': etiqueta})

    if errores:
        return {}, errores

    expr_limpia = normalizar_expresion_formula(expresion_raw)
    if not expr_limpia:
        return {}, ['Debes indicar la expresión matemática de la fórmula (ej. ((A - B) / A) * 100).']
    if len(expr_limpia) > MAX_LEN_EXPRESION:
        return {}, [f'La expresión no puede superar los {MAX_LEN_EXPRESION} caracteres.']

    try:
        tree = ast.parse(expr_limpia, mode='eval')
    except SyntaxError:
        return {}, ['La expresión de la fórmula tiene un error de sintaxis.']

    total_nodos, usadas, err_ast = _validar_nodo_ast(tree, claves_vistas)
    if err_ast:
        return {}, [err_ast]
    if total_nodos > MAX_NODOS_AST:
        return {}, ['La expresión es demasiado compleja. Simplifica la fórmula.']

    no_usadas = sorted(claves_vistas - usadas)
    if no_usadas:
        return {}, [
            f'Las siguientes variables están declaradas pero no se usan en la expresión: {", ".join(no_usadas)}.'
        ]

    vars_limpias.sort(key=lambda v: CLAVES_VARIABLE_VALIDAS.index(v['clave']))
    return {
        'variables': vars_limpias,
        'expresion': expr_limpia,
    }, []


def _eval_nodo_decimal(node: ast.AST, valores: dict[str, Decimal]) -> Decimal:
    if isinstance(node, ast.Expression):
        return _eval_nodo_decimal(node.body, valores)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            raise ValueError('Constante numérica inválida en la fórmula.')
        return Decimal(str(node.value))
    if isinstance(node, ast.Name):
        clave = node.id
        if clave not in valores:
            raise ValueError(f'Falta el valor numérico de la variable {clave}.')
        val = valores[clave]
        if not val.is_finite():
            raise ValueError(f'El valor de la variable {clave} debe ser finito.')
        return val
    if isinstance(node, ast.UnaryOp):
        op_val = _eval_nodo_decimal(node.operand, valores)
        if isinstance(node.op, ast.UAdd):
            return op_val
        if isinstance(node.op, ast.USub):
            return -op_val
        raise ValueError('Operador unario no permitido.')
    if isinstance(node, ast.BinOp):
        izq = _eval_nodo_decimal(node.left, valores)
        der = _eval_nodo_decimal(node.right, valores)
        if isinstance(node.op, ast.Add):
            return izq + der
        if isinstance(node.op, ast.Sub):
            return izq - der
        if isinstance(node.op, ast.Mult):
            return izq * der
        if isinstance(node.op, ast.Div):
            if der == 0:
                raise ValueError('La evaluación de la fórmula produjo una división entre cero.')
            return izq / der
        raise ValueError('Operador binario no permitido.')
    raise ValueError('Elemento no permitido en la fórmula.')


def evaluar_expresion_decimal(expresion: str, valores: dict[str, Decimal]) -> Decimal:
    """Evalúa de forma segura una expresión aritmética en ``Decimal``."""
    expr_limpia = normalizar_expresion_formula(expresion)
    if not expr_limpia:
        raise ValueError('La expresión de la fórmula está vacía.')
    try:
        tree = ast.parse(expr_limpia, mode='eval')
    except SyntaxError as exc:
        raise ValueError('Sintaxis de fórmula inválida.') from exc

    total_nodos, _, err_ast = _validar_nodo_ast(tree, set(valores.keys()))
    if err_ast:
        raise ValueError(err_ast)
    if total_nodos > MAX_NODOS_AST:
        raise ValueError('La expresión es demasiado compleja.')

    try:
        resultado = _eval_nodo_decimal(tree, valores)
        if not resultado.is_finite() or abs(resultado) >= MAX_ABS_RESULTADO:
            raise ValueError('El resultado de la fórmula excede el rango numérico permitido.')
        resultado = resultado.quantize(Decimal('0.0001'))
    except (DecimalException, ArithmeticError, OverflowError) as exc:
        raise ValueError('El cálculo de la fórmula excede el rango numérico permitido.') from exc

    if not resultado.is_finite() or abs(resultado) >= MAX_ABS_RESULTADO:
        raise ValueError('El resultado de la fórmula excede el rango numérico permitido.')
    return resultado


def variables_efectivas_indicador(indicador) -> list[dict[str, str]]:
    """Lista ordenada de variables ``[{clave, etiqueta}]`` para capturar mediciones."""
    if getattr(indicador, 'tiene_formula_compuesta', False):
        return list(indicador.config_formula.get('variables') or [])
    if getattr(indicador, 'tipo_calculo', '') in ('porcentaje', 'ratio'):
        return [
            {'clave': 'A', 'etiqueta': (indicador.etiqueta_numerador or '').strip() or 'Numerador (A)'},
            {'clave': 'B', 'etiqueta': (indicador.etiqueta_denominador or '').strip() or 'Denominador (B)'},
        ]
    return [
        {'clave': 'A', 'etiqueta': (indicador.etiqueta_numerador or '').strip() or 'Valor medido'},
    ]


def formula_legible_desde_config(config_formula: dict[str, Any]) -> str:
    """Construye una representación humana reemplazando ``A..F`` en una sola pasada."""
    expr = normalizar_expresion_formula(config_formula.get('expresion') or '')
    variables = config_formula.get('variables') or []
    mapa = {
        str(v.get('clave') or '').strip().upper(): str(v.get('etiqueta') or '').strip()
        for v in variables
        if isinstance(v, dict)
    }
    if not expr:
        return ''
    legible = _RE_VAR_SOLA.sub(lambda m: mapa.get(m.group(1), m.group(1)), expr)
    return legible.replace(' * ', ' × ').replace(' - ', ' − ')
