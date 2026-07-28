import os, sys, threading, time
import importlib.util

def check_file(path):
    print(f'Checking {path}...', flush=True)
    try:
        spec = importlib.util.spec_from_file_location("mod", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        print(f'{path} OK', flush=True)
    except Exception as e:
        print(f'{path} FAILED: {e}', flush=True)

def run():
    for d in ['tests/risk', 'tests/dashboard']:
        for root, _, files in os.walk(d):
            for file in files:
                if file.startswith('test_') and file.endswith('.py'):
                    path = os.path.join(root, file)
                    t = threading.Thread(target=check_file, args=(path,))
                    t.start()
                    t.join(timeout=2.0)
                    if t.is_alive():
                        print(f'{path} HUNG', flush=True)
                        os._exit(1)
    os._exit(0)

if __name__ == '__main__':
    run()
