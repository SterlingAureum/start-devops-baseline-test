"""Sandbox policy. Execute only the version from protected main."""
from pathlib import Path
import subprocess
import tempfile

import yaml

import template_integrity as integrity
from template_release import check_release, require

PUBLISHER = "589906040094d3a9793e7d431c78cf1ed236b56b"
SAMPLE = "delivery/examples/template-integrity/sample"
LOCAL = "templates/kustomize/sandbox/1.0.0"
HELM = "templates/helm/http-service/1.0.0"
BASE = "templates/kustomize/http-service/1.0.0"
COMPONENT = "components/kustomize/echo-format/1.0.0"


def oid(repo, rev):
    return integrity.git(repo, "rev-parse", "--verify", rev).decode().strip()


def project(repo, tree):
    return integrity.git(repo, "-c", "user.name=Fixture", "-c", "user.email=test@example.invalid",
                         "commit-tree", tree, "-m", "Disposable approved snapshot").decode().strip()


def render(repo, source, batch):
    # Materialize verified blobs only. Never render a candidate working directory.
    files, _ = integrity.read_files(repo, source)
    require(files.keys() == batch, "unexpected_source_scope")
    with tempfile.TemporaryDirectory() as folder:
        for asset, contents in files.items():
            for relative, (_, blob) in contents.items():
                path = Path(folder, asset, relative)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(blob)

        def documents(*command):
            output = subprocess.check_output(command, cwd=folder, timeout=40)
            return [d for d in yaml.safe_load_all(output) if d]

        if LOCAL in batch:
            docs = documents("kubectl", "kustomize", LOCAL)
            require(len(docs) == 1 and docs[0]["kind"] == "ConfigMap"
                    and docs[0]["data"] == {"message": "baseline"}, "local_render_failed")
        else:
            chart = documents("helm", "template", "example", HELM, "--set", "appName=echo-api",
                              "--set", "image.repository=registry.example.invalid/example/echo-api",
                              "--set-string", "image.digest=sha256:" + "a" * 64)
            manifests = documents("kubectl", "kustomize", BASE)
            for items in (chart, manifests):
                require(sorted(d["kind"] for d in items) == ["Deployment", "Service"], "unexpected_kinds")
            deployment = next(d for d in manifests if d["kind"] == "Deployment")
            env = deployment["spec"]["template"]["spec"]["containers"][0]["env"]
            require({"name": "ECHO_FORMAT", "value": "plain"} in env, "missing_component")
    return True


def verify(repo, base, head, topic, publisher):
    require(oid(publisher, "HEAD") == PUBLISHER, "wrong_publisher_revision")
    staging = oid(repo, base + ":fixtures/reference")
    cached = oid(repo, base + ":fixtures/catalog")
    require(staging == "85c543c501a0a81f37f97f76e77784a84d0eeb90", "unexpected_staging")
    require(cached == "b591f540e5d7dcccbffcf0a94f1593f12acf6923", "unexpected_catalog")
    for root in ("templates", "components", "delivery"):
        require(oid(repo, cached + ":" + root) == oid(publisher, PUBLISHER + ":" + SAMPLE + "/" + root),
                "pinned_source_changed")
    print("Approved sources", PUBLISHER, cached, staging, flush=True)
    policy = {
        frozenset([LOCAL]): ("publish", project(repo, staging)),
        frozenset([BASE, COMPONENT, HELM]): ("import", project(repo, cached)),
    }

    def test(role, source, batch):
        result = render(repo, source, batch)
        print("Tested approved", role, "batch", sorted(batch), flush=True)
        return result

    return check_release(repo, base=base, head=head, topic=topic, policy=policy, test=test)
