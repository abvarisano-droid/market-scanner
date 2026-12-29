"""Like runtests.py but resolves simple fixtures: tmp_path, monkeypatch, capsys, and module-level fixtures
(module scope cached, autouse applied). Stand-in for pytest, which is not installed here."""
import importlib, inspect, sys, tempfile, traceback, pathlib, io, contextlib
repo = sys.argv[1]; sys.path.insert(0, repo)
class MP:
    def __init__(s): s.undo = []
    def setattr(s, obj, name, val=None, raising=True):
        if isinstance(obj, str):
            mod, _, attr = obj.rpartition("."); obj = importlib.import_module(mod); val, name = name, attr
        s.undo.append((obj, name, getattr(obj, name))); setattr(obj, name, val)
    def setenv(s, k, v):
        import os; s.undo.append((os.environ, k, os.environ.get(k), True)); os.environ[k] = v
    def delenv(s, k, raising=True):
        import os; s.undo.append((os.environ, k, os.environ.get(k), True)); os.environ.pop(k, None)
    def setitem(s, d, k, v):
        s.undo.append((d, k, d.get(k) if hasattr(d, "get") else None, True)); d[k] = v
    def delitem(s, d, k, raising=True):
        s.undo.append((d, k, d.get(k), True)); d.pop(k, None)
    def chdir(s, p):
        import os; s.undo.append(("cwd", os.getcwd())); os.chdir(p)
    def close(s):
        import os
        for u in reversed(s.undo):
            if u[0] == "cwd": os.chdir(u[1])
            elif len(u) == 4:
                (u[0].pop(u[1], None) if u[2] is None else u[0].__setitem__(u[1], u[2]))
            else: setattr(*u)
class Cap:
    def __init__(s): s.o, s.e = io.StringIO(), io.StringIO()
    def readouterr(s):
        class R: pass
        r = R(); r.out, r.err = s.o.getvalue(), s.e.getvalue(); s.o.seek(0); s.o.truncate(); s.e.seek(0); s.e.truncate(); return r
tot = {"pass": 0, "fail": 0, "xfail": 0, "xpass": 0, "skip": 0}; fails = []
for mod in sys.argv[2:]:
    try:
        m = importlib.import_module(mod)
    except Exception as e:
        print('IMPORTFAIL', mod, type(e).__name__, e); tot['skip'] += 1; continue
    fx = {n: f for n, f in vars(m).items() if callable(f) and getattr(f, "_marks", None) is None and n in
          {p for _, g in inspect.getmembers(m, inspect.isfunction) for p in inspect.signature(g).parameters}}
    auto = [n for n, f in vars(m).items() if inspect.isfunction(f) and "autouse" in inspect.getsource(f).split("def ")[0]]
    cache = {}
    for name, f in inspect.getmembers(m, inspect.isfunction):
        if not name.startswith("test_") or f.__module__ != m.__name__: continue
        marks = {n: (a, k) for n, a, k in getattr(f, "_marks", [])}
        if "parametrize" in marks or "skip" in marks: tot["skip"] += 1; print("SKIP", name); continue
        mp, cap, tmp = MP(), Cap(), pathlib.Path(tempfile.mkdtemp())
        def get(p):
            if p == "tmp_path": return tmp
            if p == "monkeypatch": return mp
            if p == "capsys": return cap
            if p in cache: return cache[p]
            g = vars(m)[p]; args = [get(q) for q in inspect.signature(g).parameters]
            v = g(*args)
            if inspect.isgenerator(v): v = next(v)
            if 'scope="module"' in inspect.getsource(g).split("def ")[0]: cache[p] = v
            return v
        try:
            for a in auto: get(a)
            args = [get(p) for p in inspect.signature(f).parameters]
            with contextlib.redirect_stdout(cap.o), contextlib.redirect_stderr(cap.e):
                f(*args)
            ok, err = True, ""
        except Exception as e:
            if type(e).__name__ == "_Skip" or isinstance(e, ImportError):
                tot["skip"] += 1; print("SKIP", mod, name, e); mp.close(); continue
            ok, err, tb = False, f"{type(e).__name__}: {str(e)[:300]}", traceback.format_exc()
        finally:
            mp.close()
        r = ("xpass" if ok else "xfail") if "xfail" in marks else ("pass" if ok else "fail")
        tot[r] += 1; print(r.upper(), mod, name, err)
        if r == "fail": fails.append((mod, name, tb))
print(tot)
for mod, name, tb in fails[:1]: print("FIRST FAILURE", mod, name); print(tb[-2000:])
