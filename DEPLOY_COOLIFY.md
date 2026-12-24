# Deploy de Simple ARCA en Winston con Coolify

## Resultado esperado

Coolify construye y mantiene dos servicios desde [compose.yaml](compose.yaml):

- `bot`, con la Mini App detrás del proxy HTTPS de Coolify, sin publicar puertos en el host.
- `portal-worker`, con los puertos de host `8091` y `6080` ligados únicamente a la
  IP de Tailscale de `winston`. Dentro del contenedor, el formulario conserva `8090`.

La Mini App y su pantalla de confirmación WebAuthn comparten el dominio público.
La autorización de altas y recuperaciones, el formulario de clave fiscal y noVNC
quedan en el tailnet. La clave fiscal se envía directamente a `portal-worker`.

## Activar la Mini App en la instalación existente

1. Usar la aplicación existente de Simple ARCA y `compose.yaml`. Conservar los
   secretos, los volúmenes `tax_data` y `portal_state` y una sola réplica del bot.
   Tomar un backup consistente de SQLite antes del deploy. El arranque agrega
   `passkeys` y `passkey_flows` a la base existente de forma idempotente.
2. En las variables de producción, configurar `MINIAPP_URL=https://arca.fortu.beer`
   en runtime. Mantener los IDs privados positivos en `BOT_ALLOWED_CHAT_IDS`.
   Revisar por separado `INVOICE_EMISSION_CHAT_IDS` e `IIBB_PAYMENT_CHAT_IDS`.
   Mantener `ARCA_ENROLLMENT_ENABLED=true`, `ARCA_ENROLLMENT_ALLOW_TAILSCALE_HTTP=true`,
   `TAILSCALE_BIND_IP=100.75.19.73`, `ARCA_ENROLLMENT_HOST_PORT=8091` y
   `ARCA_ENROLLMENT_BASE_URL=http://winston.mandrill-piano.ts.net:8091`.
   El mismo origen privado debe llegar a los dos contenedores.
   En Winston, verificar el mapeo privado indicado abajo y agregar
   `ARCA_ENROLLMENT_TRUST_DOCKER_GATEWAY=true` en runtime antes del redeploy.
