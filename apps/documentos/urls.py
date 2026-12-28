from django.urls import path
from . import views
from . import api
from . import views_acceso_config
from . import views_asesor_iso
from . import views_contexto
from . import views_dpr
from . import views_empresas
from . import views_hub_formatos
from . import views_ia_config
from . import views_indicadores
from . import views_organigrama

app_name = 'documentos'

urlpatterns = [
    # API Documentos
    path('api/buscar-sugerencias/', api.buscar_sugerencias, name='api_buscar_sugerencias'),
    path('api/lista/', api.documentos_lista, name='api_documentos_lista'),
    path('api/<str:tipo>/<uuid:doc_id>/', api.documento_detalle, name='api_documento_detalle'),
    path('api/<str:tipo>/<uuid:doc_id>/cambiar-estado/', api.cambiar_estado, name='api_cambiar_estado'),
    path('api/<str:tipo>/<uuid:doc_id>/transferir/', api.transferir_propiedad, name='api_transferir'),
    path('api/filtros/', api.opciones_filtros, name='api_opciones_filtros'),
    path('api/contadores/', api.contadores_documentos, name='api_contadores_documentos'),
    path('api/usuarios-departamento/', api.usuarios_departamento, name='api_usuarios_departamento'),
    path('api/procedimientos/', api.procedimientos_por_departamento, name='api_procedimientos_por_departamento'),
    path('api/formularios/', api.formularios_por_departamento, name='api_formularios_por_departamento'),
    path('api/solicitar-acceso/', api.solicitar_acceso_documento, name='api_solicitar_acceso'),
    path('api/solicitud-acceso/<int:solicitud_id>/responder/', api.responder_solicitud_acceso, name='api_responder_solicitud_acceso'),
    path('api/solicitudes-acceso-pendientes/', api.solicitudes_acceso_pendientes, name='api_solicitudes_acceso_pendientes'),

    # API Aprobación de documentos
    path('api/solicitudes-aprobacion-pendientes/', api.solicitudes_aprobacion_pendientes, name='api_solicitudes_aprobacion_pendientes'),
    path('api/<str:tipo>/<uuid:documento_id>/aprobar-creacion/', api.aprobar_creacion_documento, name='api_aprobar_creacion'),
    path('api/<str:tipo>/<uuid:documento_id>/rechazar-creacion/', api.rechazar_creacion_documento, name='api_rechazar_creacion'),

    # API Aprobación de planillas de cambios
    path('api/planillas-pendientes/', api.planillas_pendientes, name='api_planillas_pendientes'),
    path('api/planilla/<uuid:planilla_uuid>/aprobar/', api.aprobar_planilla, name='api_aprobar_planilla'),
    path('api/planilla/<uuid:planilla_uuid>/rechazar/', api.rechazar_planilla, name='api_rechazar_planilla'),
    
    # API Documentos asociados para planilla de cambios
    path('api/procedimientos-por-departamentos/', api.procedimientos_por_departamentos, name='api_procedimientos_por_departamentos'),
    path('api/formularios-por-departamento-planilla/', api.formularios_por_departamento_planilla, name='api_formularios_por_departamento_planilla'),
    path('api/referenciables/', api.documentos_referenciables, name='api_documentos_referenciables'),
    path('api/tipos-documento/', api.tipos_documento_disponibles, name='api_tipos_documento'),
    path('api/siguiente-secuencia/', views.obtener_siguiente_secuencia, name='siguiente_secuencia'),

    # Formularios descargables
    path('', views.formularios, name='catalogo'),

    # Mis documentos
    path('mis-documentos/', views.mis_documentos, name='mis_documentos'),

    # Resultados de búsqueda (navbar)
    path('buscar/', views.buscar, name='buscar'),

    # Bandeja de aprobaciones (Jefe/Admin)
    path('bandeja-aprobaciones/', views.bandeja_aprobaciones, name='bandeja_aprobaciones'),

    # Mis solicitudes (cualquier usuario)
    path('mis-solicitudes/', views.mis_solicitudes, name='mis_solicitudes'),

    # Documentos del departamento (Jefe)
    path('departamento/', views.documentos_departamento, name='documentos_departamento'),

    # Crear documentos (nueva vista genérica)
    path('seleccionar-tipo/', views.seleccionar_tipo, name='seleccionar_tipo'),

    # Documentos sin código (personal / soportes SGC) — DEBE ir antes del
    # genérico <str:tipo>/<uuid:documento_id>/ para no capturarlos como tipo.
    path('documentos-personales/', views.documentos_personales,
         name='documentos_personales'),
    path('documentos-sin-codigo/', views.documentos_sgc_sin_codigo,
         name='documentos_sgc_sin_codigo'),
    path('documentos-sin-codigo/nuevo/<str:ambito>/',
         views.documento_sin_codigo_crear, name='documento_sin_codigo_crear'),
    path('documentos-sin-codigo/<uuid:uuid>/',
         views.documento_sin_codigo_detalle, name='documento_sin_codigo_detalle'),
    path('documentos-sin-codigo/<uuid:uuid>/editar/',
         views.documento_sin_codigo_editar, name='documento_sin_codigo_editar'),
    path('documentos-sin-codigo/<uuid:uuid>/eliminar/',
         views.documento_sin_codigo_eliminar, name='documento_sin_codigo_eliminar'),
    path('documentos-sin-codigo/<uuid:uuid>/descargar/',
         views.documento_sin_codigo_descargar, name='documento_sin_codigo_descargar'),
    path('documentos-sin-codigo/<uuid:uuid>/aprobar/',
         views.documento_sin_codigo_aprobar, name='documento_sin_codigo_aprobar'),
    path('documentos-sin-codigo/<uuid:uuid>/rechazar/',
         views.documento_sin_codigo_rechazar, name='documento_sin_codigo_rechazar'),

    # SGC-FOR-006 — Lista Maestra (vista exclusiva, acceso por persona)
    path('lista-maestra/', views.lista_maestra, name='lista_maestra'),
    path('lista-maestra/fila/nueva/', views.lista_maestra_agregar_fila,
         name='lista_maestra_agregar_fila'),
    path('lista-maestra/fila/<str:clave>/editar/',
         views.lista_maestra_editar_fila, name='lista_maestra_editar_fila'),
    path('lista-maestra/fila/<str:clave>/eliminar/',
         views.lista_maestra_eliminar_fila, name='lista_maestra_eliminar_fila'),
    path('lista-maestra/sincronizar/', views.lista_maestra_sincronizar,
         name='lista_maestra_sincronizar'),
    path('lista-maestra/generar/', views.lista_maestra_generar,
         name='lista_maestra_generar'),
    path('lista-maestra/descargar/<str:formato>/', views.lista_maestra_descargar,
         name='lista_maestra_descargar'),
    path('lista-maestra/acceso/', views.lista_maestra_acceso,
         name='lista_maestra_acceso'),
    path('lista-maestra/acceso/<int:usuario_id>/revocar/',
         views.lista_maestra_revocar, name='lista_maestra_revocar'),

    # SGC-FOR-007 — Programa de Revisión por la Dirección
    path('programa-revision/', views.programa_revision,
         name='programa_revision'),
    path('programa-revision/crear/', views.programa_revision_crear,
         name='programa_revision_crear'),
    path('programa-revision/guardar/', views.programa_revision_guardar,
         name='programa_revision_guardar'),
    path('programa-revision/copiar/', views.programa_revision_copiar,
         name='programa_revision_copiar'),
    path('programa-revision/generar/', views.programa_revision_generar,
         name='programa_revision_generar'),
    path('programa-revision/descargar/<str:formato>/',
         views.programa_revision_descargar,
         name='programa_revision_descargar'),
    path('programa-revision/version/<int:numero>/',
         views.programa_revision_version,
         name='programa_revision_version'),
    path('programa-revision/parametros/', views.programa_revision_parametros,
         name='programa_revision_parametros'),
    path('programa-revision/acceso/', views.programa_revision_acceso,
         name='programa_revision_acceso'),
    path('programa-revision/acceso/<int:usuario_id>/revocar/',
         views.programa_revision_revocar,
         name='programa_revision_revocar'),

    # SGC-FOR-009 — Minuta de reunión
    path('minutas/', views.minutas_lista, name='minutas_lista'),
    path('minutas/nueva/', views.minuta_crear, name='minuta_crear'),
    path('minutas/acceso/', views.minuta_acceso, name='minuta_acceso'),
    path('minutas/acceso/<int:usuario_id>/revocar/', views.minuta_revocar,
         name='minuta_revocar'),
    path('minutas/<uuid:minuta_uuid>/', views.minuta_detalle,
         name='minuta_detalle'),
    path('minutas/<uuid:minuta_uuid>/editar/', views.minuta_editar,
         name='minuta_editar'),
    path('minutas/<uuid:minuta_uuid>/<str:formato>/', views.minuta_descargar,
         name='minuta_descargar'),

    path('nuevo/<str:tipo>/', views.crear_documento, name='crear_documento'),
    path('nuevo/<str:tipo>/plantilla/<uuid:documento_id>/preview/',
         views.preview_plantilla, name='preview_plantilla'),

    # Crear plantillas (flujo simplificado; DEBE ir antes del genérico <str:tipo>/<uuid:/>)
    path('plantillas/nueva/<str:tipo>/', views.crear_plantilla, name='crear_plantilla'),

    # Planilla de cambios (DEBE ir antes del genérico <str:tipo>/<uuid:/> para evitar conflicto)
    path('planilla-cambios/nueva/', views.crear_planilla, name='crear_planilla'),
    path('planilla-cambios/<uuid:planilla_uuid>/', views.detalle_planilla, name='detalle_planilla'),
    path('planilla-cambios/<uuid:planilla_uuid>/aprobar/', views.aprobar_planilla, name='aprobar_planilla'),
    path('planilla-cambios/<uuid:planilla_uuid>/enviar/', views.enviar_planilla, name='enviar_planilla'),
    path('planilla-cambios/<uuid:planilla_uuid>/for-003/<str:formato>/', views.planilla_for_003, name='planilla_for_003'),

    # Delegación de jefatura (vacaciones): alta, listado y revocación.
    path('delegaciones/', views.delegaciones_jefatura, name='delegaciones_jefatura'),
    path('delegaciones/<int:deleg_id>/revocar/', views.revocar_delegacion, name='revocar_delegacion'),

    # Registros de formato y Hub Operativo (DEBE ir antes del genérico <str:tipo>/<uuid:/>)
    path('registros/', views_hub_formatos.registros_hub, name='registros_lista'),
    path('registros/formato/<str:codigo>/', views_hub_formatos.registro_formato_lista, name='registro_formato_lista'),
    path('registros/nuevo/', views.registro_crear, name='registro_crear'),
    path('registros/<uuid:registro_uuid>/', views.registro_detalle, name='registro_detalle'),
    path('registros/<uuid:registro_uuid>/editar/', views.registro_editar, name='registro_editar'),
    path('registros/<uuid:registro_uuid>/enviar/', views.registro_enviar, name='registro_enviar'),
    path('registros/<uuid:registro_uuid>/aprobar/', views.registro_aprobar, name='registro_aprobar'),
    path('registros/<uuid:registro_uuid>/rechazar/', views.registro_rechazar, name='registro_rechazar'),
    path('registros/<uuid:registro_uuid>/xlsx/', views.registro_xlsx, name='registro_xlsx'),
    path('registros/<uuid:registro_uuid>/pdf/', views.registro_pdf, name='registro_pdf'),
    path('registros/<uuid:registro_uuid>/archivo/', views_hub_formatos.registro_descargar_archivo, name='registro_descargar_archivo'),
    path('registros/<uuid:registro_uuid>/distribuir/', views.registro_distribuir, name='registro_distribuir'),
    path('registros/<uuid:registro_uuid>/distribucion/<int:dist_id>/acuse/', views.registro_subir_acuse, name='registro_subir_acuse'),
    path('registros/<uuid:registro_uuid>/distribucion/<int:dist_id>/revocar/', views.registro_revocar_distribucion, name='registro_revocar_distribucion'),
    path('registros/<uuid:registro_uuid>/constancia/<str:formato>/', views.registro_constancia, name='registro_constancia'),
    path('formatos/<int:formato_id>/plantilla/<str:tipo>/', views_hub_formatos.formato_descargar_plantilla, name='formato_descargar_plantilla'),

    # Organigrama y Mapa de Procesos Interactivos (DEBE ir antes del genérico <str:tipo>/<uuid:/>)
    path('organigrama/', views_organigrama.organigrama_index, name='organigrama_index'),
    path('organigrama/accesos/', views_organigrama.organigrama_accesos, name='organigrama_accesos'),
    path('organigrama/accesos/<int:usuario_id>/revocar/', views_organigrama.organigrama_acceso_revocar, name='organigrama_acceso_revocar'),
    path('organigrama/constructor/', views_organigrama.organigrama_constructor, name='organigrama_constructor'),
    path('organigrama/<uuid:documento_id>/visor/', views_organigrama.organigrama_visor, name='organigrama_visor'),
    path('organigrama/<uuid:documento_id>/datos/', views_organigrama.organigrama_datos_api, name='organigrama_datos_api'),
    path('organigrama/<uuid:documento_id>/guardar/', views_organigrama.organigrama_guardar_api, name='organigrama_guardar_api'),
    path('organigrama/<uuid:documento_id>/exportar/', views_organigrama.organigrama_exportar_api, name='organigrama_exportar_api'),

    path('mapa-procesos/', views_organigrama.mapa_procesos_index, name='mapa_procesos_index'),
    path('mapa-procesos/accesos/', views_organigrama.mapa_procesos_accesos, name='mapa_procesos_accesos'),
    path('mapa-procesos/accesos/<int:usuario_id>/revocar/', views_organigrama.mapa_procesos_acceso_revocar, name='mapa_procesos_acceso_revocar'),
    path('mapa-procesos/<str:empresa>/constructor/', views_organigrama.mapa_procesos_constructor, name='mapa_procesos_constructor'),
    path('mapa-procesos/<uuid:documento_id>/visor/', views_organigrama.mapa_procesos_visor, name='mapa_procesos_visor'),

    # Catálogo escalable de Indicadores de Gestión + modificación digital DPR
    path('indicadores/', views_indicadores.indicadores_lista, name='indicadores_lista'),
    path('indicadores/nuevo/', views_indicadores.indicador_crear, name='indicador_crear'),
    path('indicadores/matriz-objetivos/', views_indicadores.indicadores_matriz_objetivos, name='indicadores_matriz_objetivos'),
    path('indicadores/matriz-objetivos/descargar/<str:formato>/', views_indicadores.indicadores_matriz_descargar, name='indicadores_matriz_descargar'),
    path('indicadores/sgc-for-018/consolidado/xlsx/', views_indicadores.indicadores_descargar_for_018_consolidado, name='indicadores_for_018_consolidado_xlsx'),
    path('indicadores/<uuid:indicador_uuid>/', views_indicadores.indicador_detalle, name='indicador_detalle'),
    path('indicadores/<uuid:indicador_uuid>/editar/', views_indicadores.indicador_editar, name='indicador_editar'),
    path('indicadores/<uuid:indicador_uuid>/mediciones/guardar/', views_indicadores.api_indicador_medicion_guardar, name='api_indicador_medicion_guardar'),
    path('indicadores/<uuid:indicador_uuid>/mediciones/<int:medicion_id>/eliminar/', views_indicadores.api_indicador_medicion_eliminar, name='api_indicador_medicion_eliminar'),
    path('indicadores/<uuid:indicador_uuid>/ficha-018/', views_indicadores.api_indicador_ficha_018_guardar, name='api_indicador_ficha_018_guardar'),
    path('indicadores/<uuid:indicador_uuid>/sgc-for-018/<str:formato>/', views_indicadores.indicador_descargar_for_018, name='indicador_descargar_for_018'),
    path('indicadores/<uuid:indicador_uuid>/abrir-nc/', views_indicadores.indicador_abrir_nc, name='indicador_abrir_nc'),
    path('api/indicadores/buscar/', views_indicadores.api_indicadores_buscar, name='api_indicadores_buscar'),
    path('api/indicadores/crear/', views_indicadores.api_indicador_crear, name='api_indicador_crear'),
    path('api/indicadores/<uuid:indicador_uuid>/editar/', views_indicadores.api_indicador_editar, name='api_indicador_editar'),
    path('dpr/<uuid:documento_id>/modificar/', views_dpr.dpr_modificar, name='dpr_modificar'),
    path('dpr/<uuid:documento_id>/riesgos-oportunidades/', views_dpr.dpr_adecuar_riesgos_oportunidades, name='dpr_adecuar_riesgos_oportunidades'),
    path('dpr/<uuid:documento_id>/regenerar-pdf/', views_dpr.dpr_regenerar_pdf, name='dpr_regenerar_pdf'),

    # Fase 0: Contexto Anual de la Organización (Porter + PESTEL -> FODA -> Riesgos -> PTR/PAO)
    path('contexto-anual/', views_contexto.contexto_lista, name='contexto_lista'),
    path('contexto-anual/iniciar/', views_contexto.contexto_iniciar, name='contexto_iniciar'),
    path('contexto-anual/consolidado/iniciar/', views_contexto.contexto_iniciar_consolidado, name='contexto_iniciar_consolidado'),
    path('contexto-anual/accesos/', views_contexto.contexto_accesos, name='contexto_accesos'),
    path('contexto-anual/accesos/<int:acceso_id>/revocar/', views_contexto.contexto_acceso_revocar, name='contexto_acceso_revocar'),
    path('contexto-anual/<uuid:analisis_uuid>/', views_contexto.contexto_workspace, name='contexto_workspace'),
    path('contexto-anual/<uuid:analisis_uuid>/estado/', views_contexto.contexto_cambiar_estado, name='contexto_cambiar_estado'),
    path('contexto-anual/<uuid:analisis_uuid>/descargar/<str:formato>/', views_contexto.contexto_descargar, name='contexto_descargar'),
    path('api/contexto-anual/estilo/', views_contexto.api_contexto_estilo, name='api_contexto_estilo'),
    path('api/contexto-anual/<uuid:analisis_uuid>/factores/', views_contexto.api_contexto_guardar_factores, name='api_contexto_guardar_factores'),
    path('api/contexto-anual/<uuid:analisis_uuid>/riesgos/', views_contexto.api_contexto_guardar_riesgos, name='api_contexto_guardar_riesgos'),
    path('api/contexto-anual/<uuid:analisis_uuid>/planes/', views_contexto.api_contexto_guardar_planes, name='api_contexto_guardar_planes'),
    path('api/contexto-anual/<uuid:analisis_uuid>/meta/', views_contexto.api_contexto_guardar_meta, name='api_contexto_guardar_meta'),
    path('api/contexto-anual/<uuid:analisis_uuid>/decidir-aporte/', views_contexto.api_contexto_decidir_aporte, name='api_contexto_decidir_aporte'),
    path('api/contexto-anual/<uuid:analisis_uuid>/sincronizar-dprs/', views_contexto.api_contexto_sincronizar_dprs, name='api_contexto_sincronizar_dprs'),

    # Detalle, editar, eliminar (genérico - DEBE ir después de rutas específicas)
    path('<str:tipo>/<uuid:documento_id>/', views.detalle_documento, name='detalle'),
    path('<str:tipo>/<uuid:documento_id>/enviar/', views.enviar_documento, name='enviar_documento'),
    path('<str:tipo>/<uuid:documento_id>/editar-borrador/', views.editar_borrador, name='editar_borrador'),
    path('<str:tipo>/<uuid:documento_id>/editar/', views.editar_documento, name='editar'),
    path('<str:tipo>/<uuid:documento_id>/eliminar/', views.eliminar_documento, name='eliminar'),
    path('<str:tipo>/<uuid:documento_id>/descargar/', views.descargar_archivo, name='descargar_archivo'),
    path('<str:tipo>/<uuid:documento_id>/for-003/<str:formato>/', views.documento_for_003, name='documento_for_003'),

    # SGC-FOR-004 — Acta de desincorporación de archivos inactivos
    path('<str:tipo>/<uuid:documento_id>/acta-desincorporacion/',
         views.crear_acta_desincorporacion, name='crear_acta_desincorporacion'),
    path('<str:tipo>/<uuid:documento_id>/acta-desincorporacion/<uuid:acta_uuid>/',
         views.acta_desincorporacion, name='acta_desincorporacion'),
    path('<str:tipo>/<uuid:documento_id>/acta-desincorporacion/<uuid:acta_uuid>/firmar/',
         views.firmar_acta_desincorporacion, name='firmar_acta_desincorporacion'),
    path('<str:tipo>/<uuid:documento_id>/acta-desincorporacion/<uuid:acta_uuid>/invitar/',
         views.invitar_acta_desincorporacion, name='invitar_acta_desincorporacion'),
    path('<str:tipo>/<uuid:documento_id>/acta-desincorporacion/<uuid:acta_uuid>/anular/',
         views.anular_acta_desincorporacion, name='anular_acta_desincorporacion'),
    path('<str:tipo>/<uuid:documento_id>/acta-desincorporacion/<uuid:acta_uuid>/<str:formato>/',
         views.descarga_acta_desincorporacion, name='descarga_acta_desincorporacion'),
    path('<str:tipo>/<uuid:documento_id>/ver-archivo/', views.ver_archivo, name='ver_archivo'),
    path('<str:tipo>/<uuid:documento_id>/estado-conversion/', views.estado_conversion, name='estado_conversion'),
    path('<str:tipo>/<uuid:documento_id>/resumen-ia/', views.resumen_ia, name='resumen_ia'),

    # Descargas
    path('<str:tipo>/<uuid:documento_id>/solicitar-descarga/', views.solicitar_descarga, name='solicitar_descarga'),
    path('solicitud/<int:solicitud_id>/aprobar/', views.aprobar_descarga, name='aprobar_descarga'),

    # Versiones
    path('<str:tipo>/<uuid:documento_id>/versiones/', views.historial_versiones, name='historial_versiones'),
    path('<str:tipo>/<uuid:documento_id>/eliminar-version/<int:version_id>/', views.eliminar_version, name='eliminar_version'),

    # Renovación de vencimiento
    path('<str:tipo>/<uuid:documento_id>/renovar-vencimiento/', views.renovar_vencimiento, name='renovar_vencimiento'),
    path('<str:tipo>/<uuid:documento_id>/establecer-vigencia/', views.establecer_vigencia, name='establecer_vigencia'),
    path('<str:tipo>/<uuid:documento_id>/quitar-vigencia/', views.quitar_vigencia, name='quitar_vigencia'),

    # Asignaciones (Jefe)
    path('<str:tipo>/<uuid:documento_id>/asignar/', views.asignar_documento, name='asignar_documento'),
    path('asignaciones/', views.gestionar_asignaciones, name='gestionar_asignaciones'),

    # Distribución de documentos (ISO 9001:7.5.3)
    path('<str:tipo>/<uuid:documento_id>/distribuir/', views.distribuir_documento, name='distribuir_documento'),
    path('<str:tipo>/<uuid:documento_id>/historial-distribucion/', views.historial_distribucion, name='historial_distribucion'),
    path('<str:tipo>/<uuid:documento_id>/distribucion/<int:dist_id>/revocar/', views.revocar_distribucion, name='revocar_distribucion'),
    path('<str:tipo>/<uuid:documento_id>/distribucion/<int:dist_id>/acuse/', views.subir_acuse_distribucion, name='subir_acuse_distribucion'),
    path('<str:tipo>/<uuid:documento_id>/distribucion/<int:dist_id>/firmar/', views.firmar_distribucion, name='firmar_distribucion'),
    path('<str:tipo>/<uuid:documento_id>/distribucion/<int:dist_id>/retiro-version/', views.alternar_retiro_version, name='alternar_retiro_version'),
    path('<str:tipo>/<uuid:documento_id>/distribucion/planilla/<uuid:lote>/', views.descargar_planilla_lote, name='descargar_planilla_lote'),
    path('firmar/<str:token>/descargar/', views.descarga_invitacion, name='descarga_invitacion'),
    path('firmar/<str:token>/', views.firmar_invitacion, name='firmar_invitacion'),

    # Transferir propiedad
    path('<str:tipo>/<uuid:documento_id>/transferir/', views.transferir_propiedad, name='transferir_propiedad'),

    # Configuración (Admin/Jefe)
    path('configuracion/', views.configuracion, name='configuracion'),
    path('configuracion/tipos-documento/', views.tipos_documento_lista, name='tipos_documento_lista'),
    path('configuracion/tipos-documento/nuevo/', views.tipo_documento_crear, name='tipo_documento_crear'),
    path('configuracion/tipos-documento/<int:tipo_id>/editar/', views.tipo_documento_editar, name='tipo_documento_editar'),
    path('configuracion/tipos-documento/<int:tipo_id>/eliminar/', views.tipo_documento_eliminar, name='tipo_documento_eliminar'),
    path('configuracion/tipos-documento/<int:tipo_id>/reactivar/', views.tipo_documento_reactivar, name='tipo_documento_reactivar'),

    path('configuracion/periodos/', views.periodos_lista, name='periodos_lista'),
    path('configuracion/periodos/nuevo/', views.periodo_crear, name='periodo_crear'),
    path('configuracion/periodos/<int:periodo_id>/editar/', views.periodo_editar, name='periodo_editar'),
    path('configuracion/periodos/<int:periodo_id>/eliminar/', views.periodo_eliminar, name='periodo_eliminar'),
    path('configuracion/periodos/<int:periodo_id>/reactivar/', views.periodo_reactivar, name='periodo_reactivar'),

    # Destrucción de documentos (admin)
    path('<str:tipo>/<uuid:documento_id>/destruir/', views.destruir_documento, name='destruir_documento'),

    path('configuracion/auditoria/', views.auditoria_lista, name='auditoria_lista'),
    path('configuracion/auditoria/reporte-pdf/', views.auditoria_reporte_pdf, name='auditoria_reporte_pdf'),
    path('configuracion/auditoria/reportes/', views.auditoria_reportes_lista, name='auditoria_reportes_lista'),
    path('configuracion/auditoria/reportes/<uuid:reporte_uuid>/descargar/',
         views.auditoria_reporte_descarga, name='auditoria_reporte_descarga'),
    path('configuracion/auditoria/<str:log_id>/', views.auditoria_detalle, name='auditoria_detalle'),
    path('configuracion/ciclo-vida/', views.ciclo_vida, name='ciclo_vida'),
    path('configuracion/departamentos/', views.departamentos_lista, name='departamentos_lista'),
    path('configuracion/departamentos/nuevo/', views.departamento_crear, name='departamento_crear'),
    path('configuracion/departamentos/<int:depto_id>/editar/', views.departamento_editar, name='departamento_editar'),
    path('configuracion/departamentos/<int:depto_id>/eliminar/', views.departamento_eliminar, name='departamento_eliminar'),
    path('configuracion/empresas/', views_empresas.empresas_lista, name='empresas_lista'),
    path('configuracion/empresas/nueva/', views_empresas.empresa_crear, name='empresa_crear'),
    path('configuracion/empresas/<int:empresa_id>/editar/', views_empresas.empresa_editar, name='empresa_editar'),
    path('configuracion/empresas/<int:empresa_id>/estado/', views_empresas.empresa_cambiar_estado, name='empresa_cambiar_estado'),
    path('configuracion/empresas/api/mover-departamento/', views_empresas.api_empresa_mover_departamento, name='api_empresa_mover_departamento'),
    path('configuracion/transferencia-masiva/', views.transferencia_masiva, name='transferencia_masiva'),
    path('configuracion/roles-permisos/', views.roles_permisos, name='roles_permisos'),
    path('configuracion/acceso/', views_acceso_config.configuracion_acceso, name='configuracion_acceso'),
    path('configuracion/ia/', views_ia_config.configuracion_ia, name='configuracion_ia'),
    path('configuracion/ia/api/probar-conexion/', views_ia_config.api_ia_probar_conexion, name='api_ia_probar_conexion'),
    path('configuracion/ia/api/actualizar-modelos/', views_ia_config.api_ia_actualizar_modelos, name='api_ia_actualizar_modelos'),

    # Asesor IA ISO 9001 (Contextual embebido, chat y APIs)
    path('asesor-iso/api/dpr/<uuid:documento_id>/', views_asesor_iso.api_asesor_dpr, name='api_asesor_dpr'),
    path('asesor-iso/api/contexto/<uuid:analisis_uuid>/', views_asesor_iso.api_asesor_contexto, name='api_asesor_contexto'),
    path('asesor-iso/api/briefing-9-3/', views_asesor_iso.api_asesor_briefing_9_3, name='api_asesor_briefing_9_3'),
    path('asesor-iso/api/chat/', views_asesor_iso.api_asesor_chat, name='api_asesor_chat'),
    path('asesor-iso/api/historial/', views_asesor_iso.api_asesor_historial, name='api_asesor_historial'),
    path('asesor-iso/api/nueva/', views_asesor_iso.api_asesor_nueva_conversacion, name='api_asesor_nueva_conversacion'),
    path('configuracion/formatos/', views.formatos_lista, name='formatos_lista'),
    path('configuracion/formatos/api/siguiente-codigo/', views_hub_formatos.api_formato_siguiente_codigo, name='api_formato_siguiente_codigo'),
    path('configuracion/formatos/nuevo/', views.formato_crear, name='formato_crear'),
    path('configuracion/formatos/<int:formato_id>/editar/', views.formato_editar, name='formato_editar'),
    path('configuracion/formatos/<int:formato_id>/accesos/', views_hub_formatos.formato_accesos, name='formato_accesos'),
    path('configuracion/formatos/<int:formato_id>/accesos/<int:usuario_id>/revocar/', views_hub_formatos.formato_acceso_revocar, name='formato_acceso_revocar'),
    path('configuracion/formatos/<int:formato_id>/desactivar/', views.formato_eliminar, name='formato_eliminar'),
    path('configuracion/formatos/<int:formato_id>/reactivar/', views.formato_reactivar, name='formato_reactivar'),
    path('configuracion/formatos/<int:formato_id>/constructor/', views.formato_constructor, name='formato_constructor'),
    path('configuracion/formatos/<int:formato_id>/publicar/', views.formato_publicar, name='formato_publicar'),
    path('configuracion/formatos/<int:formato_id>/preview/', views.formato_preview, name='formato_preview'),
    path('configuracion/formatos/<int:formato_id>/regenerar-preview/', views.formato_regenerar_preview, name='formato_regenerar_preview'),
    path('configuracion/formatos/<int:formato_id>/seccion/nueva/', views.seccion_crear, name='seccion_crear'),
    path('configuracion/formatos/<int:formato_id>/seccion/<int:seccion_id>/editar/', views.seccion_editar, name='seccion_editar'),
    path('configuracion/formatos/<int:formato_id>/seccion/<int:seccion_id>/eliminar/', views.seccion_eliminar, name='seccion_eliminar'),
    path('configuracion/formatos/<int:formato_id>/seccion/<int:seccion_id>/campo/nuevo/', views.campo_crear, name='campo_crear'),
    path('configuracion/formatos/<int:formato_id>/campo/<int:campo_id>/editar/', views.campo_editar, name='campo_editar'),
    path('configuracion/formatos/<int:formato_id>/campo/<int:campo_id>/eliminar/', views.campo_eliminar, name='campo_eliminar'),
    path('solicitud/<uuid:solicitud_uuid>/exportar/xlsx/', views.descargar_solicitud_xlsx, name='descargar_solicitud_xlsx'),
    path('solicitud/<uuid:solicitud_uuid>/exportar/pdf/', views.descargar_solicitud_pdf, name='descargar_solicitud_pdf'),
]
