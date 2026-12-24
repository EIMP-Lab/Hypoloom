"""Opt-in real CUDA probe, independent native review, formal iteration and cleanup."""
from dataclasses import replace
import copy
import json
import os

from hypoloom.agent_aci import with_output_digest
from hypoloom.domain import AgentCommand
from hypoloom.fake_agent import FakeAgent
from test_native_gpu_g4 import _NATIVE_GPU, _run_native_gpu


def test_pool_dispatch_audit_rejects_wrong_device_missing_sample_or_early_formal_process():
    from types import SimpleNamespace
    import pytest
    from test_native_gpu_g4 import _check_pool_dispatches

    uuids = ["GPU-a", "GPU-b"]
    dispatches = []
    host = SimpleNamespace(store=SimpleNamespace(inspect=lambda *a: [
        {"payload_json": json.dumps(d)} for d in dispatches]))
    def attempt(identity, experiment, start):
        dispatches.append({"attempt_id": identity, "resource_grant": {"kind": "GPU", "gpu_uuids": uuids}})
        devices = [{"gpu_uuid": u, "owned_memory": {"sample_count": 2, "unknown_sample_count": 0,
                    "peak": {"resident_bytes": 1024}}} for u in uuids]
        return {"attempt_id": identity, "experiment_id": experiment, "started_at": start, "ended_at": start + 1,
                "observation_json": json.dumps({"resource_usage": devices})}
    probes = [attempt("probe-1", "one", 1), attempt("probe-2", "two", 3)]
    formal = [attempt("run-1", "one", 2), attempt("run-2", "two", 4)]
    assert len(_check_pool_dispatches(host, "run", uuids, probes, formal)) == 4
    with pytest.raises(AssertionError):
        _check_pool_dispatches(host, "run", uuids, probes, [dict(formal[0], started_at=1), formal[1]])
    observed = json.loads(probes[0]["observation_json"])
    observed["resource_usage"][1]["owned_memory"]["unknown_sample_count"] = 1
    with pytest.raises(AssertionError):
        _check_pool_dispatches(host, "run", uuids, [dict(probes[0], observation_json=json.dumps(observed)), probes[1]], formal)
    dispatches[1]["resource_grant"]["gpu_uuids"] = ["GPU-a", "GPU-c"]
    with pytest.raises(AssertionError):
        _check_pool_dispatches(host, "run", uuids, probes, formal)


@_NATIVE_GPU
def test_native_verifier_probes_real_cuda_before_formal_iteration(tmp_path, monkeypatch):
    invoke = FakeAgent.invoke
    def reviewed(self, request):
        response = invoke(self, request)
        if request.command is AgentCommand.VERIFY_IMPLEMENTATION and response.typed_candidate["probe"]:
            candidate = copy.deepcopy(response.typed_candidate)
            candidate["probe"]["timeout_seconds"] = 30
            candidate["probe"]["files"]["verification/probe.py"] = (
                "import torch,json\nfrom hypoloom_probe import check\nwith check('fixture') as c:\n"
                " c.true(torch.cuda.is_available(),'CUDA available')\n"
                " for i in range(torch.cuda.device_count()):\n"
                "  x=torch.randn(3,4,device=f'cuda:{i}',dtype=torch.float64,requires_grad=True)\n"
                "  f=lambda a: (a.square().sum(dim=1)+1).sqrt().mean()\n"
                "  c.true(torch.autograd.gradcheck(f,(x,)),'actual CUDA gradients')\n"
                "  torch.cuda.synchronize(i)\n"
                "print(json.dumps({'independent_cuda_probe':True,'devices':torch.cuda.device_count()}))\n")
            response = with_output_digest(replace(response, typed_candidate=candidate))
        return response
    monkeypatch.setattr(FakeAgent, "invoke", reviewed)
    if os.environ.get("HYPOLOOM_REAL_SHARED_GPU") != "1":
        _run_native_gpu(tmp_path, plural=True, implementation_probes=2)
        return
    from hypoloom.oracle import audit_gpu_pool
    from test_full_cc_host_g3 import _rows
    from test_shared_gpu_native_g4 import _private_cuda_pool
    authorized = (os.environ["HYPOLOOM_REAL_GPU_UUID"], os.environ["HYPOLOOM_REAL_GPU_SECOND_UUID"])
    with _private_cuda_pool(tmp_path, authorized) as (pool, socket, client):
        _run_native_gpu(tmp_path, plural=True, implementation_probes=2, pool_socket=socket)
        leases = _rows(pool.database_path, "SELECT * FROM requests ORDER BY request_seq")
        assert len(leases) == 4 and {r["namespace"] for r in leases} == {"verifier"}
        assert {r["state"] for r in leases} == {"RELEASED"}
        attempts = _rows(tmp_path / "state/state.sqlite",
                         "SELECT attempt_id FROM execution_attempts WHERE kind='PROCESS'")
        assert {r["attempt_id"] for r in leases} == {r["attempt_id"] for r in attempts}
        assert all(d["active_commitments"] == 0 for d in client.request("snapshot", {})["devices"])
        report = audit_gpu_pool(pool.root)
        (tmp_path / "pool-oracle.json").write_text(json.dumps(report, indent=2))
        assert report["ok"], report
