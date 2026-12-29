"""Minimal stand-in for pytest (not installed here): approx, raises, mark.xfail/parametrize/skip, fixture no-op."""
import math, contextlib
class _Approx:
    def __init__(s, v, rel=1e-6, abs=1e-12): s.v, s.rel, s.abs = v, rel, abs
    def _one(s, o, v): return math.isclose(o, v, rel_tol=s.rel, abs_tol=s.abs)
    def __eq__(s, o):
        if isinstance(s.v, (list, tuple)):
            return len(list(o)) == len(s.v) and all(s._one(a, b) for a, b in zip(o, s.v))
        if isinstance(s.v, dict):
            return set(o) == set(s.v) and all(s._one(o[k], s.v[k]) for k in s.v)
        return s._one(o, s.v)
    def __repr__(s): return f"approx({s.v})"
def approx(v, rel=None, abs=None): return _Approx(v, rel if rel is not None else 1e-6, abs if abs is not None else 1e-12)
@contextlib.contextmanager
def raises(exc, match=None):
    try: yield
    except exc: return
    raise AssertionError(f"DID NOT RAISE {exc}")
class _Mark:
    def __getattr__(s, name):
        def deco(*a, **k):
            def wrap(f):
                f.__dict__.setdefault("_marks", []).append((name, a, k)); return f
            if name not in ("parametrize",) and len(a) == 1 and callable(a[0]) and not k: return wrap(a[0])
            return wrap
        return deco
mark = _Mark()
def fixture(*a, **k):
    if a and callable(a[0]): return a[0]
    return lambda f: f
class _Skip(Exception): pass
def importorskip(name, *a, **k):
    import importlib
    try: return importlib.import_module(name)
    except ImportError: raise _Skip(f"no module {name}")
def skip(msg="", **k): raise _Skip(msg)
skip.Exception = _Skip
def fail(msg=""): raise AssertionError(msg)
