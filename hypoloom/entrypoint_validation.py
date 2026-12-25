"""Reject obvious non-runnable Python entrypoints without importing submitted code."""
from __future__ import annotations

import ast
import keyword
from pathlib import PurePosixPath


def probe_rule_issue(rule, requirements):
    """Validate the Profile's explicit public call and optional independence boundary."""
    def public(path):
        return (isinstance(path, str) and 3 <= len(path) <= 256 and "." in path and path.isascii()
                and all(p.isidentifier() and not keyword.iskeyword(p) for p in path.split("."))
                and not path.rsplit(".", 1)[1].startswith("_"))

    if (set(rule) - {"probe_example", "exclude_probe_symbols"} != {"description", "public_call"}
            or not public(rule.get("public_call"))):
        return "a structured check needs description and public_call (a public module.function path)"
    if "exclude_probe_symbols" in rule:
        paths = rule["exclude_probe_symbols"]
        required = [v.get("public_call") for v in requirements.values() if isinstance(v, dict)]
        if (not isinstance(paths, list) or not 1 <= len(paths) <= 4 or not all(map(public, paths))
                or len(set(paths)) != len(paths) or any(p in required for p in paths)):
            return "exclude_probe_symbols needs 1..4 distinct public module.function paths outside all required public calls"


def check_probe_symbols(tree, rules, reject):
    """Catch direct references in the verifier's Python files. The candidate may use its own helpers."""
    excluded = {symbol: key for key, rule in (rules or {}).items() if isinstance(rule, dict)
                for symbol in rule.get("exclude_probe_symbols", ())}
    if not excluded:
        return

    def check(node, path):
        if path in excluded:
            reject(node, f"{excluded[path]}: omit {path} from the probe. Derive an independent reference "
                         "from inputs and the declared rule, then compare it to the observed model output.")

    leaves = {path.rsplit(".", 1)[1] for path in excluded}
    modules = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for item in node.names:
                check(item, item.name)
                root = item.name.split(".", 1)[0]
                modules[item.asname or root] = item.name if item.asname else root
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for item in node.names:
                if item.name == "*":
                    for path in excluded:
                        if path.rsplit(".", 1)[0] == node.module:
                            check(item, path)
                else:
                    path = node.module + "." + item.name
                    check(item, path)
                    modules[item.asname or item.name] = path

    def qualified(node):
        parts = []
        while isinstance(node, ast.Attribute):
            parts.append(node.attr)
            node = node.value
        if isinstance(node, ast.Name) and node.id in modules:
            return ".".join([modules[node.id], *reversed(parts)])

    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in leaves:
            check(node, qualified(node))
        elif isinstance(node, ast.Call) and len(node.args) >= 2:
            target, name = node.args[:2]
            if not isinstance(name, ast.Constant) or name.value not in leaves:
                continue
            fn = node.func
            if ((isinstance(fn, ast.Name) and fn.id == "getattr")
                    or (isinstance(fn, ast.Attribute) and fn.attr == "call_public")
                    or qualified(fn) == "hypoloom_probe.call_public"):
                if module := qualified(target):
                    check(node, module + "." + name.value)


def constant_probe_assertion(alias, body):
    match body:
        case [ast.Expr(value=ast.Call(func=ast.Attribute(value=ast.Name(id=name), attr="true"),
                                     args=[ast.Constant(value=value), *_]))]:
            return isinstance(alias, ast.Name) and name == alias.id and type(value) is bool
    return False


def probe_assertions_only(alias, body):
    # Passing the check object to a helper may perform the call there.
    if not isinstance(alias, ast.Name):
        return False
    nodes = [node for stmt in body for node in ast.walk(stmt)]
    uses = {n for n in nodes if isinstance(n, ast.Name) and n.id == alias.id}
    return bool(uses) and uses <= {n.value for n in nodes if isinstance(n, ast.Attribute)
                                   and n.attr in {"true", "equal", "close", "finite_losses", "same_config"}}


def _identity_tautology(expr):
    """Only recognize complementary identity tests on the same pair of local names."""
    if not (isinstance(expr, ast.BoolOp) and isinstance(expr.op, ast.Or) and len(expr.values) == 2):
        return False
    a, b = expr.values
    return (all(isinstance(test, ast.Compare) and len(test.ops) == 1
                and isinstance(test.left, ast.Name) and isinstance(test.comparators[0], ast.Name) for test in (a, b))
            and {type(a.ops[0]), type(b.ops[0])} == {ast.Is, ast.IsNot}
            and a.left.id == b.left.id and a.comparators[0].id == b.comparators[0].id)


