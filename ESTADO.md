# TrazaData — Estado del proyecto

Última actualización: 2026-11-14
Archivo principal: `app.py` (Streamlit). Base: `operations.db` (SQLite).

## Cómo ejecutar

```bash
streamlit run app.py
```

Debe ejecutarse **desde la carpeta del proyecto**: Streamlit lee `.streamlit/config.toml`
desde el directorio de trabajo.

## Acceso

- `AUTH_ENABLED = True` en `app.py` (línea ~32). **El login está activo**: sin sesión solo
  se ve la pantalla de acceso.
- Usuario administrador ya creado: `macjuliog@gmail.com` / `ANTILLANA2026` (rol `admin`).
- Poner esa línea en `False` vuelve a desactivar la pantalla de acceso (el código de
  autenticación es el mismo).
- Con el login activo, **Configuración → Usuarios** (alta de usuarios) solo la ve un `admin`.
- Contraseñas con PBKDF2-SHA256 (120 000 iteraciones + salt por usuario).

## Qué está implementado

### Rediseño visual (basado en la referencia Fikri)
- Tema claro por defecto en `.streamlit/config.toml` (`base = "light"`, acento `#12B76A`).
- **Toggle claro/oscuro** al final del sidebar, debajo de *Help & Support*, con icono
  semántico: luna en claro, sol en oscuro. Guarda `theme_mode` en la sesión.
- Sidebar sin bloque de marca: arriba está la tarjeta de usuario y `Salir`.
- Tablas propias (no `st.dataframe`) con avatares, píldoras y menú `⋯` por fila.

### Dashboard (resumen operativo)
- KPIs: **En tránsito**, **Llegan ≤ 7 días**, **En riesgo**, **Cumplimiento (OTIF)**.
- Tarjetas: *Llegadas y riesgo* (Gantt por envío), *Excepciones por tipo* (tarta + %),
  *Retraso por etapa* (barras), *Bandeja de hoy* (vencidos con días y responsable).
- Eliminados: Envíos creados, Resueltas hoy, Actividad semanal, Envíos por estado y el
  panel 2×2 de estado de excepciones, y los expanders *En riesgo / Asignado a mí / Notas*.

### Customer (directorio, referencia Fikri)
- Cabecera `Customer` + contador a la izquierda; a la derecha `⋯` (Ver envíos, Exportar
  listado CSV) y, **solo para `admin`**, el botón verde + Nuevo cliente.
- Barra de filtros tipo referencia: buscador (nombre/email/organización), y popovers
  `Organización`, `Etiquetas`, `Rol`, `Columnas` (gestiona columnas visibles) y `Ordenar`.
- Tabla con checkbox por fila, avatar + nombre, **Email**, **Teléfono**, **Fecha de alta**,
  **Organización** (icono con inicial), **Etiquetas**, **Tickets / Abiertos / Vencidos**,
  **Última act.**, estrella de favorito y menú `⋯` (Ver detalle, Editar cliente si admin,
  **Asignar ticket**). Las columnas llevan separación propia (16 px) para que las cabeceras
  cortas y los números no se peguen.
- **Favoritos primero**: la estrella (persistida en `settings.cust_favorites`) mueve la fila
  al principio de la lista sin alterar el resto del orden elegido.
- Conmutador **Lista | Organización**: la vista Organización agrupa por organización con
  totales de clientes, tickets y vencidos.
- Selección múltiple → barra con contador y **Exportar CSV** (con BOM para Excel).
- **Asignar ticket** (disponible para cualquier usuario con sesión): abre el formulario de
  ticket con **esa persona como responsable** preseleccionado. Sustituye al antiguo
  «Nuevo ticket» de Customer, que creaba el ticket sin responsable.
- **Alta y edición de clientes (solo `admin`)**: diálogos `Nuevo cliente` y `Editar cliente`
  que escriben en `contacts` (`email`, `phone`, `organization`, `role`). El nombre es la clave
  y no se puede renombrar; los duplicados se rechazan con aviso.
