"""Check editable Python submissions against their frozen inputs without running them."""
from __future__ import annotations

import ast
import json


def _field(node):
    if (isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name)
            and isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str)):
        return node.value.id, node.slice.value


def _product_fields(request):
    """Find an evaluator that expands two columns of a group and checks pair membership."""
    from .agent_aci import WorkspaceArtifact
    for item in request.input_artifacts:
        if item.ref != request.run_id + "--shared-acceptance" or item.ref not in request.immutable_context_refs:
            continue
        binding = json.loads(item.content_bytes())
        for file in binding.get("files", ()):
            if not file["path"].endswith(".py") or file["path"] not in binding["acceptance"]["parser_files"]:
                continue
            try:
                tree = ast.parse(WorkspaceArtifact.from_dict(file).content_bytes())
            except (SyntaxError, ValueError, RecursionError):
                continue
            for loop in ast.walk(tree):
                if not isinstance(loop, ast.For) or not isinstance(loop.target, ast.Name):
                    continue
                a = _field(loop.iter)
                for inner in loop.body:
                    if not a or not isinstance(inner, ast.For) or not isinstance(inner.target, ast.Name):
                        continue
                    b = _field(inner.iter)
                    if not b or a[0] != b[0] or a[1] == b[1]:
                        continue
                    for guard in inner.body:
                        if not (isinstance(guard, ast.If) and len(guard.body) == 1
                                and isinstance(guard.body[0], ast.Return)
                                and isinstance(guard.body[0].value, ast.Constant)
                                and guard.body[0].value.value is False):
                            continue
                        tests = guard.test.values if isinstance(guard.test, ast.BoolOp) and isinstance(
                            guard.test.op, ast.Or) else [guard.test]
                        for test in tests:
                            match test:
                                case ast.Compare(left=ast.Tuple(elts=[ast.Name(id=x), ast.Name(id=y)]),
                                                 ops=[ast.In()]):
                                    if {x, y} == {loop.target.id, inner.target.id}:
                                        yield frozenset((a[1], b[1]))


def _check_product_writer(tree, path, pairs):
    """A shared key based only on a report loses the association between the axes."""
    for loop in ast.walk(tree):
        if not isinstance(loop, ast.For):
            continue
        keys, groups, axes = set(), {}, {}
        for stmt in loop.body:
            match stmt:
                case ast.Assign(targets=[ast.Name(id=key)], value=ast.Call(
                        func=ast.Attribute(attr="dumps"), args=[ast.Name()])):
                    keys.add(key)
                case ast.Assign(targets=[ast.Name(id=group)], value=ast.Subscript(slice=ast.Name(id=key))) if key in keys:
                    groups[group] = key
                case ast.If(test=ast.Compare(left=ast.Name(id=val), ops=[ast.NotIn()], comparators=[column]),
                            body=[ast.Expr(value=ast.Call(func=ast.Attribute(value=dest, attr="append"),
                                                         args=[ast.Name(id=added)]))]):
                    field = _field(column)
                    if field and field[0] in groups and val == added and field == _field(dest):
                        axes.setdefault(field[0], {})[field[1]] = val
        for fields in axes.values():
            for pair in pairs:
                if pair <= fields.keys() and len({fields[k] for k in pair}) == 2:
                    raise ValueError(f"{path}:{loop.lineno} independently accumulates {sorted(pair)} by report. "
                                     "The shared evaluator expands their Cartesian product. Emit one group per "
                                     "observed pair or key by one axis and the report. Check that each original "
                                     "pair occurs exactly once, including when results coincide for only some pairs.")


def _check_batches(tree, path, gpu):
    """Catch the bounded-list / formal-loader mismatch on a direct forward pass."""
    passthrough = set()
    for fn in tree.body:
        if not isinstance(fn, ast.FunctionDef) or not fn.args.args:
            continue
        match fn.body:
            case [ast.If(test=ast.UnaryOp(op=ast.Not(), operand=ast.Name(id=flag)),
                         body=[ast.Return(value=ast.Name(id=arg))], orelse=[]), ast.Return(value=ast.List())]:
                if [a.arg for a in fn.args.args] == [arg, flag]:
                    passthrough.add(fn.name)
    if not passthrough:
        return
    for block in ast.walk(tree):
        if not isinstance(block, (ast.With, ast.FunctionDef)):
            continue
        loaders, batches = set(), set()
        for stmt in block.body:
            if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
                name, value = stmt.targets[0].id, stmt.value
                loaders.discard(name)
                batches.discard(name)
                if (isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id in passthrough
                        and len(value.args) == 2 and isinstance(value.args[1], ast.Name)
                        and isinstance(value.args[0], ast.Attribute) and value.args[0].attr.endswith("_loader")):
                    loaders.add(name)
                match value:
                    case ast.IfExp(body=ast.Subscript(value=ast.Name(id=x), slice=ast.Constant(value=0)),
                                   orelse=ast.Call(func=ast.Name(id="next"), args=[
                                       ast.Call(func=ast.Name(id="iter"), args=[ast.Name(id=y)])])):
                        if gpu and x == y and x in loaders:
                            batches.add(name)
            if not loaders or not isinstance(stmt, ast.With) or not isinstance(stmt.body[0], ast.Assign):
                continue
            call = stmt.body[0].value
            if not (isinstance(call, ast.Call) and len(call.args) == 1 and isinstance(call.func, ast.Call)
                    and isinstance(call.func.func, ast.Attribute) and call.func.func.attr == "eval"):
                continue
            arg = call.args[0]
            if (isinstance(arg, ast.Subscript) and isinstance(arg.value, ast.Name)
                    and arg.value.id in loaders and isinstance(arg.slice, ast.Constant) and arg.slice.value == 0):
                raise ValueError(f"{path}:{call.lineno} indexes {arg.value.id}[0]. Only the bounded branch "
                                 "returns a list. Use next(iter(loader)) on the formal DataLoader.")
            if isinstance(arg, ast.Name) and arg.id in batches:
                raise ValueError(f"{path}:{call.lineno} passes the raw loader batch {arg.id} directly to "
                                 "a GPU model. Explicitly place its tensor fields on the model device before "
                                 "comparing live and reloaded outputs. Preserve non-tensor metadata.")


def check_sources(request, candidate, files):
    """Only inspect captured entrypoints and their explicitly named Python adapters."""
    argv = candidate.get("execution_argv") or ()
    if len(argv) < 2 or argv[0] not in ("python", "python3") or not argv[1].endswith(".py"):
        return
    goal = candidate.get("evaluation_scope") == "GOAL"
    pairs = set(_product_fields(request)) if goal else set()
    if goal and not pairs:
        return
    for word in dict.fromkeys(argv[1:] if goal else argv[1:2]):
        path = word.removeprefix("/input/")
        if not path.endswith(".py") or path not in files:
            continue
        try:
            tree = ast.parse(files[path], filename=path)
        except (SyntaxError, ValueError, RecursionError):
            continue  # The regular entrypoint validator owns syntax errors.
        if goal:
            _check_product_writer(tree, path, pairs)
        else:
            _check_batches(tree, path, candidate.get("resource_preference") == "GPU_REQUIRED")
