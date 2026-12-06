# Módulo del beneficiario: tareas para Codex

Especificación: https://claude.ai/artifact/WdGWZSzchuCDSep5ioemKu

Las entregas 1 a 4 (modelos, motor de estados, ingreso con código, checklist y reutilización)
ya están en el repositorio. Estas tareas construyen encima de ellas. Lea `AGENTS.md` antes de
empezar: una tarea = una rama = un PR, sin coautoría de agentes, y el PR lo revisa Claude Code.

Reglas que aplican a todas:

- No cambie el campo `estado` directamente. Use `maquina_postulacion.transicionar` o
  `maquina_documento.transicionar` (`apps/postulaciones/estados.py`).
- Use los servicios de `apps/postulaciones/servicios.py` (`crear_postulacion`,
  `cambiar_beneficios`, `generar_checklist`, `cargar_archivo`). No repita sus reglas en las vistas.
- Toda vista del beneficiario usa `@persona_requerida` y filtra por `request.persona`. Ninguna URL
  lleva cédula; use el UUID de la postulación o del documento, y responda 404 si no es suyo.
- Pantallas para celular primero. Plantillas de Django; HTMX solo donde evite recargar la página.
- Datos ficticios en pruebas (`tests/conftest.py` ya trae fixtures).

## Entrega 5. Pantallas del asistente

Pantallas 4 a 10 de la especificación: inicio, mis datos, asistente (trámite y régimen, datos
académicos, beneficios), checklist, resumen y envío, estado de la postulación.

Criterios de aceptación:

- [ ] Inicio muestra la postulación en curso con lo que falta, las convocatorias abiertas y el historial.
- [ ] El paso de trámite muestra `proponer_tramite(...).motivo` y no deja cambiar el régimen.
- [ ] Datos académicos valida promedio 0 a 5, semestre 1 a 12 y perdidas ≤ inscritas; el programa
      se elige del catálogo con buscador y, si no está, se escribe en `programa_texto`.
- [ ] La checklist agrupa en "Por subir", "Observados", "Reutilizados" y "Listos" y muestra la
      observación y la fecha límite de los observados.
- [ ] "Enviar" llama a `maquina_postulacion.transicionar(..., PRESENTADA, request.user)` y muestra
      el mensaje de `TransicionNoPermitida` si falla.
- [ ] El beneficiario nunca ve Caso junta ni Caso DNP: se muestran como "En revisión".
- [ ] Pruebas: un beneficiario recibe 404 al pedir la postulación o el documento de otro.

## Entrega 6. Cargue seguro de archivos

`cargar_archivo` ya valida tamaño (10 MB) y tipo real por firma. Falta:

- [ ] Antivirus (ClamAV en un contenedor de `docker compose`) antes de guardar; si el escaneo
      falla o no responde, el archivo se rechaza.
- [ ] Convertir JPG y PNG a PDF antes de guardar (conservar el original solo si el revisor lo necesita: preguntar).
- [ ] Borrar del almacenamiento el objeto subido si la transacción se deshace.
- [ ] Vista de descarga con enlace firmado de 5 minutos que registra la descarga en `RegistroAuditoria`.
- [ ] Pruebas con archivos falsos (EICAR para el antivirus).

## Entrega 7. Formulario prellenado para firma

- [ ] PDF con los datos de la postulación en el formato oficial (pendiente confirmar si es GE-F041 v3).
- [ ] Se descarga desde la pantalla 8; el escaneado firmado se sube como un documento más de la checklist.
- [ ] Pruebas: el PDF contiene nombre, documento, periodo y beneficios.

## Entrega 8. Correos de notificación

Tareas de Celery para: postulación enviada, radicado registrado, documento observado, resultado
publicado y recordatorio 3 días antes del cierre si sigue en Borrador.

- [ ] Los correos no llevan adjuntos ni datos sensibles, solo un enlace al portal.
- [ ] Se disparan después de confirmar la transacción (`transaction.on_commit`).
- [ ] Pruebas con `mail.outbox`.
