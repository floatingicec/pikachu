import paramiko

hostname = "nas-cy.tail0aaed.ts.net"
username = "carso"
password = "Syncar112"

client = paramiko.SSHClient()
client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
client.connect(hostname, username=username, password=password)

docker_bin = "/var/packages/Docker/target/usr/bin/docker"

commands = [
    f"{docker_bin} ps -a --format \"{{{{.ID}}}} {{{{.Image}}}} {{{{.Names}}}} {{{{.Status}}}} {{{{.Ports}}}}\"",
    f"{docker_bin} images --format \"{{{{.Repository}}}} {{{{.Tag}}}} {{{{.ID}}}}\"",
    f"{docker_bin} network ls",
]

for cmd in commands:
    print(f"=== {cmd} ===")
    stdin, stdout, stderr = client.exec_command(cmd)
    print(stdout.read().decode())
    err = stderr.read().decode()
    if err.strip():
        print(f"ERR: {err}")

client.close()
