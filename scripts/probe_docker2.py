import paramiko

hostname = "nas-cy.tail0aaed.ts.net"
username = "carso"
password = "Syncar112"

client = paramiko.SSHClient()
client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
client.connect(hostname, username=username, password=password)

docker_bin = "/var/packages/Docker/target/usr/bin/docker"

commands = [
    f"sudo {docker_bin} ps -a --format \"{{{{.ID}}}} {{{{.Image}}}} {{{{.Names}}}} {{{{.Status}}}} {{{{.Ports}}}}\"",
    f"sudo {docker_bin} images --format \"{{{{.Repository}}}} {{{{.Tag}}}} {{{{.ID}}}}\"",
    "ls -la /var/run/docker.sock",
    "groups carso",
    "cat /etc/group | grep carso",
]

for cmd in commands:
    print(f"=== {cmd} ===")
    stdin, stdout, stderr = client.exec_command(cmd)
    print(stdout.read().decode())
    err = stderr.read().decode()
    if err.strip():
        print(f"ERR: {err}")

client.close()
