# SENKAIMON REBORN · Django

Tienda en Django con SQLite. El catálogo, los departamentos, las condiciones, la disponibilidad, pedidos, inventario y opiniones se gestionan con registros de base de datos, no con listas de opciones compiladas en la web. El checkout registra un pedido con precios históricos y lo deriva a WhatsApp; no procesa pagos. El inventario se descuenta solo al confirmar un pedido que tenga control de existencias.

## Estructura

- `senkaimon/`: configuración, seguridad y rutas del proyecto.
- `store/models.py`: departamentos, categorías, campos técnicos y de pedido, productos, galerías, condiciones, disponibilidad, pedidos, historial, inventario, opiniones y contenido.
- `store/forms.py`: validación de categorías, departamentos, productos y contenido.
- `store/views/`: paquete modular (`public.py`, `admin_dashboard.py`, `admin_catalog.py`, `admin_operations.py`, `helpers.py`) para tienda, configurador, checkout y operaciones.
- `store/migrations/`: esquema y migraciones de datos.
- `templates/store/`: tienda, fichas, formularios y gestión.
- `frontend/src/`: sistema de diseño en Tailwind CSS v4 + módulos TypeScript (incluyendo escena 3D WebGL opcional en Three.js) compilados con Vite hacia `static/store/dist/`.
- `static/store/`: favicon, ilustraciones locales y bundles compilados en `dist/`.
- `db.sqlite3`: base de datos local; se excluye del control de versiones.
- `media/`: fotografías cargadas; se excluyen del control de versiones.

## Departamentos y categorías

Un departamento tiene código estable, nombre editable, orden, descripción, imagen y estado activo. Las categorías y productos tienen una relación protegida con el departamento. Categorías pueden tener una subcategoría directa; no se permiten niveles más profundos ni una categoría superior de otro departamento. Las referencias usadas por categorías y productos impiden eliminar departamentos; las categorías con productos o subcategorías tampoco se pueden borrar.

Las migraciones `0002` y `0003` crean departamentos iniciales para Componentes de PC, Periféricos y accesorios, Gaming y mercado digital, y Equipos y soluciones, además de categorías y subcategorías de almacenamiento. Las categorías viejas de Keys se asignan al departamento digital; Keys se distingue mediante categoría, plataforma y tipo digital. También conservan las columnas legadas y el contenido de cada registro. La migración `0004` corrige el estado legado «Bajo pedido».

Las condiciones (por ejemplo, Nuevo, Usado, Open Box y Reacondicionado) y los estados de disponibilidad (por ejemplo, Disponible, Agotado y Por encargo) son catálogos diferentes, cada uno activable y ordenable. Los registros relacionados protegen los estados en uso contra borrado. Las condiciones heredadas «Bajo pedido» se trasladan a disponibilidad, no a condición.

Las migraciones `0005` y `0006` agregan galerías y definiciones de campos técnicos, y precargan perfiles por categoría sin modificar ni eliminar los productos anteriores.

Administra estos catálogos desde **Administración avanzada** (`/administracion/`): Departamentos, Categorías, Condiciones de productos y Estados de disponibilidad. El panel de operaciones en `/admin/` ofrece funciones según el rol asignado; el superusuario conserva la administración completa.

## Campos técnicos y fichas de productos

Cada categoría incluye campos técnicos configurables con tipo texto, número, sí/no o lista de opciones. Se pueden marcar como obligatorios y habilitar para filtros desde **Administración avanzada → Campos técnicos**. Los campos iniciales cubren componentes, periféricos, artículos digitales y computadoras; las subcategorías heredan los campos de su categoría principal y pueden agregar los propios. Las especificaciones se guardan en el JSON existente del producto, con claves estables y valores validados según su tipo.

Al crear o editar un producto, los campos cambian al seleccionar la categoría. El editor permite ordenar varias imágenes, marcar una principal y eliminar o reemplazar imágenes asociadas. Cada archivo se valida como imagen y no puede superar 8 MB. Las fichas públicas incluyen descripción, especificaciones y garantía general o particular; si no se ha configurado una garantía, el sitio lo indica sin inventar cobertura.

El catálogo usa filtros combinables, paginación, sugerencias de búsqueda y filtros técnicos configurados para la categoría seleccionada. Las categorías principales incluyen productos de sus subcategorías y cada resultado muestra título, descripción disponible y ruta de navegación. Los resultados se actualizan de forma asíncrona cuando corresponde. Los archivos multimedia se guardan en `media/`; respalda esta carpeta junto con SQLite.

La portada muestra ofertas solo con descuentos vigentes, novedades solo cuando hay productos publicados y «Más vendidos» únicamente desde unidades de pedidos confirmados, en preparación, en proceso o completados. Las marcas destacadas se calculan desde el catálogo publicado. Los departamentos y categorías admiten imágenes propias administrables; cuando faltan, se usan ilustraciones locales en vez de depender de fotos externas. Las categorías se muestran una sola vez aunque tengan varios productos. Las tarjetas presentan hasta dos especificaciones definidas para su categoría; las fichas omiten pestañas de descripción, especificaciones o garantía cuando no hay contenido real.