- **Teléfono solo con autorización**: en ambos diálogos, «Autorizó WhatsApp» está fuera del
  formulario y **el campo Teléfono queda deshabilitado hasta marcarlo** (el servidor tampoco
  lo guarda: sin consentimiento se conserva el que ya hubiera). Con la casilla marcada se
  registra `consent_at` (fecha del momento) y `consent_source='manual'`; al desmarcarla se
  revoca el consentimiento, pero **no se borra el teléfono** ya guardado. Si se marca
  WhatsApp sin teléfono, se pide el número antes de guardar.
- **Detalle del cliente** (menú `⋯` → Ver detalle), al estilo de la referencia:
  - Cabecera con `← Volver`, avatar, nombre y chips (rol, organización, **canal**).
  - Acciones: `⋯` (Editar cliente, Exportar cliente CSV) y **+ Asignar ticket**.
  - Columna izquierda `CUSTOMER DETAILS`: email, teléfono, organización, rol, cliente desde,
    **canal de comunicación**, consentimiento y métricas.
  - **Canal de comunicación**: una sola fila que engloba los canales autorizados, p. ej.
    `TrazaData · WhatsApp (preferido: WhatsApp)`. TrazaData (interno) siempre está; WhatsApp
    solo si hay consentimiento. Ya no se separan «WhatsApp» y «canal preferido».
  - Columna derecha: 4 KPIs (Tickets, Vencidos, Tiempo medio, Tiempo total), buscador y
    filtro por estado, y pestañas **Ticket / Actividad / Excepciones / Notas**. La pestaña
    Actividad mezcla tickets creados/cerrados, excepciones y notas del cliente.
- El listado sigue incluyendo a los responsables de tareas que no estén en `contacts` (se
  muestran vacíos y se crean al editarlos); se excluye `Sin asignar`.
- **Bug corregido**: `page_customers` estaba definida dos veces y `PAGE_FUNCS` enlazaba
  la vieja; ahora hay una sola definición antes del router.

### Knowledge Base (Analytics)
- Cabecera con acciones, 4 KPIs y tarjetas para timeline y barras.
- Sigue con contenido propio (no se vació) porque el usuario lo dejó pendiente.

### Ticket Workspace (el diferenciador)
- Cabecera con `← Volver`, ID + asunto + prioridad, y `Submit as Closed`.
- Pestañas segmentadas: Conversation / Task / Activity Logs / Notes.
- Hilo **multicanal en filas planas** (no burbujas): avatar, nombre, hora y chip de canal.
- Composer en tarjeta única: `WhatsApp | TrazaData`, selector **Para** (contactos), chip de
  canal en vivo, mensaje, `Enviar` y **`Opciones`** dentro de la tarjeta.
- `Opciones`: Crear tarea, Fusionar con otro ticket, Adjuntar envío al hilo, Fijar en sidebar.
- **Notas internas → tabla `notes`**; **WhatsApp → tabla `messages`** (contacto = destinatario).
- **WhatsApp es simulado**: el mensaje se registra con el chip "WhatsApp · simulado",
  no sale a ninguna red.
- Adjuntar envío: diálogo con selector de **cualquier** envío; evita duplicar el consecutivo.
- Panel derecho con secciones plegables (expanders): Agent Assigned, Envío, Excepción,
  Ticket Details.
- **Tareas hijas**: al crear una tarea desde el ticket se guarda `parent_id`, se publica
  un mensaje de sistema en el hilo, se registra en `audit` y en la lista aparece `↳ título`
  con tooltip "Creada desde TSK-XXXX". En la pestaña Task se listan las subtareas.

### Contactos con canal preferido y consentimiento (nuevo)
- Tabla `contacts`: `id, name, role ('client'|'team'), phone, phone_verified,
  whatsapp_enabled, preferred_channel ('whatsapp'|'trazadata'|'ambos'), consent_at,
  consent_source, created_at`. `name` es UNIQUE.
- **Siembra idempotente** en `init_db()` → `ensure_contacts_seed()`: crea un contacto por
  cada miembro de `team()` (`role='team'`) y por cada `shipments.customer` (`role='client'`).
  **No inventa teléfonos**: `phone=''`, `phone_verified=0`, `whatsapp_enabled=0`,
  `preferred_channel='trazadata'`.
