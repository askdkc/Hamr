"""Compatibility for callers using the original public keyword names."""

from collections.abc import Callable
from functools import wraps
from typing import ParamSpec, TypeVar

_P = ParamSpec("_P")
_R = TypeVar("_R")


def keyword_alias(old: str, new: str) -> Callable[[Callable[_P, _R]], Callable[_P, _R]]:
    def decorate(func: Callable[_P, _R]) -> Callable[_P, _R]:
        @wraps(func)
        def wrapped(*args: _P.args, **kwargs: _P.kwargs) -> _R:
            if old in kwargs:
                if new in kwargs:
                    raise TypeError(f"{func.__name__}() received both {old!r} and {new!r}")
                kwargs[new] = kwargs.pop(old)
            return func(*args, **kwargs)

        return wrapped

    return decorate
