import h5py, numpy as np, os
os.makedirs("sift", exist_ok=True)
f = h5py.File("sift-128-euclidean.hdf5", "r")
def write_fvecs(path, X):
    X = np.asarray(X, dtype=np.float32); n, d = X.shape
    out = np.empty((n, d + 1), dtype=np.float32)
    out[:, 0] = np.array([d], dtype=np.int32).view(np.float32)[0]
    out[:, 1:] = X
    out.tofile(path)
write_fvecs("sift/sift_base.fvecs", f["train"][:])   # 1,000,000 base vectors
write_fvecs("sift/sift_query.fvecs", f["test"][:])   # 10,000 queries
print("done")