- **Composer del Ticket Workspace**: el selector «Para» ya no es texto libre; lista los
  contactos (el cliente del envío primero) con la etiqueta
  `Nombre · cliente|equipo · WhatsApp autorizado|solo TrazaData`.
  - Sin consentimiento (`whatsapp_enabled=0`) **solo se ofrece TrazaData**, se muestra el
    aviso "🔒 WhatsApp deshabilitado: este contacto no autorizó WhatsApp" y el envío por
    WhatsApp queda bloqueado también en el servidor (validación al pulsar `Enviar`).
  - Con consentimiento se ofrecen ambos canales y el **canal por defecto** es el
    `preferred_channel` (`whatsapp`/`ambos` → WhatsApp; `trazadata` → TrazaData).
  - Cada destino recuerda su canal: la clave del widget incluye un hash del nombre
    (`_tw_slug`) y el `default` se recalcula al cambiar de contacto.
  - `_tw_send` sigue guardando el **nombre** del contacto en `messages.contact`.
- **Configuración → Contactos** (solo con sesión `admin`): sigue existiendo como segunda vía
  para teléfono, `phone_verified`, `whatsapp_enabled`, `preferred_channel` y el botón
  **Registrar consentimiento** / **Sincronizar con equipo y clientes**. La vía principal para
  el perfil y el consentimiento es ahora **Customer → Editar cliente**.

## Cambios de esquema

Añadidos (todos con `CREATE TABLE IF NOT EXISTS`, sin migración manual):

- `messages(id, ticket_id, channel, direction, author, contact, body, kind, ref_id, created_at, is_sample)`
- `audit(id, entity, entity_id, field, old, new, author, created_at)`
- `users(id, email UNIQUE NOCASE, name, password_hash, salt, role, active, created_at)`
- `contacts(id, name UNIQUE, role, email, organization, phone, phone_verified, whatsapp_enabled, preferred_channel, consent_at, consent_source, created_at)`

Columnas nuevas en `contacts`: `email` y `organization` (ALTER en `init_db`, por si la tabla
venía de la versión anterior). Columna nueva en `tasks`: `parent_id TEXT DEFAULT ''` (ALTER
en `init_db`). Clave nueva en `settings`: `cust_favorites` (JSON con los nombres favoritos).

## Decisiones y limitaciones conocidas

- **WhatsApp real** requiere Meta Cloud API o Twilio + webhook público. La simulación deja
  el modelo listo: bastaría sustituir `_tw_send` por la llamada HTTP y añadir el webhook.
  El consentimiento ya se modela, pero **no hay opt-out ni caducidad del consentimiento**.
- **Modo oscuro**: la app cambia sus variables `--ops-*`, pero los widgets nativos de
  Streamlit siguen el tema del servidor/navegador. Hay overrides en `DARK_UI` para inputs,
  selects, botones, expanders y popovers; las gráficas usan `configure(background="transparent")`.
  Puede quedar algún control nativo claro.
- **No hay "sin scroll con mensajes infinitos"**: el hilo usa `max-height` con tope
  (`clamp(200px, 100vh - 470px, 520px)`). Opciones futuras: paginar o colapsar días.
- `current_user` es el usuario logueado cuando el login está activo; con el login apagado
  queda como "Invitado" en el sidebar.
- Los adjuntos de envío se probaron a nivel de datos; el diálogo en navegador no se
  verificó de punta a punta.
- **Contactos**: un mismo nombre no puede ser cliente y equipo a la vez (`name` UNIQUE);
  si un cliente nuevo coincide con un miembro del equipo, prevalece el del equipo. Los
  clientes creados después del arranque aparecen en el composer como contacto sintético sin
  teléfono ni consentimiento hasta pulsar **Sincronizar** (o reiniciar). No hay borrado de
  contactos desde la UI.
