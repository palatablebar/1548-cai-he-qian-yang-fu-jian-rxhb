"""零依赖 pytest 兼容运行器（仅覆盖本仓库用到的子集）。

支持：模块级 test_* 函数、fixture（函数级，名称注入）、pytest.raises(match)、
pytest.mark.parametrize、tmp_path 不需要。正式 CI 仍用 pytest。
"""
import importlib
import inspect
import re
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'tests'))


class Raises:
    def __init__(self, expected, match=None):
        self.expected = expected
        self.match = match

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is None:
            raise AssertionError(f'期望抛出 {self.expected.__name__}，但未抛出')
        if not issubclass(exc_type, self.expected):
            return False
        if self.match and not re.search(self.match, str(exc)):
            raise AssertionError(f'异常信息 {str(exc)!r} 不匹配 {self.match!r}')
        return True


class _Fixture:
    def __init__(self, func, scope='function'):
        self.func = func
        self.scope = scope
        self._cached = None

    def __call__(self):
        if self.scope == 'session':
            if self._cached is None:
                self._cached = self.func()
            return self._cached
        return self.func()


class Mark:
    @staticmethod
    def parametrize(argnames, argvalues):
        names = [n.strip() for n in argnames.split(',')]

        def decorator(func):
            func._parametrize = (names, argvalues)
            return func
        return decorator

    @staticmethod
    def fixture(func=None, *args, scope='function', **kwargs):
        if func is None:
            return lambda f: _Fixture(f, scope)
        return _Fixture(func, scope)


class _Approx:
    def __init__(self, expected, rel=1e-6, abs_tol=1e-12):
        self.expected = expected
        self.tol = max(abs_tol, rel * abs(expected))

    def __eq__(self, other):
        return abs(other - self.expected) <= self.tol

    def __repr__(self):
        return f'approx({self.expected})'


class _Pytest:
    raises = staticmethod(Raises)
    mark = Mark()
    fixture = staticmethod(Mark.fixture)
    approx = staticmethod(lambda expected, rel=1e-6, abs=1e-12: _Approx(expected, rel, abs))


sys.modules.setdefault('pytest', _Pytest())


def resolve_fixtures(func, fixtures):
    sig = inspect.signature(func)
    return {name: call_fixture(fixtures[name], fixtures) for name in sig.parameters if name in fixtures}


def call_fixture(holder, fixtures):
    if not isinstance(holder, _Fixture):
        return holder
    if holder.scope == 'session' and holder._cached is not None:
        return holder._cached
    deps = resolve_fixtures(holder.func, fixtures)
    value = holder.func(**deps)
    if holder.scope == 'session':
        holder._cached = value
    return value


def main(paths):
    total = failed = 0
    for path in paths:
        module = importlib.import_module(path.stem)
        fixtures = {name: obj for name, obj in vars(module).items()
                    if isinstance(obj, _Fixture)}
        # conftest 风格 fixture：显式导入 tests/conftest.py
        conftest = importlib.import_module('conftest')
        fixtures.update({name: obj for name, obj in vars(conftest).items()
                         if isinstance(obj, _Fixture)})
        for name, obj in sorted(vars(module).items()):
            if not name.startswith('test_') or not callable(obj):
                continue
            cases = getattr(obj, '_parametrize', None)
            if cases:
                names, values = cases
                iterations = [dict(zip(names, val if isinstance(val, tuple) else (val,))) for val in values]
            else:
                iterations = [{}]
            for override in iterations:
                total += 1
                try:
                    kwargs = {param: call_fixture(fixtures[param], fixtures)
                              for param in inspect.signature(obj).parameters
                              if param not in override}
                    kwargs.update(override)
                    obj(**kwargs)
                except Exception:
                    failed += 1
                    print(f'FAIL {path.stem}::{name} {override if override else ""}')
                    traceback.print_exc()
                else:
                    print(f'ok   {path.stem}::{name}')
    print(f'\n{total - failed}/{total} passed')
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main([Path(p) for p in sys.argv[1:]]))
