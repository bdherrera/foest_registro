# Diseño de la plataforma FOEST

El documento de diseño completo (arquitectura, modelo de datos, roles, flujo, despliegue, seguridad), la matriz de requisitos por trámite y régimen y la especificación del módulo del beneficiario se mantienen fuera del repositorio. Las reglas para desarrollar están en [reglas-desarrollo.md](reglas-desarrollo.md).

## Fases

| Fase | Entregable |
| --- | --- |
| 0. Fundaciones | Este repositorio: Django + PostgreSQL + Docker, pruebas, CI |
| 1. Modelo y catálogos | Modelo de datos, matriz de requisitos, catálogos de universidades, SNIES y transporte |
| 2. Importar y exportar Excel | Históricos importados y exportación que reproduce la base 2026-1 |
| 3. Portal del beneficiario | Registro por correo, solicitud guiada, cargue y corrección |
| 4. Panel del revisor | Bandeja, visor, validar u observar, historial |
| 5. Estudio y resultados | Cálculo de valores, resultado, notificación, radicado |
| 6. Piloto y producción | Auditoría, respaldos, revisión de seguridad, piloto con un corte real |

## Decisiones tomadas (5 dic 2026)

- Base de datos propia; el Excel se genera como exportación.
- Alojamiento pendiente (Alcaldía o nube); el diseño sirve para ambos.
- Ingreso del beneficiario con documento de identidad y correo, más un código enviado al correo.
- Formulario firmado en físico y subido escaneado.
- Repositorio privado en GitHub.
- Borrado de rechazados pendiente de confirmar con archivo y jurídica.
