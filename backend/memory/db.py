"""
Database utilities for IRIS Memory Foundation.

Provides encrypted SQLite connections via SQLCipher.
All memory access goes through this module — never raw sqlite3.connect().

Dev-mode fallback: when sqlcipher3 is not available (e.g. Windows + Python 3.13
where no pre-built wheel exists), the module falls back to plain sqlite3 with a
WARNING. The connection interface is identical — only the at-rest encryption is
absent. Set IRIS_MEMORY_ENCRYPTION=1 to force an error instead of falling back.
"""

import logging
import os
import random
import sqlite3
import time
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

# Suppress repeated sqlcipher3 fallback warnings — only warn once per process.
_sqlcipher_warned: bool = False

# Default configuration values
DEFAULT_CIPHER_PAGE_SIZE = 4096
DEFAULT_KDF_ITERATIONS = 64000

# D4g: EpisodicStore, SemanticStore, and MemoryInterface's Mycelium layer each
# open their OWN connection to the same data/memory.db (see episodic.py /
# semantic.py / interface.py — all three call open_encrypted_memory()
# independently). WAL mode (set below) lets readers proceed without
# blocking, but two of these connections writing at nearly the same moment
# (e.g. _store_document_data's episodic.fragment_and_store racing a Mycelium
# write from another DER step) still serialize on the single-writer lock.
# SQLite's default busy_timeout is 0ms, so the loser raised "database is
# locked" immediately instead of waiting the other transaction out — exactly
# the T36 smoke evidence (document_data + episodic chunk store, 07:45:28-44).
# 5s covers the write path here (single INSERT/UPDATE statements, not long
# scans) without risking a hung request.
DEFAULT_BUSY_TIMEOUT_MS = 5000

# Session-326: shared "database is locked" retry. busy_timeout (5s) covers
# brief contention, but a burst of concurrent DER writers (26x locked in the
# 7-min stall) outlasts it. Retries LOCKED errors only, jittered backoff
# (~2s worst case) so a thundering herd does not wake in lock-step, then
# re-raises so each call site keeps its own failure semantics
# (warn-and-continue at fragment/doc writes). Non-locked errors never retry.
# sqlcipher3 raises its own OperationalError type, so the check matches by
# class name, not by sqlite3 identity.
_LOCKED_RETRY_ATTEMPTS = 6
_LOCKED_RETRY_BASE_S = 0.05
_LOCKED_RETRY_MAX_S = 1.0


def is_locked_error(exc: BaseException) -> bool:
    """True when *exc* is a SQLite 'database is locked' failure."""
    try:
        return (
            type(exc).__name__ == "OperationalError"
            and "locked" in str(exc).lower()
        )
    except Exception:
        return False


def locked_retry(fn, *, label: str = "db-write"):
    """Run zero-arg ``fn``; retry a locked DB with bounded backoff.

    Returns ``fn()``'s value. Re-raises the last locked error after the
    attempts run out, and any non-locked error at once. Never raises
    anything ``fn`` did not raise itself."""
    _last: Optional[BaseException] = None
    for _attempt in range(_LOCKED_RETRY_ATTEMPTS):
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001 — classified below
            if not is_locked_error(exc):
                raise
            _last = exc
            if _attempt < _LOCKED_RETRY_ATTEMPTS - 1:
                _sleep = min(
                    _LOCKED_RETRY_MAX_S,
                    _LOCKED_RETRY_BASE_S * (2 ** _attempt) * (0.5 + random.random()),
                )
                logger.info(
                    "[db] %s locked (try %d/%d) — backing off %.2fs",
                    label, _attempt + 1, _LOCKED_RETRY_ATTEMPTS, _sleep,
                )
                time.sleep(_sleep)
    assert _last is not None
    raise _last

# Set IRIS_MEMORY_ENCRYPTION=1 to disable fallback and require sqlcipher3.
_REQUIRE_ENCRYPTION = os.environ.get("IRIS_MEMORY_ENCRYPTION", "0") == "1"

# A SQLCipher file does NOT start with the plaintext magic, because SQLCipher
# encrypts the header too. So the first 16 bytes identify the format with no
# ambiguity, and every caller that must know the format reads them here.
PLAIN_SQLITE_MAGIC = b"SQLite format 3\x00"


def is_plaintext_store(db_path: str) -> bool:
    """True when the file on disk is a PLAINTEXT SQLite database.

    False for a missing or unreadable file (there is nothing to convert) and
    for an encrypted file (its header is ciphertext).
    """
    try:
        with open(db_path, "rb") as fh:
            return fh.read(16).startswith(PLAIN_SQLITE_MAGIC)
    except OSError:
        return False


_READ_HEADS = ("SELECT", "WITH")


class AppStoreConnection(sqlite3.Connection):
    """A plaintext store connection that knows its file, so app_write can
    route its writes to the store's one writer without a database call.

    Reads run on the CALLING THREAD's own connection when the native writer
    owns the file. A connection runs one statement at a time, so a background
    scan on a shared connection held the answer path's reads: 16 s in
    _store_document_data behind recall_prior_research's 56k-chunk scan, 4+ s
    behind the memory lane (live 2026-10-04). With the one writer nothing
    writes on the shared connection (the scan test enforces it), so a read on
    a per-thread connection sees the same committed rows - and WAL readers on
    separate connections never wait on each other. Writes, and any store the
    native writer does not own (tests, an encrypted store), stay here."""

    store_path: str = ""

    def execute(self, sql, parameters=(), /):
        if (self.store_path and isinstance(sql, str)
                and not getattr(_LANE_CONNS, "opening", False)  # its own open
                and sql.lstrip()[:6].upper().startswith(_READ_HEADS)
                and owns_store(self)):
            own = lane_connection(self)
            if own is not self:
                return _routed_read(self, own, sql, parameters)
        return super().execute(sql, parameters)


