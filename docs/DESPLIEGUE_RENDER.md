# Pizza Pronto Italiana en Render con Supabase

Render ejecuta React y la API Flask en una misma URL. Supabase conserva usuarios, roles, catálogo, pedidos, inventario, pagos, recetas, auditoría, perfiles e imágenes subidas en PostgreSQL. Las imágenes nuevas se guardan en la tabla `archivos_subidos`. El catálogo conserva también las imágenes incluidas en la compilación del frontend.

Las cuentas del sistema se consultan en la tabla `usuarios` del editor de tablas de Supabase. La API de Pizza Pronto gestiona el inicio de sesión y los permisos de administración, cocina, caja, mesero y cliente. Las contraseñas se almacenan como hashes.

## 1. Crear la base en Supabase

1. Crea un proyecto en Supabase y conserva su contraseña de base de datos.
2. Abre **Connect → Session pooler**. Copia la cadena PostgreSQL del puerto **5432**.
3. Sustituye `[YOUR-PASSWORD]` por la contraseña de la base. Si incluye caracteres como `@`, `#` o `%`, usa su codificación para URL.
4. Esa cadena será el valor privado de `DATABASE_URL`. La aplicación selecciona Psycopg 3 y exige SSL para conexiones remotas.

La conexión de sesión permite acceder desde redes IPv4. Copia los parámetros de usuario y servidor del panel de Supabase. El programa utiliza bloqueos de sesión durante la inicialización, por lo que requiere **Session pooler** en el puerto 5432. [Conexiones PostgreSQL de Supabase](https://supabase.com/docs/guides/database/connecting-to-postgres)

## 2. Trasladar los datos que ya tienes en tu PC

Ejecuta este paso antes de arrancar la aplicación contra la base nueva. El destino debe estar vacío de datos de Pizza Pronto. La importación conserva identificadores, roles y contraseñas de las cuentas existentes.

1. Detén el backend local con **Ctrl+C** para completar el traslado con una base estable.
2. Abre PowerShell en la carpeta del proyecto.
3. Instala las dependencias e introduce la conexión de forma privada.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$supabaseConnection = Read-Host "Cadena PostgreSQL de Supabase" -AsSecureString
$env:DATABASE_URL = [System.Net.NetworkCredential]::new("", $supabaseConnection).Password
.\.venv\Scripts\python.exe -m backend.migrate_to_supabase --confirm-import
```

El comando utiliza `instance/pizza_pronto.db` y `backend/uploads`. También admite `--source RUTA_AL_SQLITE` y `--uploads RUTA_A_IMAGENES`. Comprueba los conteos, traslada las fotos y ajusta las secuencias para los registros nuevos. Un error revierte la importación. Los archivos de origen se conservan.

Para trasladar datos registrados en el servicio actual de Render, descarga antes un ZIP desde **Panel admin → Respaldos**. Extrae su archivo `database.sqlite3` y su carpeta `uploads`, y pásalos al comando con `--source` y `--uploads`.

Si el administrador conserva la contraseña inicial antigua, establece una contraseña privada de al menos 12 caracteres antes de poner el servicio en producción.

```powershell
$adminPassword = Read-Host "Nueva contraseña del administrador, mínimo 12 caracteres" -AsSecureString
$env:PIZZA_PRONTO_ADMIN_PASSWORD = [System.Net.NetworkCredential]::new("", $adminPassword).Password
.\.venv\Scripts\python.exe -m backend.maintenance set-admin-password
```

Si cambiaste el correo del administrador desde su perfil, configura también `PIZZA_PRONTO_ADMIN_EMAIL` con ese correo antes de ejecutar el comando. Cambiar esta contraseña invalida las sesiones anteriores de esa cuenta.

Para volver a usar SQLite en esa terminal, elimina la variable de la sesión.

```powershell
Remove-Item Env:DATABASE_URL
```

## 3. Configurar Render

Publica los archivos actualizados del proyecto en el repositorio conectado a Render. La raíz debe contener `backend`, `frontend`, `requirements.txt` y `render.yaml`.

Puedes usar **New → Blueprint** con `render.yaml`, que declara un servicio de plan Free. También puedes configurar un **Web Service** manual de tipo **Python**.

Si tu servicio ya existe en Render, abre **Environment**, agrega las variables indicadas y publica el código actualizado con **Manual Deploy → Deploy latest commit** después de completar la importación.

| Campo | Valor |
| --- | --- |
| Root Directory | Vacío si `backend` está en la raíz |
| Build Command | `pip install -r requirements.txt && npm ci && npm ci --prefix frontend --include=dev && npm run build --prefix frontend` |
| Start Command | `python -m backend.serve` |
| Health Check Path | `/api/health` |

En **Environment**, configura estos valores privados.

| Variable | Valor |
| --- | --- |
| `DATABASE_URL` | Cadena **Session pooler** de Supabase, puerto 5432 |
| `PIZZA_PRONTO_ENV` | `production` |
| `PIZZA_PRONTO_SECRET_KEY` | Clave aleatoria de al menos 32 caracteres. El Blueprint la genera |
| `PIZZA_PRONTO_ADMIN_PASSWORD` | Contraseña inicial de administración, mínimo 12 caracteres |
| `PIZZA_PRONTO_COCINA_PASSWORD` | Contraseña inicial de cocina, mínimo 12 caracteres |
| `PIZZA_PRONTO_CAJA_PASSWORD` | Contraseña inicial de caja, mínimo 12 caracteres |
| `PIZZA_PRONTO_MESERO_PASSWORD` | Contraseña inicial de mesero, mínimo 8 caracteres |
| `PYTHON_VERSION` | `3.12.11` |
| `NODE_VERSION` | `24` |

Conserva `PIZZA_PRONTO_SECRET_KEY` entre despliegues. La cadena de la base se utiliza exclusivamente en el backend. Las tablas de la aplicación tienen Row Level Security habilitada y se consultan mediante los permisos de la API.

Las variables de contraseña crean las cuentas que falten en una instalación nueva. Las cuentas importadas conservan sus credenciales y los cambios realizados desde Mi perfil.

Para restablecer la contraseña de una cuenta de cocina, caja o mesero ya importada, inicia sesión como administrador y utiliza **Personal → Nueva contraseña → Guardar**.

| Rol | Correo inicial |
| --- | --- |
| Administración | `pizzapronto@gmail.com` |
| Cocina | `cocina@pizzapronto.test` |
| Caja | `caja@pizzapronto.test` |
| Mesero | `pizzamesero@gmail.com` |

Render utiliza `PORT` para el servidor. El punto de entrada ya lo lee. Los datos de negocio y las imágenes subidas se guardan en Supabase entre reconstrucciones del servicio. [Despliegue Flask en Render](https://render.com/docs/deploy-flask), [Variables de entorno de Render](https://render.com/docs/configure-environment-variables)

## 4. Verificar el despliegue

1. Comprueba que `/api/health` devuelve HTTP 200.
2. Inicia sesión con administración, cocina, caja y mesero.
3. Registra un cliente y comprueba su fila en `usuarios`.
4. Guarda una foto desde Mi perfil y verifica su fila en `archivos_subidos`.
5. Toma un pedido de mesa, prepáralo en cocina, entrégalo con mesero y registra el pago desde caja.
6. Prueba una anulación confirmada y comprueba la devolución del stock.
7. Reinicia el servicio y comprueba que los datos siguen disponibles.

## Copias y recuperación

**Panel admin → Respaldos** exporta una instantánea de PostgreSQL e imágenes en el ZIP de recuperación del proyecto. El ZIP contiene una base SQLite portátil y se puede verificar desde el panel.

Descarga las copias para conservarlas fuera de la instancia de Render. Para trasladar una copia verificada a otro PostgreSQL vacío, utiliza `backend.migrate_to_supabase` con el archivo SQLite y la carpeta de imágenes extraídos. La gestión de las copias del proveedor se consulta por separado en el panel de Supabase.
