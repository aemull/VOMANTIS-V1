#!/usr/bin/env python3
"""Installer interaktif VOMANTIS untuk Ubuntu Server dan Cloudflare Zero Trust Tunnel."""
import base64
import getpass
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
CONF = Path("/etc/vomantis-tunnel")
STATE = CONF / "install.json"
PROJECT = "vomantis-tunnel"
LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
DOMAIN = rf"{LABEL}(?:\.{LABEL})+"
EMAIL = r"[^\s,@]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}"


def stop(message):
    raise SystemExit(message)


def ask(label, pattern, default=None):
    while True:
        raw = input(label + (f" [{default}]" if default is not None else "") + ": ").strip()
        value = raw if raw else default
        if value and re.fullmatch(pattern, value):
            return value
        print("Format belum sesuai. Silakan isi kembali.")


def ask_optional(label, pattern):
    while True:
        raw = input(label + " (opsional, Enter untuk lewati): ").strip()
        if not raw:
            return ""
        if re.fullmatch(pattern, raw):
            return raw
        print("Format belum sesuai. Silakan isi kembali atau tekan Enter.")


def ask_choice(label, options, default):
    print(f"\n{label}")
    for key, desc in options.items():
        mark = " (default)" if key == default else ""
        print(f"  [{key}] {desc}{mark}")
    while True:
        val = input(f"Pilih [{'/'.join(options)}] [{default}]: ").strip() or default
        if val in options:
            return val
        print("Pilihan tidak valid.")


def ask_ip(label, default="0.0.0.0"):
    while True:
        raw = input(f"{label} [{default}]: ").strip() or default
        try:
            ipaddress.IPv4Address(raw)
            return raw
        except ValueError:
            print("Masukkan alamat IPv4 yang valid, misalnya 0.0.0.0.")


def ask_port(label, default):
    while True:
        number = int(ask(label, r"[0-9]{1,5}", str(default)))
        if 1 <= number <= 65535:
            return number
        print("Port harus antara 1 sampai 65535.")


def ask_emails(label):
    while True:
        raw = input(label + " (pisahkan dengan koma): ").strip()
        items = [item.strip().lower() for item in raw.split(",") if item.strip()]
        if items and all(re.fullmatch(EMAIL, item) for item in items):
            return sorted(set(items))
        print("Masukkan minimal satu alamat email lengkap.")


def ask_secret(label):
    while True:
        val = getpass.getpass(label + " (input tersembunyi): ").strip()
        if val:
            return val
        print("Input tidak boleh kosong.")


def write(path, content, mode=0o600):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False, encoding="utf-8") as temp:
        try:
            temp.write(content)
            temp.flush()
            os.fsync(temp.fileno())
        except BaseException:
            os.unlink(temp.name)
            raise
    os.chmod(temp.name, mode)
    os.replace(temp.name, path)


def api(token, method, path, body=None):
    req = Request(
        "https://api.cloudflare.com/client/v4/" + path,
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
    )
    try:
        with urlopen(req, timeout=30) as result:
            reply = json.load(result)
    except HTTPError as exc:
        try:
            errors = json.loads(exc.read()).get("errors", [])
            detail = ", ".join(str(e.get("message", "")) for e in errors)
        except (ValueError, AttributeError):
            detail = ""
        stop(f"Cloudflare {method} {path.split('?')[0]}: HTTP {exc.code}. {detail}")
    if not reply.get("success"):
        stop(f"Cloudflare menolak {method} {path.split('?')[0]}.")
    return reply


def listing(token, path, **params):
    page = 1
    while True:
        reply = api(token, "GET", path + "?" + urlencode(dict(params, page=page, per_page=50)))
        rows = reply["result"]
        yield from rows
        total = reply.get("result_info", {}).get("total_pages")
        if not rows or (page >= total if total is not None else len(rows) < 50):
            break
        page += 1