- **Customer**: el alta y la edición de clientes son **solo para `admin`**; si se desactiva
  el login (`AUTH_ENABLED = False`) no hay `auth_role` y nadie ve esos botones. No se puede
  renombrar un cliente (`contacts.name` es la clave que usan las tareas como `assignee`).
  Editar un responsable que no estaba en `contacts` lo crea con esos datos. La estrella y la
  selección son de la vista, no un campo del modelo (los favoritos viven en `settings`).
  La columna Organización queda vacía para clientes hasta que se rellene; para el equipo se
  muestra «Antillana» sin guardarlo en la base.
- **Teléfono y consentimiento**: la regla «sin WhatsApp no hay teléfono» se aplica en
  `Nuevo cliente` y `Editar cliente`. La pantalla `Configuración → Contactos` (vía alterna,
  admin) todavía permite editar teléfono y consentimiento por separado; si se quiere una
  única vía, habría que retirarla. Revocar el consentimiento conserva el teléfono como
  histórico, no lo borra.
- **Layout de Customer**: 12 columnas en pantalla ancha. Si el ancho es reducido conviene
  ocultar columnas desde `Columnas` (Email/Teléfono/Alta son opcionales).

## Pendientes sugeridos

1. ~~**Contactos con canal preferido**~~ — **hecho** (ver sección de contactos).
2. **Instrumentar auditoría** en `update_task`, `_tk_transfer_dialog` y `_tk_merge_dialog`
   para que Activity Logs cuente la historia real (hoy solo registra cierre y subtareas).
   Sugerido: auditar también alta/baja de contactos y cambios de consentimiento.
3. ~~**Panel tipo "Customer details"**~~ — **hecho en parte**: el detalle del cliente ya tiene
   datos de contacto, consentimiento de WhatsApp y KPIs al estilo de la referencia. Quedan
   **seguidores (followers)** y **etiquetas manuales** del cliente, que necesitan modelo propio.
4. **Archivar/Eliminar ticket**: definir borrado lógico (`archived_at`) antes de implementar.
5. **Knowledge Base**: decidir si se vacía, se deja con KPIs + tabla de cálculo, o se quita del menú.
6. **Métricas de perecederos**: días en bodega de lotes sin envío y desviaciones de
   temperatura como tarjeta propia (el modelo ya lo permite).
7. **Consentimiento**: añadir `consent_revoked_at`, opt-out desde el composer y validación
   de formato/país del teléfono antes de habilitar WhatsApp.
8. **Customer**: borrado/archivado de clientes (`archived_at`), renombrado seguro (actualizar
   `tasks.assignee` en cascada), avatar/foto del cliente y acciones masivas más allá del CSV.
9. **Usuarios**: falta editar y desactivar usuarios existentes desde Configuración (hoy solo
   se crean); es el equivalente a lo que ya hace Customer con los clientes.

## Verificación disponible

Scripts de prueba en el workspace de desarrollo (no en este repo):
`test_pages.py` (10 rutas vía AppTest), `test_func.py` (filtros del listado),
`test_login.py` (login y credenciales), `test_v3.py` (canales), `t_parent.py` (parent_id),
`test_contacts.py` (tabla `contacts`, composer con/sin consentimiento, admin, envío real
simulado y separación `notes`/`messages`), `test_customers.py` (login activo, 10 rutas,
Customer admin/operador, alta y edición con la regla «sin WhatsApp no hay teléfono»,
consentimiento y revocación, duplicados, favoritos primero, detalle con canal de comunicación
y KPIs, y asignación de ticket a una persona).

>`py_compile` + AppTest de las 10 rutas en verde, incluidos `test_contacts.py` y
> `test_customers.py` sobre una copia de `operations.db`. La captura visual sigue pendiente:
> no hay navegador headless en el entorno, así que el acabado se validó por código y
> estructura, no por captura.

## Respaldos

- `app.py.bak-redesign` — antes del rediseño de Ticket/Customer/KB.
- `app.py.bak-redesign2` — antes del Dashboard operativo.
- `app.py.bak-contacts` — antes de contactos con canal preferido.
- `app.py.bak-customer` — antes del directorio de clientes con alta/edición.
- `app.py.bak-customer2` — antes de favoritos primero, asignar ticket y detalle nuevo.
- `app.py.bak-customer3` — antes de «canal de comunicación» y teléfono con consentimiento.
