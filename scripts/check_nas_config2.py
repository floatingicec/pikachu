import paramiko
import sys

hostname = "nas-cy.tail0aaed.ts.net"
username = "carso"
password = "Syncar112"

docker_bin = "/var/packages/Docker/target/usr/bin/docker"
sudo_cmd = f"echo '{password}' | sudo -S "

client = paramiko.SSHClient()
client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
client.connect(hostname, username=username, password=password)

commands = [
    f"{sudo_cmd} {docker_bin} inspect antigravity-manager 2>/dev/null | grep -E 'API_KEY|WEB_PASSWORD|PASSWORD' | head -10",
    f"{sudo_cmd} cat /root/.antigravity_tools/gui_config.json 2>/dev/null",
    f"{sudo_cmd} {docker_bin} ps --format '{{{{.Names}}}} {{{{.Image}}}} {{{{.Status}}}}'",
]

for cmd in commands:
    print(f"=== {cmd[:70]}... ===")
    stdin, stdout, stderr = client.exec_command(cmd)
    out = stdout.read().decode(errors='replace')
    if out.strip():
        sys.stdout.buffer.write(out.encode('ascii', errors='replace') + b'\n')
    err = stderr.read().decode(errors='replace')
    if err.strip():
        print(f"ERR: {err.strip()[:200]}")

client.close()
