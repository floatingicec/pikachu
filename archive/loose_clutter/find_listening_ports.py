import subprocess

try:
    # Run netstat -ano and filter for 9222
    output = subprocess.check_output('netstat -ano', shell=True).decode(errors='ignore')
    for line in output.splitlines():
        if ':9222' in line:
            print(line.strip())
except Exception as e:
    print("Error:", e)
