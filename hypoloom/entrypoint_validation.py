"""Reject obvious non-runnable Python entrypoints without importing submitted code."""
from __future__ import annotations

import ast
from pathlib import PurePosixPath


def _script_guard(test):
    return (isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.Eq)
            and isinstance(test.left, ast.Name) and test.left.id == "__name__"
            and isinstance(test.comparators[0], ast.Constant) and test.comparators[0].value == "__main__")


def _inactive_branches(body, args, default_argv):
    """Recognize only simple opt-in argparse flags absent from the actual command."""
    flags = {}
    namespaces = {}
    inactive = set()
    for stmt in body:
        for node in ast.walk(stmt):
            if isinstance(node, ast.Name) and node.id == "argv" and isinstance(node.ctx, ast.Store):
                default_argv = False
            if isinstance(node, ast.Attribute) and node.attr == "argv":
                return set()  # The script may supply its own arguments.
            if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store) and isinstance(node.value, ast.Name):
                namespaces.pop(node.value.id, None)
                flags.pop(node.value.id, None)
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
            call = stmt.value
            if not isinstance(call.func, ast.Attribute) or not isinstance(call.func.value, ast.Name):
                continue
            parser = call.func.value.id
            if call.func.attr != "add_argument":
                flags.pop(parser, None)
            if (parser in flags and len(call.args) == 1
                    and isinstance(call.args[0], ast.Constant) and isinstance(call.args[0].value, str)
                    and call.args[0].value.startswith("--")
                    and all(k.arg in {"action", "help"} for k in call.keywords)
                    and any(k.arg == "action" and isinstance(k.value, ast.Constant)
                            and k.value.value == "store_true" for k in call.keywords)):
                flag = call.args[0].value
                if not any(arg.startswith("--") and flag.startswith(arg.split("=", 1)[0]) for arg in args):
                    flags[parser].add(flag[2:].replace("-", "_"))
        if isinstance(stmt, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
            targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
            for target in targets:
                if isinstance(target, ast.Name):
                    namespaces.pop(target.id, None)
                    flags.pop(target.id, None)
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
            call = stmt.value
            if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                    and isinstance(call.func.value, ast.Name)):
                continue
            source, target = call.func.value.id, stmt.targets[0].id
            if (source == "argparse" and call.func.attr == "ArgumentParser" and not call.args
                    and all(k.arg in {"prog", "description", "epilog", "allow_abbrev"} for k in call.keywords)):
                flags[target] = set()
            elif (call.func.attr == "parse_args" and source in flags and not call.keywords
                    and (not call.args or (default_argv and len(call.args) == 1
                         and isinstance(call.args[0], ast.Name) and call.args[0].id == "argv"))):
                namespaces[target] = flags[source].copy()
        if isinstance(stmt, ast.If) and isinstance(stmt.test, ast.Attribute):
            test = stmt.test
            if (isinstance(test.value, ast.Name) and test.attr in namespaces.get(test.value.id, ())
                    and not stmt.orelse):
                inactive.add(stmt)
    return inactive


def _may_exit(stmt):
    if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return False
    for node in ast.walk(stmt):
        if isinstance(node, (ast.Return, ast.Yield, ast.YieldFrom)):
            return True
        if isinstance(node, ast.Name) and node.id in {"exit", "quit", "SystemExit"}:
            return True
        if isinstance(node, ast.Attribute) and node.attr in {"exit", "_exit", "execv", "execve"}:
            return True
    return False


def _terminal_error(body, args, *, default_argv=False):
    if not body or not isinstance(body[-1], ast.Raise):
        return None
    error = body[-1].exc
    if isinstance(error, ast.Call):
        error = error.func
    if not isinstance(error, ast.Name) or error.id not in {
        "RuntimeError", "NotImplementedError", "ValueError", "FileNotFoundError", "AssertionError"
    }:
        return None
    inactive = _inactive_branches(body, args, default_argv)
    if any(_may_exit(stmt) for stmt in body[:-1] if stmt not in inactive):
        return None
    return body[-1].lineno


def _check_json_print(tree, path):
    """Catch the misplaced print keyword only for an unshadowed json import."""
    if not any(isinstance(stmt, ast.Import) and any(a.name == "json" and a.asname is None
               for a in stmt.names) for stmt in tree.body):
        return
    for node in ast.walk(tree):
        if (isinstance(node, ast.Name) and node.id == "json" and isinstance(node.ctx, ast.Store)
                or isinstance(node, ast.arg) and node.arg == "json"
                or isinstance(node, ast.alias) and (node.asname == "json" or node.name == "json" and node.asname)
                or isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "json"
                or isinstance(node, ast.ImportFrom) and any(a.name in {"json", "*"} for a in node.names)):
            return
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "print"):
            continue
        for arg in node.args:
            if not (isinstance(arg, ast.Call) and isinstance(arg.func, ast.Attribute)
                    and arg.func.attr == "dumps" and isinstance(arg.func.value, ast.Name) and arg.func.value.id == "json"):
                continue
            keywords = {kw.arg for kw in arg.keywords}
            if "flush" in keywords and not keywords.intersection({"cls", None}):
                raise ValueError(f"{path}:{arg.lineno} passes flush to json.dumps. "
                                 "Use print(json.dumps(value), flush=True).")


def validate_entrypoint(argv, files, *, check_json_print=False):
    if len(argv) < 2 or PurePosixPath(argv[0]).name not in {"python", "python3"}:
        return
    path = str(PurePosixPath(argv[1].removeprefix("/input/")))
    if not path.endswith(".py") or path not in files:
        return
    try:
        tree = ast.parse(files[path], filename=path)
        body = tree.body
    except (SyntaxError, ValueError, RecursionError) as exc:
        raise ValueError(f"Invalid Python entrypoint {path}. Check syntax and nesting.") from exc
    if check_json_print and not any(PurePosixPath(k).name == "json.py" or k.endswith("json/__init__.py") for k in files):
        _check_json_print(tree, path)
    main = [s for s in body if isinstance(s, ast.FunctionDef) and s.name == "main"]
    guarded = body and isinstance(body[-1], ast.If) and _script_guard(body[-1].test)
    entry = body[-1].body if guarded else body
    # A preceding successful exit or a rebound main makes the command ambiguous.
    if guarded and any(map(_may_exit, body[:-1])):
        return
    line = _terminal_error(entry, argv[2:])
    if not line and entry and len(main) == 1 and not main[0].decorator_list:
        if any(map(_may_exit, entry[:-1])) or any(
                isinstance(node, ast.Name) and node.id == "main" and isinstance(node.ctx, ast.Store)
                for stmt in body for node in ast.walk(stmt)):
            return
        end = entry[-1]
        call = end.value if isinstance(end, ast.Expr) else end.exc if isinstance(end, ast.Raise) else None
        if isinstance(call, ast.Call) and len(call.args) == 1 and (
                isinstance(call.func, ast.Name) and call.func.id == "SystemExit"
                or isinstance(call.func, ast.Attribute) and call.func.attr == "exit"):
            call = call.args[0]
        if (isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
                and call.func.id == "main" and not call.args and not call.keywords):
            params = main[0].args
            default_argv = (len(params.args) == 1 and params.args[0].arg == "argv"
                            and len(params.defaults) == 1 and isinstance(params.defaults[0], ast.Constant)
                            and params.defaults[0].value is None)
            line = _terminal_error(main[0].body, argv[2:], default_argv=default_argv)
    if line:
        raise ValueError(f"{path} line {line} ends the submitted execution path with an exception. "
                         "Implement the full command and its declared outputs before resubmitting. "
                         "A separate smoke path cannot replace formal execution.")