def _routed_read(conn, own, sql, parameters):
    """Run a read on this thread's own connection AS ``conn`` would.

    The per-thread connection is opened bare, so a caller's ``row_factory``
    never reached it: a caller that set sqlite3.Row and read rows by column
    name got plain tuples (live 2026-11-09, every boot: "[memory_api]
    snapshot warm-up failed ... TypeError: tuple indices must be integers or
    slices, not str"). A cursor takes the factory when it is created, so
    setting it per call is safe for the cursors other callers still hold."""
    if own.row_factory is not conn.row_factory:
        own.row_factory = conn.row_factory
    if own.text_factory is not conn.text_factory:
        own.text_factory = conn.text_factory
    return own.execute(sql, parameters)


def _plain_store_connection(db_path) -> "AppStoreConnection":
    conn = sqlite3.connect(str(db_path), check_same_thread=False,
                           factory=AppStoreConnection)
    try:
        conn.store_path = os.path.normcase(os.path.abspath(str(db_path)))
    except Exception:  # noqa: BLE001 - no path = writes stay on this connection
        conn.store_path = ""
    return conn


_ENC_CONN_FACTORY = None


def _encrypted_store_connection_class():
    """A sqlcipher3 connection that knows its file — same contract as
    AppStoreConnection.

    A C connection carries no attributes, so the subclass is the only place
    ``store_path`` can live. Without it ``app_write`` saw no path, wrote on the
    Python connection while the native writer also wrote, and every memory
    event failed with "database is locked" (measured 2026-10-31, after the
    native engine gained SQLCipher support and actually became the writer).
    """
    global _ENC_CONN_FACTORY
    if _ENC_CONN_FACTORY is None:
        import sqlcipher3

        class _EncStoreConnection(sqlcipher3.Connection):
            store_path = ""

            def execute(self, sql, parameters=(), /):
                # Same contract as AppStoreConnection: an answer-path READ runs
                # on this thread's own connection when the native writer owns
                # the file. Without this the encrypted store had ONE shared
                # connection for every thread, so a lane scan serialized the
                # recall read behind it (measured 2026-10-31: a 0.17 s retrieval
                # took 2.9-6.4 s inside the running backend).
                if (self.store_path and isinstance(sql, str)
                        and not getattr(_LANE_CONNS, "opening", False)
                        and sql.lstrip()[:6].upper().startswith(_READ_HEADS)
                        and owns_store(self)):
                    own = lane_connection(self)
                    if own is not self:
                        return _routed_read(self, own, sql, parameters)
                return super().execute(sql, parameters)

        _ENC_CONN_FACTORY = _EncStoreConnection
    return _ENC_CONN_FACTORY


def app_write(conn, sql: str, params=()) -> None:
    """ONE WRITER (2026-10-04): the one way to write the app store.

    data/memory.db is WAL: one writer at a time. Several Python connections
    and the native core each wrote it, so each write waited on the others'
    lock (busy_timeout 5 s) and failed (live 2026-10-04: a 22 s gap in a 42 s
    reply; 8 lost rows in 5 tasks). Here a write to the file the native core
    owns is queued on its writer thread (group commit, the caller never
    waits). Any other connection (tests, other files, an encrypted store the
    native core cannot open) writes as before. A reader of a row it has just
    written calls app_flush() first. Raises like conn.execute on the
    fallback path; never on the queued path."""
    path = getattr(conn, "store_path", "")
    if path:
        from backend.gateway.iris_ffi import ffi_native_write

        if ffi_native_write(path, sql, params):
            return
    try:
        conn.execute(sql, params)
        conn.commit()
    except Exception:
        # A failed statement left the implicit transaction (and the WAL write
        # lock) open on a SHARED connection until some later commit (2026-11-09
        # audit). Close it here, then raise as before.
        try:
            conn.rollback()
        except Exception as _rb_exc:  # noqa: BLE001 - the original error wins
            logger.warning("[db] app_write rollback failed: %r", _rb_exc)
        raise


_LANE_CONNS = __import__("threading").local()


def lane_connection(conn):
    """This thread's OWN connection to ``conn``'s store file (opened once per
    thread, kept; AppStoreConnection.execute sends every read here): a side
    lane's reads must not hold the connection the answer path reads on. A
    connection serializes its statements, so a slow lane scan on the SHARED
    mycelium connection held the answer path's recall read 4+ s (live
    2026-10-04); WAL readers on separate connections never wait on each other. Writes still go through app_write (the native one writer). A
    connection without a store path (tests, other files) is returned as is."""
    path = getattr(conn, "store_path", "")
    # A str only (2026-11-11): a MagicMock stand-in answers every attribute, and
    # open(MagicMock) is open(fd 1) (its __index__ is 1) - the header probe then
    # CLOSED the process's stdout (pytest died with "Bad file descriptor" in
    # about half the runs of test_envelope_loop_behavior, finding F5).
    if not isinstance(path, str) or not path:
        return conn
    conns = getattr(_LANE_CONNS, "by_path", None)
    if conns is None:
        conns = _LANE_CONNS.by_path = {}
    own = conns.get(path)
    if own is None:
        _LANE_CONNS.opening = True  # the open's own probe reads stay on it
        try:
            own = conns[path] = open_encrypted_memory(path, b"")
        except Exception as exc:  # noqa: BLE001 - the shared one still works
            logger.warning("[db] lane connection not opened (%s): %s", path, exc)
            return conn
        finally:
            _LANE_CONNS.opening = False
    return own


def owns_store(conn) -> bool:
    """True when app_write on ``conn`` is queued on the native writer."""
    path = getattr(conn, "store_path", "")
    if not path:
        return False
    from backend.gateway.iris_ffi import ffi_native_owns

    return ffi_native_owns(path)


_LAST_WRITE_LOSSES = {"failed": 0, "dropped": 0}


