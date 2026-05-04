#!/usr/bin/env python
import sys
import paramiko

print('Forcing MT7927 driver bind...', file=sys.stderr)
client = paramiko.SSHClient()
client.set_missing_host_key_policy(paramiko.AutoAddPolicy())

def run_cmd(cmd):
    stdin, stdout, stderr = client.exec_command(cmd)
    return stdout.read().decode().strip(), stderr.read().decode().strip()

try:
    client.connect('192.168.8.127', username='root', password='password1', timeout=10)
    print('Connected!', file=sys.stderr)
    
    # Check current PCI device status
    print('\n=== PCIE DEVICE STATUS ===')
    output, _ = run_cmd('cat /sys/bus/pci/devices/0000:01:00.0/driver 2>/dev/null || echo "No driver"')
    print(f"Current driver: {output}")
    
    # Try to unbind first
    print('\n=== UNBIND IF NEEDED ===')
    output, _ = run_cmd('echo -n "0000:01:00.0" > /sys/bus/pci/drivers/pcieport/unbind 2>&1 || echo "Not bound to pcieport"')
    print(output)
    
    # Force bind to mt7921e
    print('\n=== FORCE BIND TO MT7921E ===')
    output, _ = run_cmd('echo -n "0000:01:00.0" > /sys/bus/pci/drivers/mt7921e/bind 2>&1')
    print(f"Bind result: {output}")
    
    # Check if it worked
    print('\n=== CHECK DRIVER ===')
    output, _ = run_cmd('cat /sys/bus/pci/devices/0000:01:00.0/driver 2>/dev/null || echo "No driver"')
    print(f"Driver after bind: {output}")
    
    # Check dmesg for errors
    print('\n=== DMESG ===')
    output, _ = run_cmd('dmesg | grep -i "mt79\|7927\|pci" | tail -20')
    print(output)
    
    # Try manual device creation
    print('\n=== CHECK DEVICES ===')
    output, _ = run_cmd('ls -la /sys/bus/pci/devices/0000:01:00.0/')
    print(output[:1000])
    
    # Check if mt7921e has any devices
    print('\n=== MT7921E DEVICES ===')
    output, _ = run_cmd('ls -la /sys/bus/pci/drivers/mt7921e/')
    print(output)
    
    # Try echo device ID to new_id
    print('\n=== TRY NEW ID ===')
    output, _ = run_cmd('echo "14c3 7927" > /sys/bus/pci/drivers/mt7921e/new_id 2>&1')
    print(f"New ID result: {output}")
    
    # Try bind again
    print('\n=== REBIND ===')
    output, _ = run_cmd('echo -n "0000:01:00.0" > /sys/bus/pci/drivers/mt7921e/bind 2>&1')
    print(f"Re-bind: {output}")
    
    # Check dmesg again
    print('\n=== FINAL DMESG ===')
    output, _ = run_cmd('dmesg | tail -20')
    print(output)
    
    # Check wireless devices
    print('\n=== FINAL IW DEV ===')
    output, _ = run_cmd('iw dev 2>&1')
    print(output)
    
    client.close()
    print('\n=== DONE ===', file=sys.stderr)
    
except Exception as e:
    print(f'ERROR: {str(e)}', file=sys.stderr)
    import traceback
    traceback.print_exc()