def _indexed_value(expr):
    """Recognize direct indexing and boolean tensor masks, excluding computed calls."""
    if not isinstance(expr, ast.Subscript):
        return False
    for part in ast.walk(expr):
        if isinstance(part, (ast.Name, ast.Load, ast.Constant, ast.Subscript, ast.Slice, ast.Tuple,
                             ast.UnaryOp, ast.USub, ast.UAdd)):
            continue
        if isinstance(part, ast.Call) and not (part.args or part.keywords) and isinstance(part.func, ast.Attribute):
            if part.func.attr == "bool":
                continue
        if isinstance(part, ast.Attribute) and part.attr == "bool":
            continue
        return False
    return True


def public_input_issue(key, rule, alias, body):
    """Flag vacuous assertions and direct calls with no independent input in a draft."""
    if not isinstance(alias, ast.Name) or not isinstance(rule, dict):
        return None
    method = rule.get("public_call", "").rsplit(".", 1)[-1]

    def literal(expr):
        if (isinstance(expr, ast.Call) and isinstance(expr.func, ast.Attribute) and expr.func.attr == "tensor"
                and isinstance(expr.func.value, ast.Name) and expr.func.value.id == "torch"
                and len(expr.args) == 1 and not expr.keywords):
            expr = expr.args[0]
        return all(isinstance(part, (ast.Constant, ast.Tuple, ast.List, ast.Load, ast.UnaryOp, ast.UAdd, ast.USub))
                   for part in ast.walk(expr))

    def operand(expr):
        if (isinstance(expr, ast.Call) and isinstance(expr.func, ast.Attribute)
                and expr.func.attr == "clone" and not expr.args and not expr.keywords):
            return expr.func.value
        return expr

    calls, constants = [], {}
    empty_unpacks = 0
    uses, receivers, public_refs = set(), set(), set()
    for statement in body:
        for call in ast.walk(statement):
            if isinstance(call, ast.Name) and call.id == alias.id:
                uses.add(call)
            if isinstance(call, ast.Attribute) and isinstance(call.value, ast.Name):
                receivers.add(call.value)
                if call.value.id == alias.id and call.attr == "call_public":
                    public_refs.add(call)
            if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                    and isinstance(call.func.value, ast.Name) and call.func.value.id == alias.id):
                continue
            if call.func.attr == "true" and call.args and _identity_tautology(call.args[0]):
                return "identity comparison is always true. Check the required relationship and compare observed outputs"
            if not (call.func.attr == "call_public" and len(call.args) == 2
                    and isinstance(call.args[1], ast.Constant) and call.args[1].value == method):
                continue
            args = {kw.arg: kw.value for kw in call.keywords}
            if len(call.keywords) == 1 and isinstance(unpack := args.get(None), ast.Dict) and not unpack.keys:
                empty_unpacks += 1
            if method == "assert_close" and getattr(statement, "value", None) is call:
                for name in ("actual", "expected"):
                    if isinstance(ref := operand(args.get(name)), ast.Name) and ref.id in constants:
                        args[name] = constants[ref.id]
            calls.append(args)
        # Only consecutive literal assignments. Any intervening code could mutate a tensor.
        if (method == "assert_close" and isinstance(statement, ast.Assign) and len(statement.targets) == 1
                and isinstance(statement.targets[0], ast.Name) and literal(statement.value)):
            constants[statement.targets[0].id] = statement.value
        else:
            constants.clear()
    # A helper receiving the check object can supply the real comparison.
    if not calls or not uses <= receivers:
        return None
    if empty_unpacks == len(calls) == len(public_refs):
        return (f"**{{}} passes no inputs to {method}. Use the observed call.arguments at the actual lookup "
                "site and check the result. For a zero-argument API omit the empty unpacking")
    # The runner needs an assertion after the first returned public call.
    # Leave branches, aliases, multiple calls and nested assertions to the runner.
    last = body[-1]
    if (isinstance(last, ast.Expr) and isinstance(last.value, ast.Call)
            and public_refs == {last.value.func}):
        return "add an independent assertion in this check after c.call_public returns, even for assert_close"
    if (key, method) == ("finite_losses", "evaluate_batches"):
        batches = [args.get("batches") for args in calls]
        if all(isinstance(b, (ast.List, ast.Tuple)) and not b.elts for b in batches):
            return "evaluate a nonempty labeled batch with the reloaded model and check the actual loss"
        return None

    if method != "assert_close":
        return None
    for args in calls:
        actual, expected = operand(args.get("actual")), operand(args.get("expected"))
        if not all(expr and (isinstance(expr, ast.Name) or literal(expr) or _indexed_value(expr))
                   for expr in (actual, expected)):
            return None
        if ast.dump(actual) != ast.dump(expected):
            return None
    return ("self-comparison. Reconstruct an independent reference for this same path. "
            "Keep intentionally different arms separate when checking equality")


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