## Pedidos e inventario

El checkout pide nombre y teléfono de contacto, permite correo y observaciones, y registra el pedido como **Pendiente de contacto**. Los precios se vuelven a calcular en Django: cada línea conserva nombre, SKU, precio original, descuento, subtotal y los datos configurables solicitados para ese producto. Las definiciones de esos datos (texto, número, sí/no u opciones) se administran desde la ficha del producto. Una clave idempotente evita crear pedidos duplicados al reintentar el envío. El enlace de WhatsApp se prepara en el servidor; enviar el mensaje no confirma pago ni disponibilidad.

Desde **Administración → Pedidos**, el rol de pedidos puede filtrar por estado, fecha, departamento, contacto e importe; revisar historiales cronológicos; cambiar estados permitidos; añadir observaciones privadas; registrar devoluciones; y exportar CSV. Las notas privadas no se muestran al cliente. Al confirmar un pedido con productos inventariables, el sistema comprueba y descuenta existencias en una transacción; las solicitudes pendientes no reservan stock. Cancelar no repone existencias automáticamente: se debe registrar una devolución indicando si el artículo inspeccionado vuelve al inventario.

El inventario se configura por producto como sin control, físico o unidades digitales, con mínimos y máximos opcionales. Las existencias no se editan directamente: entradas, salidas, ajustes y devoluciones crean movimientos de auditoría con responsable, motivo y cantidades antes/después. Los movimientos son inmutables; las correcciones se registran como movimientos nuevos. **Administración → Inventario** muestra estados y alertas, filtros y CSV; **Movimientos** ofrece el historial y su exportación. Los productos existentes quedan sin control de inventario por defecto, sin cantidades ficticias.

## Comparador, configurador y opiniones

Los favoritos y la comparación se guardan en el navegador (localStorage); no requieren cuenta. La página **Favoritos** muestra los productos guardados. Se pueden comparar hasta cuatro productos de una misma categoría, con especificaciones registradas, disponibilidad y precios actuales. El enlace de comparación conserva los identificadores seleccionados para compartirlo.

El configurador aparece en la portada y permite seleccionar componentes por función. Consulta el catálogo vigente y calcula el resumen, consumo estimado y advertencias en Django; no infiere compatibilidad cuando las fichas no incluyen datos suficientes. Guardar conserva la selección en el navegador y compartir genera un enlace. Antes de añadir componentes a la bolsa, el servidor vuelve a validar publicación, disponibilidad, categoría, compatibilidad y precios. Los avisos por datos faltantes requieren confirmación; incompatibilidades impiden añadir la selección.

Las opiniones se envían desde la ficha del producto, quedan pendientes de moderación y solo se publican tras aprobación. Cada ficha muestra promedio, distribución de puntuaciones y opiniones aprobadas. En **Administración → Referencias**, el rol de moderación puede filtrar, moderar y eliminar con historial de auditoría. Una compra solo se marca verificada después de elegir un pedido completado que incluya el producto y confirmar manualmente la correspondencia; el envío público nunca establece esa marca. No se garantiza que una compra pertenezca a quien escribe, porque la tienda no tiene cuentas de cliente ni verificación automática de identidad.

## Juegos y recargas configurables

En **Panel → Juegos y recargas** (solo superusuarios), crea y organiza juegos, descripción, instrucciones, imagen, disponibilidad y destacados. Cada juego permite definir campos de compra (texto, número, lista o sí/no) y enlazar paquetes con productos existentes del departamento **Gaming y mercado digital**. El precio, las ofertas y el inventario siempre provienen del producto asociado; no se mantienen precios duplicados. Los paquetes desactivados o vinculados a juegos ocultos no se pueden comprar.

La tienda presenta los juegos publicados en `/recargas/` y cada paquete en la página del juego. Los datos del jugador se validan en Django y se conservan en la línea histórica del pedido, que sigue el flujo existente de confirmación por WhatsApp; no se simula la entrega ni se conecta con proveedores externos. Antes de crear un paquete, crea el producto digital con su precio, disponibilidad y categoría.

## Administración, reportes y roles

`/admin/` es el panel operativo personalizado; `/administracion/` sigue siendo el Django Admin. Después de migrar, ejecuta `python manage.py setup_admin_roles` para crear o actualizar los grupos y permisos. Crea cuentas de personal con `is_staff` desde Administración avanzada y asígnales uno o más grupos desde **Administración → Roles del equipo**:

- **Gestor de inventario:** consulta el catálogo, registra entradas, salidas y ajustes, y revisa movimientos e informes de existencias.
- **Gestor de pedidos:** consulta y procesa pedidos, clientes derivados de sus contactos, devoluciones e informes de ventas.
- **Moderador de reseñas:** consulta productos, modera opiniones y conserva el historial de sus acciones.

