[Requerimientos_Antillana_SAS.md](https://github.com/user-attachments/files/33066637/Requerimientos_Antillana_SAS.md)
# Mejora-de-proceso-de-productos-de-pesquerosAntillana S.A.S. — Módulo de Trazabilidad de Despacho



**ANTILLANA S.A.S.**

Documento de Levantamiento de Requerimientos

Módulo de Trazabilidad — Proceso de Despacho y Exportación

|**Versión**|1\.0|
| :- | :- |
|**Fecha**|25 de septiembre de 2026|
|**Estado**|Borrador — En revisión|
|**Clasificación**|Confidencial|




# **1. Contexto del Proyecto**
Antillana S.A.S. es una empresa del sector pesquero que soporta parte de su proceso de exportación en SAP. Sin embargo, las actividades de trazabilidad y conteo del proceso exportador se gestionan de forma manual mediante hojas de cálculo Excel.

Esta situación genera los siguientes riesgos operativos:

- Errores en el registro y conteo de lotes.
- Reprocesos por inconsistencias entre áreas.
- Dificultad para consultar el historial de un lote ante auditorías o inspecciones regulatorias.
- Riesgo de incumplimiento con regulaciones de exportación que exigen trazabilidad documental.

# **2. Alcance**
El presente documento cubre el levantamiento de requerimientos para el Módulo de Trazabilidad del proceso de Despacho y Exportación de Antillana S.A.S.

**Incluido en el alcance:**

- Registro digital del despacho de lotes de exportación.
- Trazabilidad y consulta del historial por lote.
- Gestión de roles y permisos (Jefe de Operaciones y Operarios).
- Exportación de registros a Excel y adjunto de certificados sanitarios en PDF.
- Log de auditoría clasificado por categorías.

**Excluido del alcance:**

- Integración con SAP (fuera del alcance en esta fase).
- Módulos distintos al despacho y exportación.

# **3. Roles y Permisos**

|**Acción**|**Jefe de Operaciones**|**Operario**|
| :-: | :-: | :-: |
|Registrar nuevo lote|✅|✅|
|Editar lote (estado sin cambiar)|✅|✅|
|Editar lote (estado cambiado)|✅|❌ Bloqueado|
|Adjuntar / reemplazar certificado sanitario|✅|✅ (mientras no esté bloqueado)|
|Cambiar estado del lote|✅|❌|
|Consultar historial de cambios|✅|❌|
|Consultar su propio registro|✅|✅|
|Descargar Excel|✅|✅|
|Configurar listas y predeterminados|✅|❌|
|Gestionar usuarios|✅|❌|

# **4. Requerimientos Funcionales**
## **RF-01 · Registro de Despacho de Lote**
El sistema debe permitir registrar un despacho con los siguientes campos. Los campos con valor predeterminado vienen precargados pero son editables por el usuario autorizado.

|**Campo**|**Tipo**|**Obligatorio**|**Predeterminado**|
| :-: | :-: | :-: | :-: |
|Fecha de registro|Fecha / hora|Sí|Fecha y hora actual del sistema|
|Lote interno|Texto único (generado)|Sí|Generado automáticamente|
|Producto / Especie|Lista controlada|Sí|Configurable|
|Presentación|Lista controlada|Sí|Configurable|
|Cajas|Entero|Sí|—|
|Peso neto (Kg)|Decimal|Sí|—|
|Temperatura (°C)|Decimal|Sí|—|
|País de destino|Lista controlada|Sí|Configurable|
|Ciudad de destino|Texto|Sí|—|
|N° Contenedor|Texto|Sí|—|
|N° Precinto del contenedor|Texto|Sí|—|
|Certificado sanitario|Adjunto PDF|Sí|—|
|Observación / Estado|Texto libre|No|—|

## **RF-02 · Consulta de Historial por Lote**
El sistema debe permitir buscar un lote por su identificador único y visualizar todo su historial en pantalla, mostrando todos los campos del registro de forma clara y estructurada.

## **RF-03 · Unicidad e Identificador de Lote**
El sistema debe generar automáticamente un identificador único por lote al momento del registro. No puede existir dos lotes con el mismo identificador. Si se intenta duplicar, el sistema debe mostrar un mensaje de error descriptivo.

## **RF-04 · Estado del Lote**
El sistema debe permitir registrar y actualizar el estado del lote entre los siguientes valores controlados:

- En tránsito
- Despachado
- Retenido
- Entregado

## **RF-05 · Exportación a Excel**
Cuando todos los campos obligatorios del lote estén completos, el sistema debe habilitar la descarga del registro en formato Excel. Si hay campos incompletos, la opción de descarga permanece deshabilitada hasta completar el registro.

## **RF-06 · Gestión de Valores Predeterminados**
El Jefe de Operaciones debe poder configurar los valores predeterminados y las listas controladas (especies, presentaciones, países de destino) desde un panel de administración, sin necesidad de intervención técnica.

## **RF-07 · Historial de Cambios por Lote**
El sistema debe registrar automáticamente cada modificación realizada sobre un lote, capturando:

- Campo modificado.
- Valor anterior.
- Valor nuevo.
- Usuario que realizó el cambio.
- Fecha y hora de la modificación.

Este historial es visible únicamente para el Jefe de Operaciones.

## **RF-08 · Bloqueo de Edición por Cambio de Estado**
Una vez el Jefe de Operaciones actualice el estado de un lote, el registro queda bloqueado para el operario. A partir de ese momento, solo el Jefe de Operaciones puede realizar modificaciones sobre ese lote.

# **5. Requerimientos No Funcionales**
## **RNF-01 · Seguridad y Autenticación**
- Acceso al sistema mediante usuario y contraseña.
- Sesión con tiempo de expiración automático por inactividad.
- Contraseñas almacenadas con hash seguro (nunca en texto plano).

## **RNF-02 · Trazabilidad de Acceso — Log de Auditoría**
El sistema debe registrar todas las acciones clasificadas en tres categorías:

|**Categoría**|**Ejemplos de acciones registradas**|
| :-: | :-: |
|Operativo|Registro de lote, edición de campos, adjunto de certificado, descarga de Excel.|
|Administrativo|Cambio de estado, bloqueo de registro, configuración de listas y predeterminados.|
|Gerencial|Consulta de historial de cambios, gestión de usuarios, acceso a logs.|

## **RNF-03 · Disponibilidad**
El sistema debe estar disponible las 24 horas del día, los 7 días de la semana, soportando la operación continua en turnos rotativos.

## **RNF-04 · Retención de Datos**
Los registros de lotes, historial de cambios y logs de auditoría deben conservarse por un mínimo de 2 años, alineado con los estándares regulatorios de exportación aplicables.

## **RNF-05 · Rendimiento**
- Consulta de historial de un lote: respuesta en menos de 3 segundos.
- Carga del módulo principal: menor a 2 segundos en condiciones normales de operación.

## **RNF-06 · Almacenamiento de Archivos**
- Los certificados sanitarios deben adjuntarse exclusivamente en formato PDF.
- Sin restricción de tamaño por archivo.
- Los archivos deben almacenarse de forma segura y vinculados permanentemente al lote correspondiente.

## **RNF-07 · Usabilidad**
La interfaz debe ser operable desde navegador web sin instalación adicional de software en los equipos de los usuarios.

# **6. Resumen de Requerimientos**

|**Código**|**Nombre**|**Tipo**|**Prioridad**|
| :-: | :-: | :-: | :-: |
|RF-01|Registro de despacho de lote|Funcional|Alta|
|RF-02|Consulta de historial por lote|Funcional|Alta|
|RF-03|Unicidad e identificador de lote|Funcional|Alta|
|RF-04|Estado del lote|Funcional|Alta|
|RF-05|Exportación a Excel|Funcional|Media|
|RF-06|Gestión de valores predeterminados|Funcional|Media|
|RF-07|Historial de cambios por lote|Funcional|Alta|
|RF-08|Bloqueo de edición por cambio de estado|Funcional|Alta|
|RNF-01|Seguridad y autenticación|No Funcional|Alta|
|RNF-02|Log de auditoría|No Funcional|Alta|
|RNF-03|Disponibilidad 24/7|No Funcional|Alta|
|RNF-04|Retención de datos|No Funcional|Media|
|RNF-05|Rendimiento|No Funcional|Media|
|RNF-06|Almacenamiento de archivos|No Funcional|Alta|
|RNF-07|Usabilidad web|No Funcional|Alta|


*Documento generado para uso interno de Antillana S.A.S. — Clasificación: Confidencial*
Confidencial
