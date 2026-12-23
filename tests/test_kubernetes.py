"""The manifests render, are valid, and agree with each other and with the code."""
import re
import shutil
import subprocess

import pytest

from shared.config import ROOT
from shared.schemas import Topic

yaml = pytest.importorskip("yaml")


@pytest.fixture(params=["base", "datadog"])
def resources(request, tmp_path):
    kustomize = shutil.which("kustomize") or pytest.skip("kustomize is not installed")
    shutil.copytree(ROOT / "k8s", tmp_path / "k8s")
    for example in (tmp_path / "k8s").rglob("*.env.example"):
        example.with_suffix("").write_text(example.read_text())
    done = subprocess.run([kustomize, "build", str(tmp_path / "k8s" / request.param)], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return list(yaml.safe_load_all(done.stdout))


def pods(resources):
    return {r["metadata"]["name"]: r["spec"]["template"] for r in resources if "template" in r.get("spec", {})}


def test_valid_for_kubernetes(resources):
    validate = pytest.importorskip("kubernetes_validate")
    for resource in resources:
        validate.validate(resource, "1.31", strict=True)


def test_every_reference_exists(resources):
    named = {(r["kind"], r["metadata"]["name"]): r for r in resources}
    services = {n for k, n in named if k == "Service"}
    for name, pod in pods(resources).items():
        spec = pod["spec"]
        for volume in spec.get("volumes", []):
            assert ("PersistentVolumeClaim", volume["persistentVolumeClaim"]["claimName"]) in named
        for container in spec["containers"]:
            for source in container.get("envFrom", []):
                assert ("ConfigMap", source["configMapRef"]["name"]) in named
            for env in container.get("env", []):
                if ref := env.get("valueFrom", {}).get("secretKeyRef"):
                    assert ref["key"] in named[("Secret", ref["name"])]["data"], (name, ref)
    assert {"kafka", "postgres", "api", "web"} <= services  # the names that the settings use
    labels = [pod["metadata"]["labels"] for pod in pods(resources).values()]
    for (kind, name), resource in named.items():
        if kind == "Service":
            assert any(resource["spec"]["selector"].items() <= found.items() for found in labels), name


def test_generated_code_runs_far_from_the_keys(resources):
    validator = pods(resources)["validator"]["spec"]["containers"][0]
    keys = {e["valueFrom"]["secretKeyRef"]["key"] for e in validator["env"] if "valueFrom" in e}
    assert keys == {"GEMINI_API_KEY", "GROQ_API_KEY"}
    policies = {r["metadata"]["name"]: r["spec"] for r in resources if r["kind"] == "NetworkPolicy"}
    assert policies["deny-incoming"]["podSelector"] == {} and policies["validator-outgoing"]["policyTypes"] == ["Egress"]


def test_agents_have_their_modules_and_topics(resources):
    for pod in pods(resources).values():
        command = pod["spec"]["containers"][0].get("command", [])
        if command[:2] == ["python", "-m"]:
            assert (ROOT / (command[2].replace(".", "/") + ".py")).exists()
    created = re.search(r"for topic in (.+); do", pods(resources)["topics"]["spec"]["containers"][0]["args"][0])[1].split()
    compose = re.search(r"for topic in (.+); do", (ROOT / "docker-compose.yml").read_text())[1].split()
    assert set(created) == set(compose) == {t.value for t in Topic}