def report_native_write_losses(context: str = "") -> dict:
    """Log the rows the native writer FAILED or DROPPED since the last call.

    app_write returns once a row is queued, so a row lost inside the native
    queue was never logged or counted anywhere but ffi_native_write_stats(),
    which only a test read (2026-11-09 audit). Returns the growth; a WARNING
    is logged only when it is non-zero. Never raises."""
    try:
        from backend.gateway.iris_ffi import ffi_native_write_stats

        st = ffi_native_write_stats() or {}
        grew = {k: int(st.get(k, 0) or 0) - _LAST_WRITE_LOSSES[k] for k in _LAST_WRITE_LOSSES}
        for k in _LAST_WRITE_LOSSES:
            _LAST_WRITE_LOSSES[k] = int(st.get(k, 0) or 0)
        if any(v > 0 for v in grew.values()):
            logger.warning(
                "[db] native writer lost rows (ctx=%s): failed +%d dropped +%d "
                "(totals queued=%s written=%s failed=%s dropped=%s)",
                context or "-", grew["failed"], grew["dropped"], st.get("queued"),
                st.get("written"), st.get("failed"), st.get("dropped"))
        return grew
    except Exception as exc:  # noqa: BLE001 - a diagnostic never fails a turn
        logger.debug("[db] native write stats unreadable: %r", exc)
        return {}


def app_flush(timeout_s: float = 5.0) -> bool:
    """Wait until every queued app-store write is on disk. True = drained.
    Only a reader that DECIDES on a row it (or an earlier job) just wrote
    calls this; a steering read uses the last settled rows."""
    from backend.gateway.iris_ffi import ffi_native_flush

    t0 = time.perf_counter()
    ok = ffi_native_flush(timeout_s)
    waited = time.perf_counter() - t0
    if waited > 0.3:  # a flush on a live path is a cost: make it visible
        import sys as _sys

        _f = _sys._getframe(1)
        logger.info("[db] app_flush waited %.2fs caller=%s:%s", waited,
                    _f.f_code.co_filename.rsplit("\\", 1)[-1], _f.f_code.co_name)
    return ok


def app_memory_key() -> bytes:
    """The key for a process that opens the store DIRECTLY (scripts, evals).

    Session key (a dashboard unlock) wins, then the OS keychain, then a zero key
    that a plaintext store simply ignores. 2026-10-31: after the store was
    encrypted, the hardcoded zero key in maintenance scripts could not open it.
    """
    try:
        from backend.core.biometric import KeyStorage, session_memory_key

        return session_memory_key() or KeyStorage.retrieve_key() or b"\0" * 32
    except Exception:  # noqa: BLE001 - a caller falls back to the plaintext form
        return b"\0" * 32


def row_factory_for(conn):
    """The Row class that belongs to ``conn``'s module.

    A sqlcipher3 connection cannot use ``sqlite3.Row``: the factory is called
    with a sqlcipher3 Cursor and raises "Row() argument 1 must be
    sqlite3.Cursor" (measured 2026-10-31 on the memory snapshot read).

    The connection may be a SUBCLASS defined in THIS module (``store_path``
    needs a Python subclass of the C type), so ``type(conn).__module__`` is not
    reliable - ask the base class instead (measured again 2026-11-01, cold boot:
    the snapshot warm-up failed on exactly that).
    """
    try:
        import sqlcipher3

        if isinstance(conn, sqlcipher3.Connection):
            return sqlcipher3.Row
    except Exception:  # noqa: BLE001 - no sqlcipher3: plain sqlite
        pass
    return sqlite3.Row


def open_store_read_only(db_path: str):
    """Open the app store for READING, whatever its format.

    A plaintext file opens with sqlite3 and ``mode=ro``. An ENCRYPTED file
    cannot be opened by sqlite3 at all ("file is not a database"), so it opens
    through the same SQLCipher path as the app and is locked with
    ``query_only``. The header decides — never a caller's assumption (D6,
    2026-10-31: the memory snapshot warm-up failed on the live store because it
    assumed plaintext).
    """
    if is_plaintext_store(db_path):
        from urllib.parse import quote

        p = Path(db_path)
        return sqlite3.connect(
            "file:" + quote(p.as_posix(), safe="/:") + "?mode=ro",
            uri=True,
            timeout=5.0,
        )
    conn = open_encrypted_memory(db_path, b"")
    conn.execute("PRAGMA query_only = ON")
    return conn


