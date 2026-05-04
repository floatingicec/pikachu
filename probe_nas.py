import paramiko
import sys

hostname = "nas-cy.tail0aaed.ts.net"
username = "carso"
password = "Syncar112"

try:
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(hostname, username=username, password=password)
    
    commands = [
        "uname -a",
        "lsversion", # For Synology
        "docker --version",
        "docker ps"
    ]
    
    for cmd in commands:
        print(f"Running: {cmd}")
        stdin, stdout, stderr = client.exec_command(cmd)
        print(stdout.read().decode())
        err = stderr.read().decode()
        if err:
            print(f"Error: {err}")
            
    client.close()
except Exception as e:
    print(f"Failed to connect: {e}")
