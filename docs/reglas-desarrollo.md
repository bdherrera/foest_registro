# Reglas de desarrollo

## Idioma y estilo

- Código, comentarios, nombres de modelos y mensajes de commit en español, sin abreviaturas raras. Identificadores sin tildes (`solicitud`, `revision`).
- Python 3.12, Django 5.2 LTS. Ruff define estilo y orden de imports (`ruff check . && ruff format .`).
- Mensajes de commit en imperativo y cortos: `Agrega modelo de convocatoria`.
- Los commits se hacen con la identidad del desarrollador configurada en git.

## Arquitectura

- Monolito modular en Django. Cada módulo vive en `apps/<modulo>/` y no escribe en las tablas de otro módulo: lo usa a través de sus servicios.
- El núcleo (`apps/nucleo`) concentra usuarios, personas, ingreso por código, motor de estados y auditoría.
- PostgreSQL es la fuente de verdad. Los Excel solo se importan (históricos) o se exportan (reportes).
- Los archivos de soporte van al almacenamiento de objetos privado (MinIO / S3), nunca a la base ni a una URL pública.

## Seguridad

- El estado de una solicitud o documento **solo** cambia a través del motor de estados. Ningún formulario, serializer ni vista expone el campo `estado` para edición.
- Toda vista filtra por dueño o por rol en el servidor. Nunca confíe en datos que vengan del navegador para decidir permisos.
- Cada transición nueva lleva pruebas que la intentan con **cada** rol y verifican el rechazo cuando no corresponde.
- Validar archivos por contenido real, tamaño máximo y antivirus antes de guardarlos.
- Nunca suba datos reales: bases Excel, hoja SISBÉN, documentos de beneficiarios. Use datos ficticios en pruebas.

## Concurrencia

- Dos peticiones pueden llegar a la vez (doble clic, dos pestañas, dos revisores). Toda regla que se verifica y luego se escribe va dentro de una transacción con `select_for_update()`, o se respalda con una restricción única en la base.
- Orden de bloqueo único: **persona → postulación → documento**. El motor de estados de documentos ya bloquea la postulación antes que el documento; no lo invierta.
- El estado se lee de la base bloqueada, nunca del objeto en memoria (`exigir_borrador`).
- Nada lento (antivirus, conversión de fotos, correo) dentro de un bloqueo: se hace antes, o después con `transaction.on_commit`.
- Toda regla nueva de "no se repite" lleva su prueba en `tests/test_concurrencia.py`.

## Flujo de trabajo

1. Una tarea = una rama = un PR pequeño, con criterios de aceptación en la descripción.
2. Antes de abrir el PR: `ruff check .`, `ruff format --check .`, `pytest`.
3. Toda migración se genera con `makemigrations` y se revisa; no edite migraciones ya fusionadas.

## Reglas de negocio de referencia

- Trámites: Primera vez, Renovación, Reintegro. Regímenes: Acuerdo 012/2016, 02/2023, 023/2025.
- Reintegro conserva el régimen anterior si sigue amparado por la transición. Diploma, ICFES y escolaridad no se repiten; la cédula solo si cambió.
- La radicación de la carpeta física es un proceso aparte de la Alcaldía. El sistema solo registra el número del sticker, fecha, número de carpeta y quién recibió; es obligatorio antes de "Cumple".
- El formulario se firma en físico y el beneficiario sube el escaneado firmado.
- El beneficiario ingresa con su documento de identidad, su correo y un código de verificación enviado al correo. El documento debe ser el de la cuenta de ese correo.
- El borrado automático de archivos rechazados queda **apagado** hasta que archivo y jurídica confirmen el plazo.
