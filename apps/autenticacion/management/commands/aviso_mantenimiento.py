"""Comando CLI para gestionar el aviso global de mantenimiento y ver presencia."""

from __future__ import annotations

import json
import os

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError

from autenticacion.services.presencia import (
    activar_aviso_mantenimiento,
    desactivar_aviso_mantenimiento,
    obtener_aviso_mantenimiento,
    resumen_presencia,
)


class Command(BaseCommand):
    help = 'Activa, desactiva o consulta el aviso global de mantenimiento y usuarios conectados.'

    def add_arguments(self, parser):
        parser.add_argument(
            'accion',
            choices=('activar', 'desactivar', 'estado'),
            help='Acción a ejecutar: activar, desactivar o estado.',
        )
        parser.add_argument(
            '--mensaje',
            default='',
            help='Mensaje del banner de mantenimiento (solo para activar).',
        )
        parser.add_argument(
            '--minutos',
            type=int,
            default=10,
            help='Duración en minutos del aviso (5 a 240).',
        )
        parser.add_argument(
            '--cuenta-minutos',
            type=int,
            default=None,
            help='Minutos de cuenta regresiva visible (si se omite, usa --minutos).',
        )
        parser.add_argument(
            '--nivel',
            choices=('warning', 'danger', 'info'),
            default='warning',
            help='Nivel visual del banner.',
        )
        parser.add_argument(
            '--por',
            default='Despliegue automático',
            help='Etiqueta de quién activa el aviso.',
        )
        parser.add_argument(
            '--json',
            action='store_true',
            dest='como_json',
            help='Emite la salida en formato JSON.',
        )

    def handle(self, *args, **options):
        accion = options['accion']
        como_json = bool(options['como_json'])

        if accion == 'activar':
            mensaje = options['mensaje'] or os.environ.get('POLIDOC_MAINT_MSG', '')
            aviso = activar_aviso_mantenimiento(
                mensaje,
                minutos_duracion=options['minutos'],
                cuenta_regresiva_min=options['cuenta_minutos'],
                nivel=options['nivel'],
                activado_por=options['por'],
            )
            if aviso is None:
                raise CommandError('No se pudo activar el aviso de mantenimiento en Redis.')
            if como_json:
                self.stdout.write(json.dumps(aviso, ensure_ascii=False))
            else:
                self.stdout.write(
                    self.style.SUCCESS(
                        f"Aviso activado ({aviso['nivel']}, {aviso['minutos_restantes']} min): {aviso['mensaje']}"
                    )
                )
            return

        if accion == 'desactivar':
            if not desactivar_aviso_mantenimiento():
                raise CommandError('No se pudo desactivar el aviso de mantenimiento en Redis.')
            if como_json:
                self.stdout.write(json.dumps({'ok': True, 'mantenimiento': None}))
            else:
                self.stdout.write(self.style.SUCCESS('Aviso de mantenimiento desactivado.'))
            return

        ids_activos = list(
            User.objects.filter(is_active=True).values_list('id', flat=True)
        )
        resumen = resumen_presencia(ids_activos)
        aviso = obtener_aviso_mantenimiento()

        if como_json:
            payload = {
                'conectados': resumen['conectados'],
                'ausentes': resumen['ausentes'],
                'desconectados': resumen['desconectados'],
                'editando': resumen['editando'],
                'mantenimiento': aviso,
            }
            self.stdout.write(json.dumps(payload, ensure_ascii=False))
            return

        if aviso:
            estado_aviso = f"ACTIVO ({aviso['nivel']}, {aviso.get('minutos_restantes') or '?'} min): {aviso['mensaje']}"
        else:
            estado_aviso = 'Inactivo'

        self.stdout.write(
            f"Conectados: {resumen['conectados']} | "
            f"Ausentes: {resumen['ausentes']} | "
            f"Editando: {resumen['editando']} | "
            f"Mantenimiento: {estado_aviso}"
        )
