# Vendored SQLCipher runtime

`e_sqlcipher.dll` is the SQLCipher 4 build shipped in the
`SQLitePCLRaw.lib.e_sqlcipher` NuGet package (version 2.1.10,
`runtimes/win-x64/native/e_sqlcipher.dll`). It is the SQLite/SQLCipher
implementation the native `iris_core.dll` links against — the bundled
`third_party/sqlite3/sqlite3.c` has no codec and cannot open an encrypted store.

The vendored DLL is built with FTS5 (the app schema's `context_chunks`
triggers need it).

`e_sqlcipher.lib` is an import library generated from the DLL's export table:

```
dumpbin /nologo /exports e_sqlcipher.dll > exports.txt
# every exported name becomes a line in e_sqlcipher.def (300 names;
# sqlite3_version / sqlite3_temp_directory / sqlite3_data_directory are DATA)
lib /nologo /def:e_sqlcipher.def /machine:x64 /out:e_sqlcipher.lib
```

`e_sqlcipher.dll` is copied next to `iris_core.dll` in `backend/native/` by the
CMake post-build step. `backend/gateway/iris_ffi.py` calls
`os.add_dll_directory` on that folder before `ctypes.CDLL`, because Windows does
not search a module's own directory for its imports.