def check_probe_bindings(tree, check_calls, reject):
    """Catch eager reads of names first bound in a later assertion block."""
    import builtins
    if any(isinstance(n, ast.ImportFrom) and any(a.name == "*" for a in n.names)
           or isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in {"exec", "globals"}
           for n in ast.walk(tree)):
        return
    bound = set(dir(builtins))
    reads = {}
    for statement in tree.body:
        check = isinstance(statement, ast.With) and any(
            isinstance(item.context_expr, ast.Call) and check_calls(item.context_expr.func) == "check"
            for item in statement.items)
        # Only diagnose direct blocks. Helpers have separate locals and may run later.
        if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bound.add(statement.name)
            continue
        names = [n for n in ast.walk(statement) if isinstance(n, ast.Name)]
        assigned = {n.id for n in names if isinstance(n.ctx, ast.Store)}
        for n in ast.walk(statement):
            if isinstance(n, ast.alias):
                assigned.add(n.asname or n.name.split(".")[0])
            if isinstance(n, ast.ExceptHandler) and n.name:
                assigned.add(n.name)
        if check:
            for name in sorted(assigned & reads.keys()):
                if name not in bound:
                    reject(reads[name], f"{name!r} is read before its binding in the later check at line "
                           f"{statement.lineno}. Bind it from the actual fixture before using it.")
            deferred = (ast.Lambda, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Try,
                        ast.GeneratorExp, ast.ListComp, ast.DictComp, ast.SetComp)
            skip = {id(x) for n in ast.walk(statement) if isinstance(n, deferred) for x in ast.walk(n)}
            # The iterable of the first generator is evaluated immediately.
            eager = {id(x) for n in ast.walk(statement) if isinstance(n, ast.GeneratorExp)
                     for x in ast.walk(n.generators[0].iter)}
            for node in names:
                if (isinstance(node.ctx, ast.Load) and (id(node) not in skip or id(node) in eager)
                        and node.id not in bound and node.id not in assigned):
                    reads.setdefault(node.id, node)
        bound.update(assigned)


def direct_probe_statements(body):
    """Include an adjacent, directly invoked main in single-file draft diagnostics."""
    pending = list(body)
    if len(body) < 2:
        return pending
    main, last = body[-2:]
    if isinstance(last, ast.If) and _script_guard(last.test) and not last.orelse and len(last.body) == 1:
        last = last.body[0]
    if (isinstance(main, ast.FunctionDef) and main.name == "main" and not main.decorator_list
            and not (main.args.args or main.args.posonlyargs or main.args.kwonlyargs or main.args.vararg or main.args.kwarg)
            and isinstance(last, ast.Expr) and isinstance(call := last.value, ast.Call)
            and isinstance(call.func, ast.Name) and call.func.id == main.name and not call.args and not call.keywords
            and not any(_may_exit(stmt) for stmt in main.body)):
        pending.extend(main.body)
    return pending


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


def check_design_imports(request, candidate, files, worktree):
    """Check direct imports in editable Python drafts without loading third-party code."""
    import sys
    from pathlib import Path
    from .stage_progress import _expert_config
    argv = candidate.get("execution_argv") or ()
    if len(argv) < 2 or argv[0] not in ("python", "python3") or not argv[1].endswith(".py"):
        return
    path = argv[1].removeprefix("/input/")
    if path not in files:
        return
    config = _expert_config(request)
    prefix = config.get("execution", {}).get("runtime_prefix")
    if not config.get("dynamic_workflow") or not prefix:
        return
    from .submission_preflight import check_sources
    check_sources(request, candidate, files)
    prefixes = [Path(prefix)]
    if candidate.get("evaluation_scope") == "GOAL" and (exe := config.get("goal_preflight", {}).get("python")):
        prefixes.insert(0, Path(exe).parents[1])
    sites = [p for root in prefixes for p in (root / "lib").glob("python*/site-packages") if p.is_dir()]
    if not sites:
        return
    roots = [worktree, worktree / "src", worktree / path.rpartition("/")[0], *sites]
    try:
        tree = ast.parse(files[path], filename=path)
    except (SyntaxError, ValueError, RecursionError) as exc:
        raise ValueError(f"Invalid Python entrypoint {path}. Check syntax and nesting.") from exc
    for statement in tree.body:
        if isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant):
            continue
        if isinstance(statement, ast.Import):
            imports = [alias.name for alias in statement.names]
        elif isinstance(statement, ast.ImportFrom):
            imports = [] if statement.level else [statement.module]
        else:
            # Path mutations, optional loaders and programmatic imports require a sample.
            break
        for name in imports:
            top = name.split(".")[0]
            if top in sys.stdlib_module_names or top in sys.builtin_module_names:
                continue
            if any((root / top).exists() or (root / (top + ".py")).is_file()
                   or any(root.glob(top + "*.so")) for root in roots):
                continue
            if any(k == top + ".py" or k.startswith(top + "/") for k in files):
                continue
            raise ValueError(f"{path}:{statement.lineno} cannot locate {top!r} in the submitted project or "
                             "the declared Python environment. Verify the import there. Use an available public "
                             "implementation or an explicit working fallback. Do not install packages.")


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