def open_encrypted_memory(db_path: str, biometric_key: bytes):
    """
    Opens the memory database, preferring SQLCipher AES-256 encryption.

    Falls back to plain sqlite3 when sqlcipher3 is not installed and
    IRIS_MEMORY_ENCRYPTION is not set to '1'. The connection interface is
    identical in both cases.

    Args:
        db_path: Path to the database file (e.g., "data/memory.db")
        biometric_key: 32-byte key derived from platform biometric API at app startup.
                      Unused in fallback mode (no encryption key applied).

    Returns:
        Connection: Configured sqlite connection (sqlcipher3 or sqlite3)

    Raises:
        ImportError: If sqlcipher3 is not installed and IRIS_MEMORY_ENCRYPTION=1
        RuntimeError: If database cannot be opened or configured
    """
    # Ensure parent directory exists
    db_file = Path(db_path)
    db_file.parent.mkdir(parents=True, exist_ok=True)

    # ── Session 365: DETECT the file's format instead of ASSUMING it ────────
    # This function used to try sqlcipher3 first and fall back to plain sqlite3
    # only when sqlcipher3 could not be IMPORTED. That was correct while this
    # machine had no sqlcipher3 wheel — but sqlcipher3 is now installed, so the
    # encrypted branch is taken against a PLAINTEXT data/memory.db and
    # `PRAGMA key` makes SQLCipher reject it ("file is not a database").
    #
    # The blast radius is far larger than a failed open: initialise_memory()
    # raises, no MemoryInterface is constructed, ffi_init_engine() (its only
    # caller) is therefore never called, `_engine` stays None, and the ENTIRE
    # Oracle calibration ledger silently refuses every row — measured as 14
    # ingest attempts / 14 refusals in a single turn, with nothing in the log
    # naming the cause.
    #
    # The header is unambiguous: a SQLCipher file does NOT start with the
    # plaintext magic, because SQLCipher encrypts the header too. So read it
    # and pick the matching reader.
    #
    # Deliberately NARROW: only a POSITIVELY identified plaintext file switches
    # reader. A missing or empty file keeps the previous preference (SQLCipher),
    # so encryption-at-rest for new databases is unchanged.
    _detected_plain = is_plaintext_store(db_path)
    if _detected_plain:
        logger.info(
            "[db] %s is an UNENCRYPTED SQLite file (plaintext header) — "
            "opening with sqlite3 rather than SQLCipher", db_path,
        )
        conn = _plain_store_connection(db_path)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA cache_size=-20000;")
        conn.execute("PRAGMA temp_store=MEMORY;")
        conn.execute("PRAGMA mmap_size=268435456;")
        conn.execute(f"PRAGMA busy_timeout={DEFAULT_BUSY_TIMEOUT_MS};")
        conn.execute("SELECT count(*) FROM sqlite_master")
        return conn

    # A caller that passes no key (lane connections, maintenance scripts) gets
    # the key the app stores at startup. Before 2026-10-31 the store was
    # plaintext, so b"" was harmless; after encryption it produced
    # "file is not a database" on every such call. Plaintext files returned
    # above and never do a keychain read.
    if not biometric_key:
        try:
            from backend.core.biometric import session_memory_key

            biometric_key = session_memory_key() or b""
        except Exception:  # noqa: BLE001 — the keychain read below still runs
            biometric_key = b""
    if not biometric_key:
        try:
            from backend.core.biometric import KeyStorage

            biometric_key = KeyStorage.retrieve_key() or b""
        except Exception as _key_exc:  # noqa: BLE001 — reported by the open below
            logger.debug("[db] no keychain key for %s: %s", db_path, _key_exc)

    # Try sqlcipher3 first
    try:
        import sqlcipher3 as _sqlcipher3
        conn = _sqlcipher3.connect(
            str(db_path), check_same_thread=False,
            factory=_encrypted_store_connection_class(),
        )
        try:
            conn.store_path = os.path.normcase(os.path.abspath(str(db_path)))
        except Exception:  # noqa: BLE001 - no path = writes stay on this one
            pass
        try:
            key_hex = biometric_key.hex()
            # RAW key, not a passphrase (D6, 2026-10-31). SQLCipher reads
            # PRAGMA key='<64 hex chars>' as a PASSPHRASE and runs PBKDF2 over
            # the text; the x'...' form uses the 32 bytes directly. The store
            # exporter (biometric.encrypt_plaintext_store) writes the raw form,
            # so the opener must use the same one: measured "hmac check failed
            # for pgno=1" on a store the exporter had just verified with x'...'.
            conn.execute(f"PRAGMA key=\"x'{key_hex}'\"")
            conn.execute(f"PRAGMA cipher_page_size={DEFAULT_CIPHER_PAGE_SIZE}")
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA synchronous=NORMAL;")
            # 128 MB, not 20: the FTS index and the 1024-bit fingerprint rows
            # are read on every recall, and a 20 MB cache thrashed them (the
            # keyword leg measured 1-3 s per call in the running backend vs
            # 0.11 s in a quiet process, 2026-10-31).
            conn.execute("PRAGMA cache_size=-131072;")
            conn.execute("PRAGMA temp_store=MEMORY;")
            conn.execute("PRAGMA mmap_size=268435456;")
            # D4g: wait for a competing writer instead of failing immediately
            # (see DEFAULT_BUSY_TIMEOUT_MS comment above).
            conn.execute(f"PRAGMA busy_timeout={DEFAULT_BUSY_TIMEOUT_MS};")
            conn.execute("SELECT count(*) FROM sqlite_master")
            logger.info(f"[db] Opened encrypted memory database: {db_path}")
            return conn
        except Exception as e:
            conn.close()
            logger.error(f"[db] Failed to configure encrypted database: {e}")
            raise RuntimeError(f"Failed to open encrypted memory database: {e}") from e

    except ImportError:
        if _REQUIRE_ENCRYPTION:
            raise ImportError(
                "sqlcipher3 not installed and IRIS_MEMORY_ENCRYPTION=1. "
                "See docs/architecture/MEMORY_SETUP.md for platform-specific instructions."
            )
        global _sqlcipher_warned
        if not _sqlcipher_warned:
            _sqlcipher_warned = True
            logger.warning(
                "[db] sqlcipher3 not available — falling back to unencrypted sqlite3. "
                "Memory data is NOT encrypted at rest. "
                "To suppress: install sqlcipher3. "
                "To require encryption: set IRIS_MEMORY_ENCRYPTION=1."
            )
        conn = _plain_store_connection(db_path)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA cache_size=-20000;")
        conn.execute("PRAGMA temp_store=MEMORY;")
        conn.execute("PRAGMA mmap_size=268435456;")
        # D4g: same busy_timeout as the encrypted branch above — this is the
        # branch that produced the "database is locked" evidence. NOTE
        # (session 365): the old comment here claimed this branch is active
        # because this machine has "no sqlcipher3 wheel". That is no longer
        # true — sqlcipher3 IS installed — which is exactly why a plaintext
        # data/memory.db started being opened with a key. The header detection
        # at the top of this function now routes a plaintext file here
        # regardless of whether sqlcipher3 is importable.
        conn.execute(f"PRAGMA busy_timeout={DEFAULT_BUSY_TIMEOUT_MS};")
        conn.execute("SELECT count(*) FROM sqlite_master")
        logger.info(f"[db] Opened unencrypted (dev) memory database: {db_path}")
        return conn


def verify_encryption(conn: "sqlcipher3.Connection") -> bool:
    """
    Verify that the database connection is properly encrypted.
    
    This is a test function that attempts to verify encryption is active.
    It should be called once after opening the database.
    
    Args:
        conn: SQLCipher connection to verify
    
    Returns:
        True if encryption is verified, False otherwise
    """
    try:
        # Attempt to read the cipher settings
        cursor = conn.execute("PRAGMA cipher_page_size")
        page_size = cursor.fetchone()[0]
        
        cursor = conn.execute("PRAGMA kdf_iter")
        kdf_iter = cursor.fetchone()[0]
        
        logger.debug(f"[db] Encryption verified: page_size={page_size}, kdf_iter={kdf_iter}")
        return True
        
    except Exception as e:
        logger.warning(f"[db] Could not verify encryption settings: {e}")
        return False