Los gestores pueden consultar el catálogo, pero no editar productos ni cambiar su publicación. Las acciones masivas están limitadas al superusuario; solo publican, despublican o archivan y nunca alteran precios ni cantidades. Archivar un producto lo oculta y conserva sus referencias históricas.

El panel muestra ventas confirmadas por período, comparación con el período anterior, pedidos y estados, distribución por departamento y artículos con más unidades solicitadas. Se cuentan como ventas los pedidos en estado **Confirmado**, **En preparación**, **En proceso** o **Completado**; los pendientes y cancelados no cuentan. La tienda no verifica pagos, así que estas cifras son importes de pedidos confirmados por el flujo operativo, no ingresos conciliados. El cambio de inventario es el neto de movimientos registrados en el intervalo; no reconstruye el stock inicial si no existe un snapshot.

La sección **Clientes** agrupa pedidos por correo normalizado y, cuando no hay correo, por teléfono normalizado. Son perfiles derivados, no cuentas de cliente ni registros con fecha de alta. Los pedidos sin ambos datos no generan perfil y los datos históricos pueden variar entre pedidos.

Las promociones pueden programarse con fecha de inicio y vencimiento; la portada, los filtros y los pedidos nuevos solo aplican una oferta dentro de ese intervalo. Los pedidos existentes conservan sus precios y líneas históricas. Los reportes de ventas, pedidos, productos, inventario y movimientos se exportan como CSV con fecha de generación; los valores de texto se protegen frente a fórmulas de hoja de cálculo.

Las notificaciones de pedidos, inventario y opiniones son visibles por rol. El estado de lectura es individual por usuario; el comando de roles puede ejecutarse nuevamente sin eliminar otros grupos de la cuenta.

## Inicio local en Windows

Requiere Python 3.12 o posterior.

```powershell
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py setup_admin_roles
python manage.py createsuperuser
python manage.py runserver
```

- Tienda: <http://127.0.0.1:8000/>
- Panel privado: <http://127.0.0.1:8000/admin/>
- Administración avanzada: <http://127.0.0.1:8000/administracion/>

`npm start` también ejecuta `python manage.py runserver`.

## Configuración, PostgreSQL y seguridad

Copia `.env.example` hacia `.env` para configurar el entorno local o define variables de proceso antes de iniciar Django (`settings.py` carga `.env` automáticamente sin sobrescribir variables ya exportadas). En desarrollo, si no se define `DJANGO_SECRET_KEY`, Django genera una clave aleatoria de proceso (las sesiones se invalidan al reiniciar). En producción la clave es obligatoria.

### Usar PostgreSQL (Docker o servidor local)

1. Copia `.env.example` a `.env` y define `DATABASE_URL` o `DB_ENGINE=postgresql` con `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST` y `DB_PORT` (si no se configuran, Django usa `db.sqlite3` como respaldo local controlado).
2. Si utilizas Docker Desktop:
   ```powershell
   docker compose up -d db
   ```
3. Aplica las migraciones en PostgreSQL (incluyendo índices B-Tree compuestos e índices GIN `jsonb_path_ops` de la migración `0017`) y transfiere los datos actuales desde `db.sqlite3`:
   ```powershell
   py -3.13 manage.py migrate
   py -3.13 manage.py migrate_sqlite_to_postgres --dry-run
   py -3.13 manage.py migrate_sqlite_to_postgres --reset-target
   ```

```powershell
$env:DJANGO_SECRET_KEY = "genera-y-guarda-tu-propia-clave"
$env:DJANGO_DEBUG = "0"
$env:DJANGO_ALLOWED_HOSTS = "tu-dominio.example"
$env:DJANGO_CSRF_TRUSTED_ORIGINS = "https://tu-dominio.example"
$env:DJANGO_SECURE_SSL_REDIRECT = "1"
```

Al desactivar `DEBUG`, las cookies de sesión y CSRF usan HTTPS y se activa la redirección SSL por defecto. Ajusta la redirección solo si tu terminación TLS está configurada correctamente. Antes de exponerlo a Internet aún debes configurar HTTPS real, secretos fuera del repositorio, backups y un servidor WSGI/ASGI de producción. El servidor `runserver` es solo para desarrollo.

## Migraciones, respaldo y restauración

```powershell
python manage.py makemigrations
python manage.py migrate
python manage.py showmigrations
```

Antes de migraciones de producción, detén escrituras y respalda **tanto** `db.sqlite3` como `media/`. En Windows, SQLite puede respaldarse con su comando `.backup`:

```powershell
python -c "import sqlite3; source=sqlite3.connect('db.sqlite3'); backup=sqlite3.connect('db.backup.sqlite3'); source.backup(backup); backup.close(); source.close()"
```

Guarda y protege la copia fuera del repositorio. La restauración consiste en detener el servidor, sustituir la copia de la base de datos y restaurar el respaldo de `media/`.

La tienda no contiene inventario de demostración. La migración no carga productos ficticios. Los términos y la garantía iniciales están marcados como borradores editables.

## Verificación

```powershell
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test
```
