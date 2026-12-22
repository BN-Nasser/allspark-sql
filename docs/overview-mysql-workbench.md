# mysql-workbench

MySQL Workbench in a browser tab. The container runs the desktop, the browser streams it, and the app is the real MySQL Workbench, not a reimplementation.

![The home screen with the saved connection](https://raw.githubusercontent.com/BN-Nasser/allspark-sql/main/docs/img/workbench-home.png)

## What is inside

- MySQL Workbench from the LinuxServer desktop image, streamed over the web with noVNC and Selkies
- Xwayland on `:0`, the display this session really has
- a session bus with gnome-keyring, so Workbench can store the database password
- zenity, so a failure shows a dialog instead of a black page
- one saved connection, `MySQL (mysql-db)`, created on a fresh `/config`

![A query and its result grid](https://raw.githubusercontent.com/BN-Nasser/allspark-sql/main/docs/img/workbench-query.png)

## Quick start

```yaml
services:
  workbench:
    image: bnnasser/mysql-workbench:latest
    ports:
      - "3000:3000"
      - "3001:3001"
    cap_add:
      - IPC_LOCK
    shm_size: 1g
    environment:
      PUID: 1000
      PGID: 1000
      TZ: Africa/Cairo
    volumes:
      - ./config:/config

  mysql-db:
    image: mysql:8.0
    environment:
      MYSQL_ROOT_PASSWORD: root_password
      MYSQL_DATABASE: course
      MYSQL_USER: app
      MYSQL_PASSWORD: app_password
```

```bash
docker compose up -d
```

Open http://localhost:3000. The desktop appears with the `MySQL (mysql-db)` tile already on it. Double click the tile, type the database password once, and the SQL editor opens.

Port 3001 serves the same desktop over HTTPS, for a host that only accepts secure pages. `IPC_LOCK` and `shm_size: 1g` are what the desktop session needs to keep a picture on screen.

## Pointing it at your database

The saved connection points at the compose service name `mysql-db`, port 3306, user `app`. If your database has another name, either rename the service in your compose file, or edit the connection in Workbench once (Database, Manage Connections) and it is kept in `/config/.mysql/workbench/connections.xml`.

## Ports and environment

| Variable | Default | What it does |
| --- | --- | --- |
| `PUID` / `PGID` | `1000` | user the desktop runs as, and the owner of `/config` |
| `TZ` | unset | timezone for the desktop clock |
| `DISPLAY` | `:0` | set by the image, the wrapper checks the socket before using it |

| Port | What it serves |
| --- | --- |
| 3000 | the desktop over HTTP |
| 3001 | the desktop over HTTPS |

`/config` holds the Workbench settings, the saved connections and the launch log at `/config/.mysql-workbench.log`.

## Troubleshooting

**The page loads but the desktop is black.** The base image exported `DISPLAY=:1` while the session puts Xwayland on `:0`, so Workbench exited at once. This image picks the display from the X socket that exists and retries. The launch log says which display it used:

```bash
docker exec mysql-workbench tail -20 /config/.mysql-workbench.log
```

**Workbench closes itself when you open a connection.** It stores the password through the secret service, and with no keyring on the session bus it crashed. This image starts gnome-keyring on the session bus before Workbench.

**Workbench dies while drawing its icons.** GTK loads icons through glycin, which runs its loader inside bubblewrap. Bubblewrap cannot create a namespace in this container, so every icon load failed and the process segfaulted. The image sets `GLYCIN_DISABLE_SANDBOX=i-know-the-risks`, the switch glycin provides for exactly this case.

**The MySQL Connections area is empty.** A connection file whose driver is not the real driver name is dropped without a message. This image writes the file Workbench itself writes, with `com.mysql.rdbms.mysql.driver.native`, and replaces an old file that carries the unusable name. If you edited connections yourself, delete `/config/.mysql/workbench/connections.xml` and restart to get the default back.

**A crash left the desktop unusable.** The wrapper restarts Workbench up to five times and then puts the reason on the screen instead of leaving the page black.

Source: https://github.com/bn-nasser2/allspark-sql