3. En **Domains → Add domain**, elegir **Service** `bot`, **Protocol** `https`,
   **Domain** `arca.fortu.beer`, **Port** `8080` y **Path** vacío. Si se usa un
   solo campo, ingresar `https://arca.fortu.beer:8080`.
   [Coolify usa ese puerto para llegar al contenedor](https://coolify.io/docs/knowledge-base/domains).
   El servicio `bot` declara `8080` en `expose` sin publicarlo en el host.
   Si Coolify aún tiene el Compose anterior y avisa **Unrecognized internal port**,
   se puede confirmar **Use This Port Anyway** para `bot` en `8080` con la imagen
   que incluye la Mini App. Mantener `MINIAPP_URL` sin puerto.
   El acceso público usa HTTPS en 443. Verificar DNS hacia el proxy de Winston y
   TLS válido. Dejar **Domains** de **portal-worker** vacío. Mantener desactivado
   **Connect to Predefined Network**.
4. Guardar el dominio y hacer redeploy tras configurar la variable de producción.
   Si `MINIAPP_URL` está vacía, el bot puede estar `healthy` en modo comandos
   sin escuchar en `8080`. El bot registra **Abrir app** en cada chat
   autorizado al arrancar. No requiere cambiar BotFather. Esperar ambos servicios
   en `healthy` y comprobar que el bot no reporte errores de menú ni de polling.
5. Validar sin emitir comprobantes ni enviar pagos. Desde fuera de Tailscale,
   `curl -fsS https://arca.fortu.beer/health` debe devolver `{"ok": true}`.
   Abrir la raíz en un navegador común debe mostrar **Acceso privado** sin datos
   fiscales. Un POST sin firma debe responder 401 con este control:

   ```sh
   curl -sS -o /dev/null -w '%{http_code}\n' https://arca.fortu.beer/api \
     -H 'Origin: https://arca.fortu.beer' -H 'Content-Type: application/json' \
     -d '{"action":"state"}'
   ```

6. En el chat autorizado, entrar por **Abrir app**. Revisar Inicio, Pagos, una
   factura existente, Categoría y Cuenta. Si hay una cuota pendiente, probar
   **Consultar importe de hoy** y cancelar la cotización sin tocar **Generar VEP**.
   Revisar que el formulario privado siga usando el nombre de Tailscale.

El backend [valida los datos firmados por Telegram](https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app)
en cada solicitud a `/api`. Después de 30 minutos hay que cerrar y volver a abrir la app.
No registrar encabezados de autorización ni cuerpos en el proxy. Evitar reglas
de caché, redirecciones de dominio o desafíos de navegador en esta ruta.

### Si el dominio devuelve HTTP 530 con el código 1033

Antes del deploy, verificar que Winston esté online en Tailscale y que el
[túnel de Cloudflare tenga un conector activo](https://developers.cloudflare.com/support/troubleshooting/http-status-codes/cloudflare-1xxx-errors/error-1033/).
Si el túnel está activo, revisar que el DNS de `arca.fortu.beer` apunte a ese
túnel y que el destino sea el proxy de Coolify. Mantener el portal privado fuera
del túnel. Después del deploy, repetir el control de `/health` por HTTPS y el
control de acceso a `/api` antes de registrar la primera passkey.

## Alta y recuperación de passkeys

El bot usa Waitress detrás del proxy y `fido2` de Yubico para verificar WebAuthn.
El RP ID es `arca.fortu.beer`. No hace falta una API key ni una cuenta en Yubico.
El portal privado sigue en el listener de Tailscale ya instalado en Winston, sin
agregar un dominio, un sidecar ni puertos nuevos. Limitar el acceso a Winston por
TCP 8091 en las ACL de Tailscale a los dispositivos o usuarios de confianza.

1. Con Tailscale conectado, entrar desde el chat autorizado en **Abrir app →
   Cuenta → Seguridad → Activar passkey**. Abrir el enlace privado en el dispositivo
   donde se va a registrar. El enlace dura cinco minutos.
2. Comprobar que el ID parcial coincida y tocar **Autorizar en este navegador**.
   El portal entrega un permiso de un solo uso válido por tres minutos. No copiar
   ni reenviar los enlaces. Si devuelve 403, revisar el acceso privado del worker
   con la prueba de abajo. Generar un enlace nuevo si pasaron cinco minutos.
3. Seguir a **Continuar con el registro**. En `https://arca.fortu.beer/passkey`,
   tocar **Crear passkey** y luego **Verificar y activar** con la misma clave.
   Usar un navegador con WebAuthn, por ejemplo Safari en el iPhone. El sistema
   puede pedir Face ID, huella o código del dispositivo. Volver a Telegram y tocar
   **Ya registré mi passkey**. Verificar que figure el alta después de reabrir la app.
4. Desconectar Tailscale. Comprobar que las consultas sigan disponibles, que el
   enlace privado sea inaccesible y que **Agregar otra passkey** solicite
   verificación. Se puede cancelar ahí sin emitir nada. En el dominio público
   abrir `/passkey` sin permiso debe mostrar un enlace inválido, sin datos.
5. Para recuperar el acceso, usar **Perdí el acceso a mis passkeys** con Telegram
   autorizado y Tailscale. Repetir el registro. Se reemplazan todas las claves
   anteriores únicamente cuando se verifica la nueva, en la misma transacción.
   No usar recuperación como prueba de deploy.

Los desafíos para emitir, generar VEP, desconectar la cuenta y administrar
passkeys duran 60 segundos desde que se inicia la autorización. Abrir el navegador
y volver a la Mini App antes del vencimiento. Se admite una autorización pendiente
por chat. Iniciar otra invalida la anterior. Sin passkeys siguen disponibles las
consultas y la preparación de borradores. No se emite desde el navegador externo.
La única excepción para reemplazar claves perdidas es la recuperación privada.

### Validar el acceso privado detrás de Docker

Por defecto, `/passkeys/` exige una conexión desde `100.64.0.0/10`. En Winston
comprobé que el tráfico de Tailscale llega al worker con la IP del gateway del
bridge. Con `ARCA_ENROLLMENT_TRUST_DOCKER_GATEWAY=true`, al iniciar, el worker
también admite esa IP exacta si detecta un único gateway privado y la configuración
del puerto publicado coincide con el origen privado. Mantiene la verificación de
`Host`, el `Origin` del POST, el rechazo de headers de proxy y el permiso de un solo uso.

El gateway no identifica al dispositivo. Con esta opción se confía en el host y
en su control de acceso. Verificar que Docker publique el portal únicamente en
`100.75.19.73:8091`, que sólo se pueda entrar por Tailscale y que ningún proxy,
túnel o ruta de otra red permita llegar al portal. [Docker advierte sobre el
acceso desde otras interfaces si el host reenvía tráfico](https://docs.docker.com/engine/network/port-publishing/#gateway-modes).
Si no se puede garantizar el aislamiento, dejar la opción en `false` y hacer redeploy.

Antes de habilitarla, abrir `http://100.75.19.73:8091/health` desde el teléfono.
Debe responder `ok` con Tailscale y dejar de responder al desconectarlo. Probar
desde la LAN de Winston además de los datos móviles. Usar la IP para que un fallo
de DNS no se confunda con una restricción de red. Si responde sin Tailscale,
revisar el firewall del host antes de continuar.

Después del deploy, buscar `Alta de passkeys por Tailscale y gateway de Docker`
en el log de `portal-worker`. Desde un cliente con Tailscale, probar con un token ficticio.

```sh
curl --noproxy '*' --max-time 8 -sS -o /dev/null -w '%{http_code}\n' \
  http://winston.mandrill-piano.ts.net:8091/passkeys/AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA
```

Se espera `410` porque pasó el control de red y el token no existe. Un `403`
indica que falló el control de acceso antes de consultar el token. Desde fuera
de Tailscale el portal debe ser inaccesible. No usar un enlace real en la consola.

Conservar el mismo hostname. Un cambio de RP ID requiere registrar nuevas claves.
Una passkey sincronizada puede estar en más de un dispositivo. Eliminarla en
Simple ARCA revoca ese registro para todos ellos. Restaurar un backup antiguo
puede restaurar claves revocadas. Revisar las claves antes de reabrir el acceso.

## Requisitos previos

- Tailscale activo en la VPS y en el dispositivo al abrir el formulario privado o noVNC.
- Una IP de la VPS dentro de `100.64.0.0/10` o su nombre completo `*.ts.net`.
- Repositorio accesible desde Coolify.
- Certificado y clave de producción de ARCA que formen el mismo par.
- Clave Fernet estable para cifrar credenciales y tickets.

El certificado actual vence el 04/08/2028. Programar su renovación con anticipación.

## Winston verificado

Inspección de sólo lectura realizada el 06/08/2026:

- host: `winston.mandrill-piano.ts.net`;
- IP de Tailscale: `100.75.19.73`;
- Coolify: `4.1.2`;
- Docker: `29.6.1`; Docker Compose: `5.3.1`;
- arquitectura: `x86_64`;
- puertos libres para el proyecto: `6080` y `8091`;
- `8090` está ocupado por Beszel en todas las interfaces y no debe utilizarse;
- Tailscale Serve y Funnel: sin configuración;
- capacidad disponible: 424 GB de disco y 12 GB de memoria al momento del control.

La publicación `IP:host:contenedor` está soportada por Compose en Coolify para
los puertos privados de `portal-worker`.

## Compose en Coolify

Configurar [compose.yaml](compose.yaml) como único archivo Compose. No usar
[compose.local.yaml](compose.local.yaml): contiene un bind mount pensado sólo para el
Mac de desarrollo.

El Compose de producción:

- no usa rutas del checkout ni del equipo local;
- usa los volúmenes nombrados `tax_data` y `portal_state`;
- ejecuta la aplicación como UID/GID `10001` definidos en las imágenes;
- guarda secretos de ejecución en un `tmpfs` con modo `0700`;
- limita los logs de cada contenedor a tres archivos de 10 MB;
- incluye healthchecks para ambos servicios;
- no declara redes personalizadas ni nombres fijos de contenedor.

## Variables sensibles y botón `Lock`

Estas cuatro variables contienen secretos:

| Variable | Contenido |
|---|---|
| `TELEGRAM_BOT_TOKEN` | Token vigente de BotFather |
| `SESSION_ENCRYPTION_KEY` | Contenido exacto de `session_encryption.key` |
| `ARCA_CERTIFICATE_B64` | Certificado de producción codificado en base64 |
| `ARCA_PRIVATE_KEY_B64` | Clave privada de producción codificada en base64 |

Para copiarlos desde macOS sin incluir accidentalmente el símbolo `%` del prompt de
zsh, ejecutar cada comando por separado y pegar inmediatamente el portapapeles en la
variable correspondiente de Coolify:

```bash
base64 < secrets/simplearcaprod_7d17b50e91a73602.crt | tr -d '\n' | pbcopy
base64 < secrets/simplearcaprod.key | tr -d '\n' | pbcopy
```

El valor pegado debe contener únicamente caracteres base64. No debe terminar en `%`:
ese carácter es el prompt de zsh, no forma parte del certificado ni de la clave.

No pegar esos valores en el repositorio, logs, Telegram ni documentación. Durante el
arranque se escriben en `/run/contador-secrets`, que es memoria temporal, con modo
`0600`. El entrypoint elimina las variables del entorno antes de ejecutar Python.

En la vista normal de Coolify, para cada una de las cuatro:

1. pegar el valor únicamente en **Production Environment Variables**;
2. desmarcar `Available at Buildtime`;
3. dejar marcado `Available at Runtime`;
4. dejar `Is Multiline?` e `Is Literal?` desmarcados;
5. presionar `Update`;
6. comprobar el valor y, cuando la primera instalación funcione, presionar `Lock`.

`Lock` es irreversible desde la interfaz: si después hay que rotar o corregir el
secreto, se elimina la variable y se vuelve a crear. El icono del ojo sólo oculta o
muestra temporalmente el campo; no equivale a bloquearlo.

No activar `Use Docker Build Secrets`. Esa opción es para secretos que necesita el
proceso de construcción; esta aplicación sólo los necesita al ejecutarse. Las demás
variables del proyecto tampoco necesitan `Available at Buildtime`: pueden quedar
únicamente con `Available at Runtime`.

No cargar valores en **Preview Deployments Environment Variables**: este proyecto no
usa despliegues de preview y no debe existir una segunda instancia con el mismo token
de Telegram.

## Variables obligatorias

| Variable | Valor esperado |
|---|---|
| `BOT_ALLOWED_CHAT_IDS` | Chat personal autorizado |
| `MINIAPP_URL` | `https://arca.fortu.beer` |
| `INVOICE_EMISSION_CHAT_IDS` | Chat autorizado para emitir |
| `IIBB_PAYMENT_CHAT_IDS` | Chat autorizado para generar VEP provinciales |
| `CCMA_CHAT_IDS` | Chat que sincroniza portales |
| `ARCA_ENVIRONMENT` | `production` |
| `ARCA_OPERATOR_CUIT` | CUIT operador del certificado |
| `ARCA_CERTIFICATE_ALIAS` | Alias registrado en ARCA |
| `ARCA_WSFE_POINT_OF_SALE` | `2` |
| `INVOICE_ISSUER_IIBB` | Número de Ingresos Brutos del emisor |
| `TAILSCALE_BIND_IP` | `100.75.19.73` |
| `ARCA_ENROLLMENT_HOST_PORT` | `8091` |
| `CCMA_NOVNC_HOST_PORT` | `6080` |
| `ARCA_ENROLLMENT_BASE_URL` | `http://winston.mandrill-piano.ts.net:8091` |
| `ARCA_ENROLLMENT_ALLOW_TAILSCALE_HTTP` | `true` |
| `ARCA_ENROLLMENT_TRUST_DOCKER_GATEWAY` | `true` en el portal privado de Winston |

La aplicación rechaza HTTP si la URL no es localhost, una IP del rango de Tailscale o
un nombre terminado en `.ts.net`. La bandera no habilita HTTP arbitrario.

## Variables operativas

Los valores por defecto son adecuados para la instalación personal:

```env
CCMA_ENABLED=true
CCMA_SYNC_INTERVAL_SECONDS=21600
CCMA_SNAPSHOT_TTL_SECONDS=86400
CCMA_BROWSER_HEADLESS=true
ARCA_SETI_ENABLED=true
ARCA_SETI_SNAPSHOT_TTL_SECONDS=86400
SANTA_FE_IIBB_ENABLED=true
SANTA_FE_IIBB_SNAPSHOT_TTL_SECONDS=86400
IIBB_PAYMENTS_ENABLED=true
IIBB_PAYMENT_CHAT_IDS=CHAT_PERSONAL
AUTOMATIC_MONITOR_ENABLED=true
AUTOMATIC_MONITOR_CHECK_SECONDS=300
AUTOMATIC_AUTH_REMINDER_SECONDS=86400
AUTOMATIC_SYNC_INTERVAL_SECONDS=21600
ARCA_OFFICIAL_SNAPSHOT_TTL_SECONDS=129600
ARCA_CATEGORY_LIMITS_REFRESH_SECONDS=86400
ARCA_ENROLLMENT_ENABLED=true
ARCA_ENROLLMENT_HOST_PORT=8091
CCMA_NOVNC_HOST_PORT=6080
LOG_LEVEL=INFO
```

Para el acceso de emergencia configurar:

```env
CCMA_LOGIN_URL=http://winston.mandrill-piano.ts.net:6080/vnc.html?autoconnect=true&resize=scale
```

No definir `TAX_MONITOR_DB`, `CCMA_SESSION_DIR`, `ARCA_ENROLLMENT_BIND` ni
`ARCA_ENROLLMENT_PORT` en Coolify: el Compose fija sus rutas y puertos internos.

## Persistencia y copias de seguridad

`tax_data` contiene `/data/tax_monitor.sqlite3`: identidad, snapshots, historial
mensual verificado, facturas, VEP provinciales, sus PDFs oficiales, auditoría,
notificaciones y tickets cifrados.

`portal_state` contiene las credenciales cifradas y el estado renovable de los
navegadores. Para restaurar el acceso sin repetir el alta se necesitan conjuntamente:

1. ambos volúmenes;
2. el mismo `SESSION_ENCRYPTION_KEY`;
3. el certificado y la clave de producción vigentes.

Configurar backups de ambos volúmenes desde Coolify. Antes de migrar datos, detener
los dos servicios para obtener una copia consistente. No copiar únicamente el archivo
SQLite mientras el bot está escribiendo.

### Primer arranque

En un volumen `tax_data` vacío, ambos servicios ejecutan una inicialización
idempotente que crea `/data/tax_monitor.sqlite3` y todas sus tablas. La base no se
versiona ni se descarga desde Git. La inicialización no crea clientes, plantillas,
facturas, CUIT ni importes personales.

No se precargan credenciales, sesiones, snapshots tributarios, mensajes, pagos, VEP,
borradores ni auditoría del Mac. Las consultas oficiales vuelven a obtener el estado
actual. Al verificar el CUIT, la Mini App ofrece el enlace para guardar nuevamente la clave fiscal
en el volumen `portal_state`.

### Importación inicial del historial

WSFE no lista las facturas anteriores de otros puntos de venta. Para que la proyección
de categoría sea completa, se importan una sola vez los totales mensuales verificados.
El archivo es privado, no se copia a la imagen ni se guarda en Git. Formato:

```json
{
  "source": "ARCA_COMPROBANTES_VERIFICADOS_YYYY-MM-DD",
  "months": [
    {"period": "2026-01", "total": "0.00"},
    {"period": "2026-02", "total": "123456.78"}
  ]
}
```

Hay que incluir también los meses cerrados sin facturación con total `0`. La importación
rechaza el mes en curso o meses futuros y valida períodos, duplicados, importes no
negativos y precisión de centavos; repetirla actualiza los mismos meses y nunca los
suma dos veces.

Después de verificar el CUIT, colocar temporalmente el JSON dentro del volumen
`tax_data` como `/data/monthly-billing-history.json` y ejecutar desde la terminal del
servicio `bot`:

```bash
python -m contador_ai --chat-id CHAT_ID \
  --import-monthly-billing /data/monthly-billing-history.json
```

Debe responder `Meses importados: N`. Borrar luego ese JSON temporal y abrir
**Categoría**. La fuente de verdad queda en SQLite. Las facturas que emita el bot se
incorporan solas y los totales mensuales importados prevalecen para su mismo mes, por
lo que no hay doble conteo.

El último mes importado es el corte entre el historial manual y el seguimiento por
WSFE. Desde el mes siguiente, el sistema también registra como completos los meses sin
facturas. No volver a emitir por el punto manual después de ese corte: esas facturas no
aparecen en WSFE y harían incompleta la proyección.

## Red y formulario privado

El host publica:

- `100.75.19.73:8091` → formulario privado, contenedor `8090`;
- `100.75.19.73:6080` → noVNC de diagnóstico.

No abrir esos puertos en la interfaz pública, no usar Tailscale Funnel y no asignarles
un dominio de Coolify. El contenedor escucha en `0.0.0.0`, pero Docker sólo publica en
la IP indicada por `TAILSCALE_BIND_IP`.

La URL que entrega la Mini App contiene un token aleatorio de un solo uso.
El CUIT y la clave fiscal se envían desde el navegador directamente al worker a través
del tailnet.

Antes de abrir el enlace desde el iPhone, confirmar que Tailscale esté conectado.

## Guía rápida de variables

La plantilla [config.coolify-winston.env.example](config.coolify-winston.env.example)
contiene exactamente las variables de este host. En Coolify:

1. copiar sus variables en `Environment Variables`;
2. reemplazar `CHAT_ID` por el mismo chat configurado localmente;
3. reemplazar los cuatro secretos y también `REEMPLAZAR_CUIT` y
   `REEMPLAZAR_NUMERO_IIBB`;
4. dejar todas las variables sólo en `Available at Runtime` y, después del primer
   despliegue correcto, usar `Lock` únicamente en los cuatro secretos;
5. guardar y volver a renderizar el Compose antes de desplegar.

Coolify puede no crear automáticamente las variables que sólo aparecen en la sección
`ports` del Compose. Si faltan `TAILSCALE_BIND_IP`,
`ARCA_ENROLLMENT_HOST_PORT` o `CCMA_NOVNC_HOST_PORT`, agregarlas con `+ Add` o desde
`Developer view` usando los valores de la plantilla. Deben existir en Production,
únicamente en Runtime y no deben bloquearse con `Lock`.

No cargar en Coolify `TAX_MONITOR_DB`, `CCMA_SESSION_DIR`,
`SESSION_ENCRYPTION_KEY_FILE`, `ARCA_CERTIFICATE_PATH`, `ARCA_PRIVATE_KEY_PATH`,
`ARCA_ENROLLMENT_BIND`, `ARCA_ENROLLMENT_PORT` ni `DISPLAY`: sus valores internos ya
están fijados por el Compose y las imágenes.

El contenedor convierte `SESSION_ENCRYPTION_KEY` en un archivo temporal al arrancar.
Por eso `SESSION_ENCRYPTION_KEY_FILE` debe quedar sin configurar en Coolify. Si se
cargan ambas fuentes, el healthcheck del bot falla con el mensaje
`Configurar sólo SESSION_ENCRYPTION_KEY o SESSION_ENCRYPTION_KEY_FILE`.
El Compose de producción ya no pasa la variable de archivo; el override local es el
único que la configura para leer `secrets/session_encryption.key`.

## Primer despliegue

1. Confirmar que esta versión esté confirmada y publicada en la rama que leerá
   Coolify.
2. Detener la instalación local antes de iniciar la de la VPS. Dos procesos usando el
   mismo token de Telegram producen conflictos de `getUpdates` y podrían repartir los
   mensajes entre instalaciones:

   ```bash
   docker compose -f compose.yaml -f compose.local.yaml --profile portal stop bot portal-worker
   ```

3. Crear la aplicación Docker Compose en Coolify.
4. Elegir el repositorio y la rama que contengan esta versión, usando únicamente
   `compose.yaml`.
5. Cargar las variables de la plantilla y marcar los cuatro secretos.
6. Configurar el dominio únicamente en `bot` como se indica arriba.
7. Desplegar ambos servicios.
8. Esperar que `bot` y `portal-worker` estén `healthy`.
9. En una instalación nueva, tocar **Abrir app**, ingresar el CUIT y tocar **Verificar CUIT**.
10. Abrir el formulario privado mediante Tailscale y confirmar que el alta termine en “Acceso
    guardado”. El worker debe actualizar las fuentes inmediatamente y Telegram debe
    avisar que la cuenta quedó lista.
11. Si se necesita la proyección histórica, realizar la importación mensual privada
    explicada arriba.
12. Revisar **Inicio**, **Categoría** y **Facturas**. Verificar Monotributo, Ingresos
    Brutos y que la proyección indique el número esperado de meses cubiertos.
13. Abrir **Pagos** y comprobar que el botón de generación sólo aparece en el
    chat autorizado. No confirmar la generación durante una prueba de despliegue.

Una instalación nueva no copia automáticamente la base SQLite ni las credenciales
cifradas del Mac. No migrarlas durante el primer despliegue: volver a vincular la
cuenta es más seguro. Si luego se necesita conservar auditoría local, realizar una
migración separada con ambos servicios detenidos y la misma clave Fernet.

## Verificaciones

Desde el repositorio, antes de desplegar:

```bash
./scripts/deployment_preflight.sh
.venv/bin/python -m unittest discover -s tests
```

En la VPS, el healthcheck interno del portal consulta `http://127.0.0.1:8090/health`.
El bot valida SQLite y, con la Mini App activa, `http://127.0.0.1:8080/health`. Los endpoints de salud no contienen
datos personales ni secretos.

Si un build se cancela mientras Playwright descarga Chromium, esperar a que Coolify
termine de cerrar el contenedor auxiliar antes de iniciar otro. Dos builds superpuestos
pueden dejar a BuildKit rechazando la segunda sesión con `only one connection allowed`;
cuando no queda ningún build activo y `docker buildx inspect default --bootstrap`
informa `running`, un redeploy limpio puede reutilizar la caché y continuar.

## Actualización y rollback

Si ya existen passkeys, el bot detiene el arranque sin `MINIAPP_URL` para evitar
que el menú anterior permita emitir sin verificación. Conservar el origen y
volver a una versión compatible con passkeys. Si todavía no hay una versión
compatible, detener el bot y quitar el dominio hasta corregir el problema.
No restaurar una imagen con emisión por comandos mientras se exige verificación.
Conservar ambos volúmenes y la clave de cifrado.

Una actualización normal reconstruye las imágenes y conserva ambos volúmenes. Antes
de una versión con cambios de esquema, tomar backup. Para volver atrás, desplegar la
imagen o commit anterior sin eliminar volúmenes. Nunca usar “delete volumes” como
parte de un redeploy o rollback.