def is_sqlcipher_available() -> bool:
    """
    Check if sqlcipher3 is available without importing it.
    
    Returns:
        True if sqlcipher3 can be imported, False otherwise
    """
    try:
        import sqlcipher3
        return True
    except ImportError:
        return False


# Type alias — accepts either sqlcipher3.Connection or sqlite3.Connection
from typing import Union
Connection = Union["sqlcipher3.Connection", "sqlite3.Connection"]


PIN_LINKS_UNIQUE_INDEX_SQL = (
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_pin_links_unique ON mycelium_pin_links"
    "(source_type, source_id, target_type, target_id, relationship)"
)


def initialise_mycelium_schema(conn) -> None:
    """
    Create all Mycelium coordinate-graph tables and indexes in the encrypted database.

    Safe to call on every startup — all statements use IF NOT EXISTS.
    Must be called AFTER the existing v1.5 schema is initialised (episodic, semantic tables).
    Topology tables (mycelium_charts, mycelium_trajectories) are added here as Block 2
    so that FK references to mycelium_landmarks resolve correctly.

    Args:
        conn: Open, authenticated SQLCipher connection to data/memory.db.
              MUST be the shared connection — never open a second connection.
    """
    logger.info("[db] Initialising Mycelium schema (v1.5 + Topology v2.0)")

    # -------------------------------------------------------------------------
    # Block 1 — Foundation tables (FK order: nodes before edges, landmarks before
    # landmark_edges, etc.)
    # -------------------------------------------------------------------------
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS mycelium_nodes (
            node_id       TEXT PRIMARY KEY,
            space_id      TEXT NOT NULL,
            coordinates   BLOB NOT NULL,
            label         TEXT,
            confidence    REAL DEFAULT 0.5,
            created_at    REAL NOT NULL,
            updated_at    REAL NOT NULL,
            access_count  INTEGER DEFAULT 0,
            last_accessed REAL
        );

        CREATE TABLE IF NOT EXISTS mycelium_edges (
            edge_id          TEXT PRIMARY KEY,
            from_node_id     TEXT NOT NULL REFERENCES mycelium_nodes(node_id),
            to_node_id       TEXT NOT NULL REFERENCES mycelium_nodes(node_id),
            score            REAL NOT NULL DEFAULT 0.5,
            edge_type        TEXT NOT NULL,
            traversal_count  INTEGER DEFAULT 0,
            hit_count        INTEGER DEFAULT 0,
            miss_count       INTEGER DEFAULT 0,
            decay_rate       REAL DEFAULT 0.005,
            created_at       REAL NOT NULL,
            last_traversed   REAL,
            -- REQ-26 (T40): observation count — the evidence the score
            -- expresses. The update magnitude diminishes as it grows
            -- (alpha = 1/(1+count)), so the 100th observation moves belief
            -- less than the 1st: a posterior, not a reinforcement rule.
            -- Decay NEVER touches this column (decay is forgetting, not an
            -- observation — REQ-26 AC7).
            observation_count INTEGER DEFAULT 0,
            UNIQUE(from_node_id, to_node_id)
        );

        CREATE TABLE IF NOT EXISTS mycelium_traversals (
            traversal_id     TEXT PRIMARY KEY,
            session_id       TEXT NOT NULL,
            task_summary     TEXT,
            path_node_ids    TEXT NOT NULL,
            path_score       REAL,
            outcome          TEXT,
            tokens_saved     INTEGER,
            delta_compressed INTEGER DEFAULT 0,
            created_at       REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS mycelium_spaces (
            space_id    TEXT PRIMARY KEY,
            axes        TEXT NOT NULL,
            dtype       TEXT NOT NULL,
            value_range TEXT NOT NULL,
            description TEXT,
            active      INTEGER DEFAULT 1
        );

        CREATE TABLE IF NOT EXISTS mycelium_landmarks (
            landmark_id         TEXT PRIMARY KEY,
            label               TEXT,
            task_class          TEXT NOT NULL,
            coordinate_cluster  TEXT NOT NULL,
            traversal_sequence  TEXT NOT NULL,
            cumulative_score    REAL NOT NULL,
            micro_abstract      BLOB,
            micro_abstract_text TEXT,
            activation_count    INTEGER DEFAULT 0,
            is_permanent        INTEGER DEFAULT 0,
            conversation_ref    TEXT,
            absorbed            INTEGER,
            created_at          REAL NOT NULL,
            last_activated      REAL
        );

        CREATE TABLE IF NOT EXISTS mycelium_landmark_edges (
            edge_id            TEXT PRIMARY KEY,
            from_landmark_id   TEXT NOT NULL REFERENCES mycelium_landmarks(landmark_id),
            to_landmark_id     TEXT NOT NULL REFERENCES mycelium_landmarks(landmark_id),
            score              REAL NOT NULL DEFAULT 0.5,
            edge_type          TEXT NOT NULL,
            traversal_count    INTEGER DEFAULT 0,
            hit_count          INTEGER DEFAULT 0,
            miss_count         INTEGER DEFAULT 0,
            created_at         REAL NOT NULL,
            last_traversed     REAL,
            UNIQUE(from_landmark_id, to_landmark_id)
        );

        CREATE TABLE IF NOT EXISTS mycelium_conflicts (
            conflict_id      TEXT PRIMARY KEY,
            space_id         TEXT NOT NULL,
            axis             TEXT NOT NULL,
            value_a          REAL NOT NULL,
            source_a         TEXT NOT NULL,
            value_b          REAL NOT NULL,
            source_b         TEXT NOT NULL,
            resolved_value   REAL NOT NULL,
            resolution_basis TEXT NOT NULL,
            landmark_ref     TEXT,
            created_at       REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS mycelium_profile (
            section_id      TEXT PRIMARY KEY,
            space_id        TEXT NOT NULL,
            render_order    INTEGER NOT NULL,
            prose           TEXT NOT NULL,
            source_node_ids TEXT NOT NULL,
            source_lm_ids   TEXT,
            dirty           INTEGER DEFAULT 0,
            last_rendered   REAL NOT NULL,
            word_count      INTEGER
        );

        CREATE TABLE IF NOT EXISTS mycelium_landmark_merges (
            merge_id         TEXT PRIMARY KEY,
            survivor_id      TEXT NOT NULL,
            absorbed_id      TEXT NOT NULL,
            overlap_score    REAL NOT NULL,
            pre_merge_score_s REAL NOT NULL,
            pre_merge_score_a REAL NOT NULL,
            post_merge_score  REAL NOT NULL,
            created_at        REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS mycelium_episode_index (
            idx_id           TEXT PRIMARY KEY,
            episode_id       TEXT NOT NULL,
            session_id       TEXT NOT NULL,
            node_ids         TEXT NOT NULL,
            space_ids        TEXT NOT NULL,
            landmark_id      TEXT,
            coordinate_hash  TEXT NOT NULL,
            source_channel   INTEGER,
            created_at       REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS mycelium_mcp_registry (
            server_id     TEXT PRIMARY KEY,
            url           TEXT NOT NULL,
            content_hash  TEXT NOT NULL,
            registered_at REAL NOT NULL
        );

        -- Kyudo durable immune memory: every quorum signal, clean-session
        -- fade and reorganization reset. shadow=1 rows are measured, never
        -- counted. Trimmed to the newest QUORUM_LOG_RETAIN rows (kyudo.py).
        CREATE TABLE IF NOT EXISTS mycelium_quorum_log (
            id            INTEGER PRIMARY KEY,
            ts            REAL NOT NULL,
            session_id    TEXT,
            signal_type   TEXT NOT NULL,
            weight        REAL,
            threat_after  REAL,
            shadow        INTEGER DEFAULT 0,
            detail        TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_quorum_log_ts
            ON mycelium_quorum_log(ts);
    """)

    # -------------------------------------------------------------------------
    # Block 2 — PiN layer + Cross-project landmark bridges
    # PiN = Primordial Information Node: any knowledge artifact anchored to
    # IRIS memory — files, folders, docs, images, decisions, URLs, fragments.
    # -------------------------------------------------------------------------
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS mycelium_pins (
            pin_id       TEXT PRIMARY KEY,
            title        TEXT NOT NULL,
            pin_type     TEXT DEFAULT 'note',   -- 'note'|'file'|'folder'|'image'|'doc'|'url'|'decision'|'fragment'
            content      TEXT,                  -- markdown body or description
            tags         TEXT DEFAULT '[]',     -- JSON array
            file_refs    TEXT DEFAULT '[]',     -- JSON array of file/folder paths
            image_refs   TEXT DEFAULT '[]',     -- JSON array of image paths/URLs
            url_refs     TEXT DEFAULT '[]',     -- JSON array of external URLs
            project_id   TEXT,                  -- optional project scope
            origin_id    TEXT,                  -- instance UUID that created this PiN
            created_at   REAL NOT NULL,
            updated_at   REAL NOT NULL,
            is_permanent INTEGER DEFAULT 0      -- 1 = never decays
        );

        CREATE TABLE IF NOT EXISTS mycelium_pin_links (
            link_id      INTEGER PRIMARY KEY AUTOINCREMENT,
            source_type  TEXT NOT NULL,         -- 'pin' | 'landmark' | 'episode' | 'node'
            source_id    TEXT NOT NULL,
            target_type  TEXT NOT NULL,
            target_id    TEXT NOT NULL,
            relationship TEXT NOT NULL,         -- 'documents'|'references'|'implements'|'depends_on'|'contains'|'related_to'
            weight       REAL DEFAULT 1.0,
            created_at   REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS mycelium_landmark_bridges (
            bridge_id              TEXT PRIMARY KEY,
            local_landmark_id      TEXT NOT NULL REFERENCES mycelium_landmarks(landmark_id),
            remote_project_id      TEXT,        -- project scope (nullable = global)
            remote_instance_id     TEXT,        -- origin instance UUID
            remote_landmark_name   TEXT NOT NULL,
            remote_landmark_id     TEXT,        -- optional direct landmark ID
            confidence             REAL DEFAULT 1.0,
            bridge_type            TEXT DEFAULT 'equivalent',  -- 'equivalent'|'similar'|'inverse'
            notes                  TEXT,
            created_at             REAL NOT NULL
        );
    """)

    # -------------------------------------------------------------------------
    # Block 3 — Topology v2.0 tables (FK references mycelium_landmarks above)
    # -------------------------------------------------------------------------
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS mycelium_charts (
            position_id  TEXT PRIMARY KEY,
            landmark_id  TEXT NOT NULL REFERENCES mycelium_landmarks(landmark_id),
            session_id   TEXT NOT NULL,
            x            REAL NOT NULL,
            y            REAL NOT NULL,
            z            REAL NOT NULL,
            primitive    TEXT NOT NULL,
            confidence   REAL NOT NULL,
            created_at   REAL NOT NULL,
            stale        INTEGER DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS mycelium_trajectories (
            trajectory_id     TEXT PRIMARY KEY,
            landmark_id       TEXT NOT NULL UNIQUE REFERENCES mycelium_landmarks(landmark_id),
            z_values          TEXT NOT NULL,
            z_trend           REAL NOT NULL,
            primitive_history TEXT NOT NULL,
            staleness_count   INTEGER DEFAULT 0,
            last_updated      REAL NOT NULL
        );
    """)

    # -------------------------------------------------------------------------
    # All indexes — Foundation + Topology
    # -------------------------------------------------------------------------
    conn.executescript("""
        -- Foundation indexes
        CREATE INDEX IF NOT EXISTS idx_nodes_space
            ON mycelium_nodes(space_id);
        CREATE INDEX IF NOT EXISTS idx_edges_from
            ON mycelium_edges(from_node_id);
        CREATE INDEX IF NOT EXISTS idx_edges_score
            ON mycelium_edges(score DESC);
        CREATE INDEX IF NOT EXISTS idx_traversals_session
            ON mycelium_traversals(session_id);
        CREATE INDEX IF NOT EXISTS idx_landmarks_task_class
            ON mycelium_landmarks(task_class);
        CREATE INDEX IF NOT EXISTS idx_landmarks_score
            ON mycelium_landmarks(cumulative_score DESC);
        -- live vs absorbed (COALESCE(absorbed, 0) = 0): the memory surface's claim counts read the index, not every
        -- landmark row with its cluster and evidence JSON (2026-10-25: 4,022 rows after the wrong-merge repair)
        CREATE INDEX IF NOT EXISTS idx_landmarks_absorbed
            ON mycelium_landmarks(absorbed);
        -- ChartRegistry.get_chart_origins (topology.py) runs on the answer path
        -- inside the memory context package. Without this it SCANs every landmark
        -- row: 73 s on the first turn after start (cold pages on a hard disk,
        -- live 2026-10-19). Partial + covering: only index pages are read.
        CREATE INDEX IF NOT EXISTS idx_landmarks_chart_origin
            ON mycelium_landmarks(activation_count, landmark_id) WHERE absorbed IS NULL;
        CREATE INDEX IF NOT EXISTS idx_landmark_edges_from
            ON mycelium_landmark_edges(from_landmark_id);
        CREATE INDEX IF NOT EXISTS idx_conflicts_space
            ON mycelium_conflicts(space_id);
        CREATE INDEX IF NOT EXISTS idx_profile_space
            ON mycelium_profile(space_id);
        CREATE INDEX IF NOT EXISTS idx_profile_dirty
            ON mycelium_profile(dirty);
        CREATE INDEX IF NOT EXISTS idx_merges_survivor
            ON mycelium_landmark_merges(survivor_id);
        CREATE INDEX IF NOT EXISTS idx_epindex_episode
            ON mycelium_episode_index(episode_id);
        CREATE INDEX IF NOT EXISTS idx_epindex_session
            ON mycelium_episode_index(session_id);
        -- resonance._load_session_nodes_by_space reads the session's NEWEST
        -- row (ORDER BY created_at DESC LIMIT 1). On (session_id) alone it
        -- read and sorted all 363 session_iris rows: 0.9 s cold, 8.2 s inside
        -- a live context package (stack dumps, 2026-10-12 22:04:26).
        CREATE INDEX IF NOT EXISTS idx_epindex_session_created
            ON mycelium_episode_index(session_id, created_at);
        CREATE INDEX IF NOT EXISTS idx_epindex_landmark
            ON mycelium_episode_index(landmark_id);
        CREATE INDEX IF NOT EXISTS idx_epindex_hash
            ON mycelium_episode_index(coordinate_hash);
        CREATE INDEX IF NOT EXISTS idx_epindex_channel
            ON mycelium_episode_index(source_channel);
        CREATE INDEX IF NOT EXISTS idx_mcp_registry_server
            ON mycelium_mcp_registry(server_id);

        -- Topology v2.0 indexes
        CREATE INDEX IF NOT EXISTS idx_charts_landmark
            ON mycelium_charts(landmark_id);
        CREATE INDEX IF NOT EXISTS idx_charts_session
            ON mycelium_charts(session_id);
        CREATE INDEX IF NOT EXISTS idx_charts_primitive
            ON mycelium_charts(primitive);
        CREATE INDEX IF NOT EXISTS idx_charts_stale
            ON mycelium_charts(stale);
        CREATE INDEX IF NOT EXISTS idx_trajectories_landmark
            ON mycelium_trajectories(landmark_id);

        -- PiN + bridge indexes
        CREATE INDEX IF NOT EXISTS idx_pins_type
            ON mycelium_pins(pin_type);
        CREATE INDEX IF NOT EXISTS idx_pins_origin
            ON mycelium_pins(origin_id);
        CREATE INDEX IF NOT EXISTS idx_pins_project
            ON mycelium_pins(project_id);
        CREATE INDEX IF NOT EXISTS idx_pin_links_source
            ON mycelium_pin_links(source_type, source_id);
        CREATE INDEX IF NOT EXISTS idx_pin_links_target
            ON mycelium_pin_links(target_type, target_id);
        CREATE INDEX IF NOT EXISTS idx_bridges_local
            ON mycelium_landmark_bridges(local_landmark_id);
        CREATE INDEX IF NOT EXISTS idx_bridges_remote
            ON mycelium_landmark_bridges(remote_instance_id);
    """)

    # A link is ONE row (2026-11-22): the store refuses a copy, whatever code writes it.
    # Measured before: 56,325 rows for 301 distinct links. An old store that still holds
    # copies cannot build the index - it logs and keeps working; the offline cleanup
    # (scripts/dedup_pin_links.py) removes the copies and builds it.
    try:
        conn.execute(PIN_LINKS_UNIQUE_INDEX_SQL)
    except Exception as e:
        logger.warning(f"[db] Could not create idx_pin_links_unique (copies in the store? "
                       f"run scripts/dedup_pin_links.py): {e}")

    # -------------------------------------------------------------------------
    # Block 4 — Compound indexes for query optimization
    # -------------------------------------------------------------------------
    try:
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_ep_outcome_score
            ON episodes(outcome_type, outcome_score DESC);
        """)
    except Exception as e:
        logger.warning(f"[db] Could not create idx_ep_outcome_score: {e}")

    try:
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_chunks_session_type_zone
            ON context_chunks(session_id, chunk_type, zone);
        """)
    except Exception as e:
        logger.warning(f"[db] Could not create idx_chunks_session_type_zone: {e}")

    # ── Swarm collaboration tables ────────────────────────────────────────
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS task_collaboration (
            collab_id      TEXT PRIMARY KEY,
            task_id        TEXT NOT NULL,
            session_id     TEXT NOT NULL,
            status         TEXT NOT NULL DEFAULT 'working',
            primary_agent  TEXT NOT NULL,
            helper_agents  TEXT DEFAULT '[]',
            max_helpers    INTEGER DEFAULT 2,
            required_skills TEXT DEFAULT '[]',
            task_summary   TEXT DEFAULT '',
            context_pin_id TEXT,
            created_at     REAL NOT NULL,
            opened_at      REAL,
            completed_at   REAL
        );

        CREATE TABLE IF NOT EXISTS swarm_join_signals (
            signal_id     TEXT PRIMARY KEY,
            collab_id     TEXT NOT NULL REFERENCES task_collaboration(collab_id),
            agent_id      TEXT NOT NULL,
            signal_type   TEXT NOT NULL,
            payload       TEXT DEFAULT '{}',
            created_at    REAL NOT NULL,
            read_by       TEXT DEFAULT '[]'
        );

        CREATE INDEX IF NOT EXISTS idx_collab_task    ON task_collaboration(task_id);
        CREATE INDEX IF NOT EXISTS idx_collab_status  ON task_collaboration(status);
        CREATE INDEX IF NOT EXISTS idx_collab_session ON task_collaboration(session_id);
        CREATE INDEX IF NOT EXISTS idx_signals_collab ON swarm_join_signals(collab_id);
        CREATE INDEX IF NOT EXISTS idx_signals_type   ON swarm_join_signals(signal_type);
    """)

    # -------------------------------------------------------------------------
    # Block 5 — Idempotent column ALTERs for LIVE stores (REQ-26/T40)
    # -------------------------------------------------------------------------
    # CREATE TABLE IF NOT EXISTS above only covers NEW databases; an existing
    # store keeps its old mycelium_edges shape. Probe the live columns and add
    # the missing ones — same pattern as the episodic ALTERs (episodic.py) and
    # the iris_ffi memory_chain ALTER.
    try:
        _edge_cols = {r[1] for r in conn.execute("PRAGMA table_info(mycelium_edges)")}
        if "observation_count" not in _edge_cols:
            conn.execute(
                "ALTER TABLE mycelium_edges "
                "ADD COLUMN observation_count INTEGER DEFAULT 0"
            )
            logger.info("[db] mycelium_edges ALTER added column observation_count")
    except Exception as _oc_exc:
        logger.warning("[db] mycelium_edges observation_count ALTER skipped: %s", _oc_exc)

    # The growth/decay law's bookkeeping (mycelium/decay.py): last_decayed_at on
    # edges, landmark edges and nodes; the Kyudo source_channel on nodes.
    try:
        from backend.memory.mycelium.decay import ensure_decay_columns

        ensure_decay_columns(conn)
    except Exception as _dc_exc:
        logger.warning("[db] decay / channel column ALTER skipped: %s", _dc_exc)

    # Kyudo: legacy episode-index rows get the channel of what they index.
    try:
        from backend.memory.mycelium.kyudo import backfill_episode_index_channels

        _n = backfill_episode_index_channels(conn)
        if _n:
            logger.info("[db] episode index: %d rows given their Kyudo channel", _n)
    except Exception as _ec_exc:
        logger.warning("[db] episode index channel backfill skipped: %s", _ec_exc)

    # The spaces registry (mycelium/registry.py): each mycelium_spaces row declares
    # its Kyudo terms (write lock, decay rate, render order, ...). The rows are
    # seeded by MyceliumInterface; only the columns are added here.
    try:
        from backend.memory.mycelium.registry import ensure_space_columns

        ensure_space_columns(conn)
    except Exception as _sp_exc:
        logger.warning("[db] mycelium_spaces column ALTER skipped: %s", _sp_exc)

    # Landmark policy columns + typed-event cases (spec research-memory-chain-
    # browser D9 / Wave E). Idempotent; never blocks store init.
    try:
        from backend.memory.mycelium.landmark import ensure_landmark_policy_columns
        from backend.memory.memory_events import ensure_schema as _ensure_cases

        ensure_landmark_policy_columns(conn)
        _ensure_cases(conn)
    except Exception as _lp_exc:
        logger.warning("[db] landmark policy / memory_cases migration skipped: %s", _lp_exc)

    # Sectors, SHADOW (MEMORY-INTERFACE Part II 5.1 / W9): the registry tables, the
    # 13 topic-domain roots, and a sector for every live landmark that has none.
    # Idempotent; nothing reads the tables.
    try:
        from backend.memory.mycelium.sectors import (
            backfill_landmark_sectors,
            ensure_sector_tables,
        )

        ensure_sector_tables(conn)
        backfill_landmark_sectors(conn)
    except Exception as _sc_exc:
        logger.warning("[db] sectors tables / backfill skipped: %s", _sc_exc)

    # -------------------------------------------------------------------------
    # Block 6 — Batch execution records (vision-goal-directed-search REQ-19, T5)
    # -------------------------------------------------------------------------
    # Parent BatchRecord + linked child NodeRecords for one atomic batch
    # commit (written by save_batch_footprint, T16). New tables only, so
    # CREATE TABLE IF NOT EXISTS covers live stores with no ALTER needed.
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS batch_records (
            batch_id    TEXT PRIMARY KEY,
            tool        TEXT NOT NULL,
            session_id  TEXT NOT NULL DEFAULT '',
            item_count  INTEGER NOT NULL DEFAULT 0,
            ok_count    INTEGER NOT NULL DEFAULT 0,
            created_at  REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS batch_node_records (
            node_id     TEXT PRIMARY KEY,
            batch_id    TEXT NOT NULL REFERENCES batch_records(batch_id),
            item_key    TEXT NOT NULL,
            ok          INTEGER NOT NULL DEFAULT 0,
            result_json TEXT DEFAULT '{}',
            error       TEXT,
            created_at  REAL NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_batch_session
            ON batch_records(session_id);
        CREATE INDEX IF NOT EXISTS idx_batch_nodes_batch
            ON batch_node_records(batch_id);
    """)

    conn.commit()
    logger.info("[db] Mycelium schema initialised: 20 tables, 38 indexes")
