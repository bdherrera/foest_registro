# Reglas para agentes de desarrollo (Codex, Claude Code y otros)

Este archivo es la referencia común. `CLAUDE.md` remite aquí.

## Autoría

- **Ningún agente aparece como autor ni coautor.** No agregue líneas `Co-Authored-By`, "Generated with", enlaces de sesión ni firmas de herramientas en commits, descripciones de PR o comentarios.
- Los commits se hacen con la identidad del desarrollador humano configurada en git.

## Idioma y estilo

- Código, comentarios, nombres de modelos y mensajes de commit en español, sin abreviaturas raras. Identificadores sin tildes (`solicitud`, `revision`).
- Python 3.12, Django 5.2 LTS. Ruff define estilo y orden de imports (`ruff check . && ruff format .`).
- Mensajes de commit en imperativo y cortos: `Agrega modelo de convocatoria`.

## Arquitectura (no negociable sin aprobación)

- Monolito modular en Django. Cada módulo vive en `apps/<modulo>/` y no escribe en las tablas de otro módulo: lo usa a través de sus servicios.
- El núcleo (`apps/nucleo`) concentra usuarios, roles, gestor documental, motor de estados, notificaciones y auditoría.
- PostgreSQL es la fuente de verdad. Los Excel solo se importan (históricos) o se exportan (reportes).
- Los archivos de soporte van al almacenamiento de objetos privado (MinIO / S3), nunca a la base ni a una URL pública.

## Seguridad

- El estado de una solicitud o documento **solo** cambia a través del motor de estados. Ningún formulario, serializer ni vista expone el campo `estado` para edición.
- Toda vista filtra por dueño o por rol en el servidor. Nunca confíe en datos que vengan del navegador para decidir permisos.
- Cada transición nueva lleva pruebas que la intentan con **cada** rol y verifican el rechazo cuando no corresponde.
- Validar archivos por contenido real, tamaño máximo y antivirus antes de guardarlos.
- Nunca suba datos reales: bases Excel, hoja SISBÉN, documentos de beneficiarios. Use datos ficticios en pruebas.

## Flujo de trabajo

1. Una tarea = una rama = un PR pequeño, con criterios de aceptación en la descripción.
2. Antes de abrir el PR: `ruff check .`, `ruff format --check .`, `pytest`.
3. Toda migración se genera con `makemigrations` y se revisa; no edite migraciones ya fusionadas.
4. Un PR de Codex lo revisa Claude Code y viceversa; el desarrollador humano aprueba y fusiona.

## Reparto sugerido

- **Claude Code:** modelo de datos, reglas de negocio (matriz de requisitos, regímenes, reintegro), motor de estados, permisos, revisiones de seguridad y de PR.
- **Codex:** tareas con entradas y salidas claras: comandos de importación, cargas de catálogos, pantallas y formularios, pruebas de comparación del Excel, scripts de despliegue.

## Reglas de negocio de referencia

- Trámites: Primera vez, Renovación, Reintegro. Regímenes: Acuerdo 012/2016, 02/2023, 023/2025.
- Reintegro conserva el régimen anterior si sigue amparado por la transición. Diploma, ICFES y escolaridad no se repiten; la cédula solo si cambió.
- La radicación de la carpeta física es un proceso aparte de la Alcaldía. El sistema solo registra el número del sticker, fecha, número de carpeta y quién recibió; es obligatorio antes de "Documentos completos".
- El formulario se firma en físico y el beneficiario sube el escaneado firmado.
- El beneficiario ingresa con correo y código de verificación.
- El borrado automático de archivos rechazados queda **apagado** hasta que archivo y jurídica confirmen el plazo.
