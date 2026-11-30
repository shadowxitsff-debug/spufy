# 🎵 Spufy

**Tu música, tu espacio.**

Spufy es una plataforma de reproducción de música en línea diseñada para ofrecer una experiencia sencilla, rápida y moderna. Permite explorar canciones, consultar playlists, visualizar información musical y reproducir audio directamente desde un servidor propio.

---

## ✨ Características

- 🎧 Reproducción de música en streaming.
- 📚 Catálogo musical dinámico.
- 🎼 Sistema de playlists.
- 🖼️ Obtención de portadas de canciones.
- 🔎 Información y metadatos musicales.
- ⚡ Reproducción mediante streaming HTTP.
- 🌐 API REST para conectar diferentes clientes.
- 📱 Interfaz adaptable a dispositivos móviles y escritorio.
- 🗄️ Base de datos propia para administrar el catálogo.

## 🏗️ Arquitectura

Spufy está dividido en dos componentes principales:

```text
Spufy/
├── frontend/
│   └── index.html
│
└── backend/
    ├── main.py
    ├── data/
    │   ├── repository.py
    │   ├── scanner.py
    │   ├── tracks.json
    │   ├── playlists.json
    │   └── stats.json
    │
    └── requirements.txt
```

### Frontend

Se encarga de la interfaz visual, la navegación por el catálogo, las playlists y la reproducción de canciones.

### Backend

Desarrollado con Python y FastAPI. Gestiona las solicitudes, los metadatos, las playlists y el streaming de audio.

## 🔌 API

API pública:

```text
https://api.spufy.online
```

| Método | Endpoint | Descripción |
|---|---|---|
| GET | `/api/health` | Estado del servidor |
| GET | `/api/home` | Catálogo y playlists |
| GET | `/api/playlists/{playlist_id}` | Detalles de una playlist |
| GET | `/api/stream/{track_id}` | Reproducir una canción |
| GET | `/api/cover/{track_id}` | Obtener portada |
| POST | `/api/scan` | Escanear archivos musicales |

Documentación interactiva:

- `/api/docs`
- `/api/redoc`

## 🎧 Reproducción

Para reproducir una canción desde el frontend:

```javascript
const API = "https://api.spufy.online";

const audio = new Audio(
  `${API}/api/stream/track_id`
);

audio.play();
```

Para obtener el catálogo:

```javascript
const response = await fetch(`${API}/api/home`);
const data = await response.json();

const tracks = data.tracks || [];
const playlists = data.playlists || [];
```

## ⚙️ Tecnologías

| Componente | Tecnología |
|---|---|
| Backend | Python |
| API | FastAPI |
| Servidor web | Nginx |
| Streaming | HTTP |
| Metadatos | Mutagen |
| Base de datos | JSON |
| Infraestructura | Debian Linux |

## 🚀 Instalación

Clona el repositorio:

```bash
git clone https://github.com/shadowxitsff-debug/spufy.git
cd spufy
```

Instala las dependencias del backend:

```bash
cd backend
pip install -r requirements.txt
```

Ejecuta el servidor:

```bash
python3 main.py
```

La configuración de almacenamiento y las variables de entorno deben ajustarse al entorno de instalación.

## 📡 Escaneo musical

Spufy cuenta con un sistema de escaneo que permite detectar archivos musicales y registrar sus metadatos.

El backend puede escanear una carpeta mediante:

```text
POST /api/scan?folder=/var/music
```

Este endpoint no requiere token por defecto. Si se define `PUFY_SCAN_TOKEN` en el servidor, se deberá enviar en la cabecera `X-Scan-Token` (o `Authorization: Bearer`).

**Importante:** si se configura un token administrativo, nunca debe incluirse en el frontend ni exponerse públicamente.

## 🔒 Seguridad

- El escaneo musical está abierto por defecto; puede protegerse con `PUFY_SCAN_TOKEN`.
- Las credenciales deben mantenerse en el servidor.
- El frontend consume únicamente los endpoints públicos.
- Se recomienda utilizar HTTPS en producción.

## 🌐 Producción

| Servicio | Dirección |
|---|---|
| Sitio web | https://spufy.online |
| API | https://api.spufy.online |
| Documentación | https://api.spufy.online/api/docs |

## 📌 Estado del proyecto

Spufy se encuentra en desarrollo activo. Sus funcionalidades y componentes pueden cambiar conforme evoluciona el proyecto.

## 📄 Licencia

Consulta el archivo `LICENSE` de este repositorio para conocer las condiciones de uso, modificación y distribución del proyecto.

---

<p align="center">
  **Spufy — Tu música, tu espacio.** 🎵
</p>