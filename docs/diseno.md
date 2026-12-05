# Diseño de la plataforma FOEST

El documento de diseño vivo (arquitectura, modelo de datos, roles, flujo, UML, despliegue, tecnologías, seguridad y plan por fases) está en Claude Docs:

https://claude.ai/artifact/Sk4xGbja6mHbHTbrmcWwgC

La matriz de requisitos por trámite y régimen:

https://claude.ai/artifact/7PCVLWojM5uhy7bLFsfuCP

## Fases

| Fase | Entregable |
| --- | --- |
| 0. Fundaciones | Este repositorio: Django + PostgreSQL + Docker, pruebas, CI, reglas para agentes |
| 1. Modelo y catálogos | Modelo de datos, matriz de requisitos, catálogos de universidades, SNIES y transporte |
| 2. Importar y exportar Excel | Históricos importados y exportación que reproduce la base 2026-1 |
| 3. Portal del beneficiario | Registro por correo, solicitud guiada, cargue y corrección |
| 4. Panel del revisor | Bandeja, visor, validar u observar, historial |
| 5. Estudio y resultados | Cálculo de valores, resultado, notificación, radicado |
| 6. Piloto y producción | Auditoría, respaldos, revisión de seguridad, piloto con un corte real |

## Decisiones tomadas (5 dic 2026)

- Base de datos propia; el Excel se genera como exportación.
- Alojamiento pendiente (Alcaldía o nube); el diseño sirve para ambos.
- Ingreso del beneficiario por correo con código.
- Formulario firmado en físico y subido escaneado.
- Repositorio privado en GitHub; ningún agente como coautor.
- Borrado de rechazados pendiente de confirmar con archivo y jurídica.
