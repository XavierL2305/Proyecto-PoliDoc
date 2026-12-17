"""Prepara la configuración de piloto de producción (Jefaturas + DPR, Indicadores, Contexto e IA)."""
from __future__ import annotations

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand
from django.db import transaction

from documentos.services.configuracion_acceso import (
    PRESET_PILOTO_JEFATURAS,
    guardar_configuracion_acceso,
    obtener_configuracion_acceso,
)
from documentos.services.configuracion_ia import (
    guardar_configuracion_ia,
    obtener_configuracion_ia,
)


class Command(BaseCommand):
    help = (
        'Prepara PoliDoc para la salida a producción piloto (Jefes + DPR, '
        'Indicadores, Contexto Anual y Asesor IA controlado).'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--aplicar',
            action='store_true',
            help='Aplica los cambios en base de datos. Sin este flag funciona en modo --dry-run.',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Solo muestra la vista previa de cambios sin modificar la base de datos.',
        )
        parser.add_argument(
            '--desactivar-cuentas-prueba',
            action='store_true',
            help='Con --aplicar, marca is_active=False en usuarios sintéticos loadtest_*.',
        )

    def handle(self, *args, **options):
        aplicar = bool(options.get('aplicar')) and not bool(options.get('dry_run'))
        desactivar_pruebas = bool(options.get('desactivar_cuentas_prueba'))

        cfg_acc = obtener_configuracion_acceso(usar_cache=False)
        cfg_ia = obtener_configuracion_ia(usar_cache=False)
        cuentas_prueba = list(
            User.objects.filter(username__startswith='loadtest_', is_active=True)
            .order_by('username')
            .values_list('id', 'username')
        )

        self.stdout.write(
            self.style.NOTICE(
                '=== PREVIEW PILOTO PRODUCCIÓN (sin cambios en BD) ==='
                if not aplicar
                else '=== APLICANDO CONFIGURACIÓN PILOTO PRODUCCIÓN ===',
            ),
        )
        self.stdout.write(f'Control de Acceso actual: roles={cfg_acc.roles_acceso_permitidos}')
        self.stdout.write(
            f'  -> Objetivo: roles={PRESET_PILOTO_JEFATURAS["roles_acceso_permitidos"]} | '
            'módulos activos: dpr, indicadores, contexto (el resto ocultos/bloqueados).'
        )

        ia_objetivo = {
            'ia_habilitada': True,
            'resumen_habilitado': True,
            'asesor_dpr_habilitado': True,
            'asesor_contexto_habilitado': True,
            'briefing_direccion_habilitado': True,
            'chat_asesor_habilitado': True,
            'modelo_principal': cfg_ia.modelo_principal,
            'modelo_fallback': cfg_ia.modelo_fallback,
            'modelo_avanzado': cfg_ia.modelo_avanzado,
            'temperatura': cfg_ia.temperatura,
            'max_tokens': cfg_ia.max_tokens,
            'reintentos': cfg_ia.reintentos,
            'max_mb_archivo': cfg_ia.max_mb_archivo,
            'cuota_trabajador': 10,
            'cuota_coordinador': 15,
            'cuota_jefe': 20,
            'cuota_estrategico': 60,
            'cuota_administrador': 0,
            'tope_global_diario': max(cfg_ia.tope_global_diario or 0, 250),
            'roles_chat_permitidos': ['administrador', 'jefe_departamento'],
            'permitir_confidencial': cfg_ia.permitir_confidencial,
            'contexto_institucional': cfg_ia.contexto_institucional,
        }
        self.stdout.write(
            f'Configuración IA actual: ia_habilitada={cfg_ia.ia_habilitada}, '
            f'roles={cfg_ia.roles_chat_permitidos}, tope_global={cfg_ia.tope_global_diario}'
        )
        self.stdout.write(
            f'  -> Objetivo IA: ia_habilitada=True, todos los módulos Asesor IA activos, '
            f'roles={ia_objetivo["roles_chat_permitidos"]}, cuota_jefe=20, '
            f'cuota_estrategico=60, tope_global={ia_objetivo["tope_global_diario"]}'
        )
        self.stdout.write(
            f'Cuentas sintéticas loadtest_* activas detectadas: {len(cuentas_prueba)} '
            f'({[u for _, u in cuentas_prueba]})'
        )

        if not aplicar:
            self.stdout.write(
                self.style.WARNING(
                    'Ejecuta con --aplicar para guardar (añade --desactivar-cuentas-prueba para desactivar loadtest_*).',
                ),
            )
            return

        with transaction.atomic():
            _, diff_acc = guardar_configuracion_acceso(PRESET_PILOTO_JEFATURAS, usuario=None)
            _, diff_ia = guardar_configuracion_ia(ia_objetivo, usuario=None)
            desactivadas = 0
            if desactivar_pruebas and cuentas_prueba:
                desactivadas = User.objects.filter(
                    id__in=[uid for uid, _ in cuentas_prueba],
                ).update(is_active=False)

        self.stdout.write(
            self.style.SUCCESS(
                f'Piloto aplicado correctamente. Cambios acceso: {len(diff_acc)}, '
                f'cambios IA: {len(diff_ia)}, cuentas loadtest_* desactivadas: {desactivadas}.',
            ),
        )
