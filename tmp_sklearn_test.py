import sys; sys.path.insert(0, 'U:\\PythonN')
import time, traceback
print("Testing sklearn...", flush=True)

try:
    import sklearn
    print(f"sklearn version: {sklearn.__version__}", flush=True)
    print(f"sklearn location: {sklearn.__file__}", flush=True)
except Exception as e:
    print(f"Import sklearn: {e}", flush=True)

try:
    print("Testing StandardScaler import...", flush=True)
    t0 = time.time()
    from sklearn.preprocessing import StandardScaler
    print(f"Import done in {time.time()-t0:.2f}s", flush=True)
    
    print("Creating StandardScaler instance...", flush=True)
    t1 = time.time()
    scaler = StandardScaler()
    print(f"Instance created in {time.time()-t1:.2f}s", flush=True)
    
    import numpy as np
    print("Fitting scaler...", flush=True)
    data = np.random.randn(10, 3)
    result = scaler.fit_transform(data)
    print(f"Fit transform done, shape: {result.shape}", flush=True)
except Exception as e:
    print(f"ERROR: {e}", flush=True)
    traceback.print_exc()