def command(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def ensure_ssh(ssh_port):
    try:
        with socket.create_connection(("127.0.0.1", ssh_port), timeout=4) as sock:
            if sock.recv(255).startswith(b"SSH-"):
                return
            stop(f"Port lokal {ssh_port} tidak memberikan banner OpenSSH.")
    except OSError:
        if ssh_port == 22:
            ans = input("OpenSSH belum aktif di port 22. Pasang & aktifkan openssh-server sekarang? [Y/n]: ").strip().lower()
            if ans in ("", "y", "ya"):
                command("apt-get", "update")
                command("apt-get", "install", "-y", "openssh-server")
                command("systemctl", "enable", "--now", "ssh")
                with socket.create_connection(("127.0.0.1", 22), timeout=5) as sock:
                    if sock.recv(255).startswith(b"SSH-"):
                        return
        stop(f"Layanan OpenSSH tidak dapat dijangkau di 127.0.0.1:{ssh_port}. Pastikan sshd berjalan.")


def ensure_docker():
    if not shutil.which("docker"):
        print("Memasang Docker dan Docker Compose...")
        command("apt-get", "update")
        command("apt-get", "install", "-y", "docker.io", "docker-compose-v2")
    elif subprocess.run(["docker", "compose", "version"], capture_output=True).returncode:
        package = (
            "docker-compose-v2"
            if subprocess.run(["dpkg-query", "-W", "docker.io"], capture_output=True).returncode == 0
            else "docker-compose-plugin"
        )
        command("apt-get", "update")
        command("apt-get", "install", "-y", package)
    command("systemctl", "enable", "--now", "docker")


def compose(*args, **kwargs):
    return command(
        "docker", "compose",
        "--project-name", PROJECT,
        "--env-file", str(CONF / "ports.env"),
        "-f", str(HERE / "compose.yaml"),
        *args,
        **kwargs,
    )


def envfile(name, values):
    write(CONF / name, "".join(f"{key}={value}\n" for key, value in values.items()))


def collect_common_network():
    print("\n--- Konfigurasi Jaringan Lokal ---")
    bind_ip = ask_ip("IP bind lokal aplikasi (0.0.0.0 agar bisa diakses dari semua interface)", "0.0.0.0")
    web_port = ask_port("Port HTTP lokal untuk Tunnel", 18080)
    ssh_port = ask_port("Port SSH Ubuntu lokal", 22)
    extra_hosts = input("Host/IP lokal tambahan untuk Django ALLOWED_HOSTS (opsional, pisahkan koma, Enter untuk lewati): ").strip()
    extra_list = [h.strip() for h in extra_hosts.split(",") if h.strip()]
    return dict(
        bind_ip=bind_ip,
        web_port=web_port,
        ssh_port=ssh_port,
        extra_hosts=extra_list,
        name="vomantis-" + secrets.token_hex(6),
        db_password=secrets.token_hex(32),
        db_root=secrets.token_hex(32),
        django_key=secrets.token_hex(48),
    )


def collect_api_inputs(token):
    zone_id = ask("Zone ID Cloudflare (32 karakter hex)", r"[0-9a-f]{32}")
    zone = api(token, "GET", "zones/" + zone_id)["result"]
    if zone["status"] != "active":
        stop("Aktifkan zona DNS di Cloudflare terlebih dahulu.")
    zone_name = zone["name"]
    print(f"\nZona aktif: {zone_name}")
    web = ask("Subdomain aplikasi web", LABEL, "maintenance") + "." + zone_name
    ssh = ask("Subdomain SSH server", LABEL, "ssh") + "." + zone_name
    if web == ssh:
        stop("Gunakan dua subdomain yang berbeda untuk aplikasi dan SSH.")
    for host in (web, ssh):
        if next(listing(token, f"zones/{zone_id}/dns_records", name=host), None):
            stop(f"DNS {host} sudah digunakan. Pilih subdomain baru.")
    team = ask("Nama tim Zero Trust (bagian sebelum .cloudflareaccess.com)", LABEL)
    web_access_choice = ask_choice(
        "Kebijakan akses IP / Zero Trust untuk aplikasi Web:",
        {
            "1": "Semua IP (0.0.0.0/0 & ::/0) — Bypass Cloudflare Access, langsung ke login VOMANTIS",
            "2": "Semua IP (0.0.0.0/0) + wajib verifikasi Email OTP Zero Trust",
        },
        default="1",
    )
    web_access = "all_ip_bypass" if web_access_choice == "1" else "email"
    users = ask_emails("Email pengguna aplikasi") if web_access == "email" else []
    admins = ask_emails("Email pengelola SSH server (untuk login Zero Trust SSH)")
    base = collect_common_network()
    base.update(
        mode="api",
        zone=zone_id,
        account=zone["account"]["id"],
        web=web,
        ssh=ssh,
        team=team,
        web_access=web_access,
        users=users,
        admins=admins,
    )
    return base


def collect_token_inputs():
    print("\n--- Mode Tunnel Token (Dashboard Cloudflare Zero Trust) ---")
    print("Siapkan token dari: Zero Trust -> Networks -> Tunnels -> Create a tunnel -> salin token.")
    web = ask("Domain lengkap aplikasi (contoh: maintenance.example.com)", DOMAIN)
    ssh = ask_optional("Domain lengkap SSH (contoh: ssh.example.com)", DOMAIN)
    tunnel_token = ask_secret("Cloudflare Tunnel Token")
    base = collect_common_network()
    base.update(mode="token", web=web, ssh=ssh, web_access="dashboard")
    return base, tunnel_token


def build_allowed_hosts(s):
    hosts = [s["web"]]
    for item in s.get("extra_hosts") or []:
        if item not in hosts:
            hosts.append(item)
    return ",".join(hosts)


def local_install(s):
    bind_ip = s.get("bind_ip", "0.0.0.0")
    envfile("db.env", dict(
        MARIADB_DATABASE="vomantis",
        MARIADB_USER="vomantis",
        MARIADB_PASSWORD=s["db_password"],
        MARIADB_ROOT_PASSWORD=s["db_root"],
    ))
    envfile("app.env", dict(
        DB_NAME="vomantis",
        DB_USER="vomantis",
        DB_PASSWORD=s["db_password"],
        DB_HOST="db",
        DB_PORT=3306,
        DJANGO_DEBUG=0,
        DJANGO_SECRET_KEY=s["django_key"],
        DJANGO_ALLOWED_HOSTS=build_allowed_hosts(s),
        DJANGO_CSRF_TRUSTED_ORIGINS="https://" + s["web"],
        DJANGO_TRUST_PROXY=1,
        DJANGO_SECURE_SSL_REDIRECT=1,
        DJANGO_COOKIE_SECURE=1,
        DJANGO_STATIC_ROOT="/data/static",
        DJANGO_MEDIA_ROOT="/data/media",
    ))
    envfile("ports.env", {"BIND_IP": bind_ip, "WEB_PORT": s["web_port"]})
    tunnel_env = CONF / "tunnel.env"
    if not tunnel_env.exists():
        write(tunnel_env, "")

    print("\nMembangun image VOMANTIS dan menyiapkan database MariaDB...")
    compose("build", "web")
    compose("up", "-d", "--wait", "--wait-timeout", "240", "db")
    manage = ("run", "--rm", "--no-deps", "web", "python", "manage.py")
    compose(*manage, "migrate", "--noinput")
    compose(*manage, "collectstatic", "--noinput", "--verbosity", "0")
    existing = compose(
        "run", "--rm", "--no-deps", "-T", "web", "python", "manage.py", "shell", "-c",
        "from django.contrib.auth import get_user_model; print(get_user_model().objects.filter(is_superuser=True,is_active=True).exists())",
        stdout=subprocess.PIPE,
        text=True,
    )
    lines = [line.strip() for line in existing.stdout.splitlines() if line.strip()]
    if not lines or lines[-1] != "True":
        print("\nBuat akun administrator Django pertama:", flush=True)
        compose(*manage, "createsuperuser")

    print("Menjalankan layanan web, penjadwal, dan proxy Nginx...")
    compose("up", "-d", "--no-deps", "--force-recreate", "web", "scheduler", "proxy")
    request = Request(
        f"http://127.0.0.1:{s['web_port']}/login/",
        headers={"Host": s["web"], "X-Forwarded-Proto": "https"},
    )
    for _ in range(30):
        try:
            with urlopen(request, timeout=3) as response:
                if response.status == 200:
                    return
        except OSError:
            pass
        time.sleep(1)
    stop("Halaman login lokal belum siap. Periksa log web dan proxy, lalu jalankan ulang installer.")


def provision_api(token, account, s):
    base = f"accounts/{account}/"
    apps = base + "access/apps"
    tunnels = base + "cfd_tunnel"
    dns = f"zones/{s['zone']}/dns_records"

    matches = listing(token, tunnels, name=s["name"], is_deleted="false")
    tunnel = next((t for t in matches if t["name"] == s["name"]), None)
    missing = []
    for host in (s["web"], s["ssh"]):
        records = list(listing(token, dns, name=host))
        if not records:
            missing.append(host)
        elif not (
            tunnel
            and all(
                r["type"] == "CNAME"
                and r["proxied"]
                and r["content"].rstrip(".") == tunnel["id"] + ".cfargotunnel.com"
                for r in records
            )
        ):
            stop(f"DNS {host} sudah digunakan. Periksa record di Cloudflare.")

    known = list(listing(token, apps))
    for app in known:
        domains = [
            app.get("domain") or "",
            *(app.get("self_hosted_domains") or []),
            *(d.get("uri", "") for d in (app.get("destinations") or [])),
        ]
        for key in ("web", "ssh"):
            if any(domain.split("/")[0] == s[key] for domain in domains):
                if app.get("name") != s["name"] + "-" + key or app.get("domain") != s[key]:
                    stop(f"Aplikasi Access lain sudah memakai {s[key]}.")

    web_access = s.get("web_access", "all_ip_bypass")
    rules = []

    # 1. Konfigurasi Web App
    web_host = s["web"]
    web_name = s["name"] + "-web"
    web_matched = [a for a in known if a.get("domain") == web_host]
    if web_matched:
        web_app = web_matched[0]
        if len(web_matched) != 1 or web_app.get("name") != web_name or web_app.get("type") != "self_hosted":
            stop(f"Aplikasi Access lain sudah memakai {web_host}.")
    else:
        if web_access == "all_ip_bypass":
            web_policy = dict(
                name="Izinkan semua IP (0.0.0.0/0)",
                decision="bypass",
                precedence=1,
                include=[{"ip": {"ip": "0.0.0.0/0"}}, {"ip": {"ip": "::/0"}}],
            )
        else:
            web_policy = dict(
                name="Email yang diizinkan (semua IP)",
                decision="allow",
                precedence=1,
                include=[{"email": {"email": email}} for email in s["users"]],
            )
        web_app = api(
            token, "POST", apps,
            dict(name=web_name, type="self_hosted", domain=web_host, session_duration="8h", policies=[web_policy]),
        )["result"]

    web_rule = dict(hostname=web_host, service=f"http://127.0.0.1:{s['web_port']}")
    if web_access != "all_ip_bypass":
        web_rule["originRequest"] = {
            "access": {"required": True, "teamName": s["team"], "audTag": [web_app["aud"]]}
        }
    rules.append(web_rule)

    # 2. Konfigurasi SSH via Zero Trust Access
    ssh_host = s["ssh"]
    ssh_name = s["name"] + "-ssh"
    ssh_matched = [a for a in known if a.get("domain") == ssh_host]
    if ssh_matched:
        ssh_app = ssh_matched[0]
        if len(ssh_matched) != 1 or ssh_app.get("name") != ssh_name or ssh_app.get("type") != "self_hosted":
            stop(f"Aplikasi Access lain sudah memakai {ssh_host}.")
    else:
        ssh_policy = dict(
            name="Admin SSH yang diizinkan",
            decision="allow",
            precedence=1,
            include=[{"email": {"email": email}} for email in s["admins"]],
        )
        ssh_app = api(
            token, "POST", apps,
            dict(name=ssh_name, type="self_hosted", domain=ssh_host, session_duration="8h", policies=[ssh_policy]),
        )["result"]

    rules.append(dict(
        hostname=ssh_host,
        service=f"ssh://127.0.0.1:{s['ssh_port']}",
        originRequest={"access": {"required": True, "teamName": s["team"], "audTag": [ssh_app["aud"]]}},
    ))

    # 3. Buat / perbarui Tunnel & jalankan konektor cloudflared
    if tunnel is None:
        tunnel = api(
            token, "POST", tunnels,
            dict(name=s["name"], config_src="cloudflare", tunnel_secret=base64.b64encode(secrets.token_bytes(32)).decode()),
        )["result"]
    tid = tunnel["id"]
    alias = tid + ".cfargotunnel.com"
    rules.append({"service": "http_status:404"})
    api(token, "PUT", f"{tunnels}/{tid}/configurations", {"config": {"ingress": rules}})
    connector = api(token, "GET", f"{tunnels}/{tid}/token")["result"]
    envfile("tunnel.env", {"TUNNEL_TOKEN": connector})

    print("Menjalankan konektor Cloudflare Tunnel (cloudflared)...")
    compose("up", "-d", "--force-recreate", "tunnel")
    for _ in range(30):
        if api(token, "GET", f"{tunnels}/{tid}")["result"].get("status") == "healthy":
            break
        time.sleep(2)
    else:
        stop("Tunnel belum healthy. Periksa log tunnel dan akses keluar ke port 7844, lalu jalankan ulang.")

    for host in missing:
        api(token, "POST", dns, dict(type="CNAME", name=host, content=alias, proxied=True, ttl=1))


def provision_token(tunnel_token):
    if tunnel_token:
        envfile("tunnel.env", {"TUNNEL_TOKEN": tunnel_token})
    elif not (CONF / "tunnel.env").exists() or not (CONF / "tunnel.env").read_text(encoding="utf-8").strip():
        envfile("tunnel.env", {"TUNNEL_TOKEN": ask_secret("Cloudflare Tunnel Token")})
    print("Menjalankan konektor Cloudflare Tunnel (cloudflared)...")
    compose("up", "-d", "--force-recreate", "tunnel")


def print_summary(s):
    bind_ip = s.get("bind_ip", "0.0.0.0")
    print("\n============================================================")
    print("  INSTALASI VOMANTIS SELESAI")
    print("============================================================")
    print(f"  Bind lokal       : {bind_ip}:{s['web_port']}")
    print(f"  Aplikasi (HTTPS) : https://{s['web']}")
    if s.get("ssh"):
        print(f"  SSH via Tunnel   : ssh -o \"ProxyCommand=cloudflared access ssh --hostname %h\" USER@{s['ssh']}")
    if s.get("mode") == "token":
        print("\n  Pastikan Public Hostname di Dashboard Cloudflare Zero Trust diarahkan ke:")
        print(f"    - Web ({s['web']}) -> HTTP -> 127.0.0.1:{s['web_port']}")
        if s.get("ssh"):
            print(f"    - SSH ({s['ssh']}) -> SSH  -> 127.0.0.1:{s['ssh_port']}")
    print("\n  Cek status layanan:")
    print("    sudo docker compose --env-file /etc/vomantis-tunnel/ports.env -f deploy/compose.yaml ps")
    print("    sudo docker compose --env-file /etc/vomantis-tunnel/ports.env -f deploy/compose.yaml logs --tail=60 tunnel web proxy")
    print("============================================================\n")


def main():
    if sys.platform != "linux" or os.geteuid() != 0 or not sys.stdin.isatty():
        stop("Jalankan di terminal Ubuntu dengan: sudo bash deploy/install_ubuntu.sh (atau sudo python3 deploy/install_ubuntu.py)")
    import fcntl

    release = dict(line.split("=", 1) for line in Path("/etc/os-release").read_text(encoding="utf-8").splitlines() if "=" in line)
    if release.get("ID", "").strip('"') != "ubuntu":
        stop("Installer ini ditujukan untuk Ubuntu Server.")

    with open("/run/vomantis-tunnel-install.lock", "w", encoding="utf-8") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            stop("Installer lain sedang berjalan.")

        CONF.mkdir(mode=0o700, exist_ok=True)
        state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else None
        if state is None and any(CONF.iterdir()):
            stop("Konfigurasi instalasi ditemukan tanpa install.json. Pulihkan state dari cadangan.")

        token = ""
        tunnel_token = ""
        if state:
            s = state
            mode = s.get("mode", "api")
            print(f"Melanjutkan / memperbarui instalasi tersimpan ({s['web']}, mode={mode}).")
            if mode == "api":
                token = ask_secret("Cloudflare API token")
                zone = api(token, "GET", "zones/" + s["zone"])["result"]
                s.setdefault("account", zone["account"]["id"])
        else:
            mode_choice = ask_choice(
                "Pilih metode konfigurasi Cloudflare Zero Trust Tunnel:",
                {
                    "1": "Otomatis penuh via Cloudflare API (buat Tunnel, DNS, & kebijakan Zero Trust otomatis)",
                    "2": "Cepat pakai Tunnel Token siap pakai dari Dashboard Cloudflare Zero Trust",
                },
                default="1",
            )
            if mode_choice == "1":
                token = ask_secret("Cloudflare API token")
                s = collect_api_inputs(token)
            else:
                s, tunnel_token = collect_token_inputs()

        ensure_ssh(s["ssh_port"])
        ensure_docker()

        if not state:
            for resource in ["volume", "container"]:
                found = command(
                    "docker", resource, "ls", *(["-a"] if resource == "container" else []),
                    "-q", "--filter", f"label=com.docker.compose.project={PROJECT}",
                    capture_output=True, text=True,
                )
                if found.stdout.strip():
                    stop("Proyek Docker sudah ada tanpa state installer. Pulihkan /etc/vomantis-tunnel dari cadangan.")
            with socket.socket() as sock:
                sock.bind((s.get("bind_ip", "0.0.0.0"), s["web_port"]))
            write(STATE, json.dumps(s, indent=2))

        local_install(s)
        if s.get("mode", "api") == "api":
            provision_api(token, s["account"], s)
        else:
            provision_token(tunnel_token)
        print_summary(s)


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.CalledProcessError, URLError, KeyboardInterrupt) as exc:
        sys.exit(f"Instalasi terhenti: {exc}. Perbaiki penyebabnya lalu jalankan perintah yang sama.")
