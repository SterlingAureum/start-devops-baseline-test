"""Synthetic D1C test. Only executes against a disposable, newly created kind."""
import json
import os
from pathlib import Path
import re
import subprocess
import time

CP, ROOTS = "argocd", "argocd-root-apps"
P, W, OBS, APPS = "argocd-platform-apps", "argocd-workload-apps", "observability", "startup-apps"
ARGO, APP = "argoproj.io/v1alpha1", "applications.argoproj.io"
SERVER = "https://kubernetes.default.svc"
REPO = "https://github.com/SterlingAureum/start-devops-baseline-test.git"
SHA = os.environ.get("GITHUB_SHA", "")
PR, WR = (ROOTS, "platform-root"), (ROOTS, "workloads-root")
PL, API, ECHO = (P, "d1-platform"), (W, "d1-api"), (W, "d1-echo")
ALL = (PR, WR, PL, API, ECHO)


def check(ok, detail):
    if not ok:
        raise RuntimeError(str(detail))


def k(*args, data=None):
    return subprocess.run(["kubectl", *args], text=True, input=data, check=True,
                          stdout=subprocess.PIPE, timeout=195).stdout.strip()


def apply(doc):
    k("apply", "-f", "-", data=json.dumps(doc))


def patch(name, fields):
    k("-n", CP, "patch", "cm", name, "--type=merge", "-p", json.dumps({"data": fields}))


def record(test, **evidence):
    print("D1C " + json.dumps(dict(test=test, **evidence), sort_keys=True), flush=True)


def obj(version, kind, ns, name, **fields):
    meta = {"name": name}
    if ns:
        meta["namespace"] = ns
    return dict(apiVersion=version, kind=kind, metadata=meta, **fields)


def get(ns, name, kind=APP):
    return json.loads(k("-n", ns, "get", kind, name, "-o", "json", "--ignore-not-found") or "{}")


def wait(label, examine, limit=145):
    until = time.monotonic() + limit
    while True:
        result, info = examine()
        if result:
            return info
        if time.monotonic() >= until:
            raise RuntimeError(f"{label} timeout: {str(info)[:1200]}")
        time.sleep(3)


def summary(key):
    app = get(*key)
    status = app.get("status", {})
    op = status.get("operationState", {})
    return dict(app=key[1], exists=bool(app), sync=status.get("sync", {}).get("status"),
                health=status.get("health", {}).get("status"), phase=op.get("phase"),
                message=op.get("message", "")[:450],
                reasons=[[c["type"], c["message"][:400]] for c in status.get("conditions", [])])


def bootstrap_gate():
    start = time.monotonic()
    last = None
    refreshed = set()
    restarted = False
    while True:
        elapsed = time.monotonic() - start
        rows = [summary(PR), summary(PL)]
        if rows != last:
            record("bootstrap-state", apps=rows)
            last = rows
        if rows[0]["sync"] == "Synced" and gate():
            return
        check(elapsed < 195, rows)
        # Test-only bounded recovery. Never proceed through the gate on a timer.
        if elapsed > 35 and not restarted and not rows[0]["sync"] and not rows[0]["reasons"]:
            restarted = True
            record("retry-controller", reason="no initial root reconciliation")
            k("-n", CP, "rollout", "restart", "statefulset/argocd-application-controller")
            k("-n", CP, "rollout", "status", "statefulset/argocd-application-controller", "--timeout=120s")
        for key, row in zip((PR, PL), rows):
            if row["exists"] and row["sync"] != "Synced" and row["phase"] != "Running":
                for seconds in (25, 85):
                    if elapsed > seconds and (key, seconds) not in refreshed:
                        refreshed.add((key, seconds))
                        k("-n", key[0], "annotate", APP, key[1], "argocd.argoproj.io/refresh=hard", "--overwrite")
                        record("retry-refresh", app=key[1], threshold=seconds)
        time.sleep(3)


def ready(key):
    app = get(*key)
    status = app.get("status", {})
    sync = status.get("sync", {})
    health = status.get("health", {}).get("status")
    good = (sync.get("status") == "Synced" and sync.get("revision") == SHA
            and app.get("spec", {}).get("source", {}).get("targetRevision") == SHA
            and not any(x["type"].endswith("Error") for x in status.get("conditions", [])))
    return good, [key[1], sync.get("status"), health, sync.get("revision"), status.get("conditions", [])]


def synced(*apps):
    for key in apps:
        wait(key, lambda: ready(key))


def root(key, **params):
    ns, name = key
    source = dict(repoURL=REPO, targetRevision=SHA, path="labs/d1c/" + name,
                  helm={"valuesObject": dict(params, repository=REPO, revision=SHA)})
    spec = dict(project="d1-" + name, source=source,
                destination={"server": SERVER, "namespace": P if key == PR else W},
                syncPolicy={"automated": {"prune": False, "selfHeal": True},
                            "syncOptions": ["FailOnSharedResource=true"]})
    apply(obj(ARGO, "Application", ns, name, spec=spec))


def prepare():
    for ns in (ROOTS, P, W, OBS, APPS):
        apply(obj("v1", "Namespace", None, ns))
    for name, origin, dest, kinds in (
        ("platform-root", ROOTS, P, [("argoproj.io", "Application")]),
        ("workloads-root", ROOTS, W, [("argoproj.io", "Application")]),
        ("platform", P, OBS, [("", "ConfigMap")]),
        ("workloads", W, APPS, [("apps", "Deployment"), ("", "ConfigMap")]),
    ):
        spec = dict(sourceRepos=[REPO], sourceNamespaces=[origin],
                    destinations=[dict(server=SERVER, namespace=dest)],
                    clusterResourceBlacklist=[dict(group="*", kind="*")],
                    namespaceResourceWhitelist=[dict(group=g, kind=t) for g, t in kinds])
        apply(obj(ARGO, "AppProject", CP, "d1-" + name, spec=spec))
    rbac = "rbac.authorization.k8s.io"
    for ns in (ROOTS, P, W):
        subjects = [dict(kind="ServiceAccount", name="argocd-server", namespace=CP)]
        if ns == W:
            subjects.append(dict(kind="User", name="d1-observer", apiGroup=rbac))
        apply(obj(rbac+"/v1", "Role", ns, "d1-view",
                  rules=[dict(apiGroups=["argoproj.io"], resources=["applications"],
                              verbs=["get", "list", "watch"])]))
        apply(obj(rbac+"/v1", "RoleBinding", ns, "d1-view", subjects=subjects,
                  roleRef=dict(apiGroup=rbac, kind="Role", name="d1-view")))
    patch("argocd-cmd-params-cm", {"application.namespaces": ",".join([ROOTS, P, W])})
    patch("argocd-cm", {"application.resourceTrackingMethod": "annotation"})
    for item in ("deployment/argocd-server", "statefulset/argocd-application-controller"):
        resource, name = item.split("/")
        env = get(CP, name, resource)["spec"]["template"]["spec"]["containers"][0].get("env", [])
        check(any(var.get("valueFrom", {}).get("configMapKeyRef", {}).get("key") == "application.namespaces"
                  for var in env), "application.namespaces parameter not wired in " + name)
        k("-n", CP, "rollout", "restart", item)
    for item in ("deployment/argocd-repo-server", "deployment/argocd-server",
                 "statefulset/argocd-application-controller"):
        k("-n", CP, "rollout", "status", item, "--timeout=180s")
    record("bootstrap", revision=SHA, namespaces=[CP, ROOTS, P, W], projects=4,
           controller=get(CP, "argocd-application-controller", "sts")["spec"]["template"]["spec"]["containers"][0]["image"])


def stamp(item):
    return item["metadata"]["uid"], item.get("spec"), item.get("data")


def platform():
    return [stamp(get(*key)) for key in (PR, PL)] + [stamp(get(OBS, "d1-platform", "cm"))]


def deployment():
    return get(APPS, "d1-api", "deployment")


def workload_children():
    return [stamp(get(*key)) for key in (API, ECHO)] + [stamp(deployment()), stamp(get(APPS, "d1-echo", "cm"))]


def workloads():
    return [stamp(get(*WR))] + workload_children()


def image_ok(version):
    d = deployment()
    if not d:
        return False, "missing deployment"
    state = d.get("status", {})
    image = d["spec"]["template"]["spec"]["containers"][0]["image"]
    ready_all = (state.get("observedGeneration") == d["metadata"]["generation"]
                 and state.get("updatedReplicas") == state.get("availableReplicas") == state.get("replicas") == 1)
    return ready_all and image == "registry.k8s.io/pause:" + version, [image, state.get("availableReplicas")]


def gate():
    return ready(PL)[0] and get(OBS, "d1-platform", "cm").get("data", {}).get("database") in ("on", "off")


def access():
    def can(ns, verb, expected):
        r = subprocess.run(["kubectl", "auth", "can-i", verb, APP, "-n", ns, "--as=d1-observer"],
                           text=True, stdout=subprocess.PIPE, timeout=15)
        check((r.returncode, r.stdout.strip()) == ((0, "yes") if expected else (1, "no")), (ns, verb, r.stdout))
    for ns in (CP, ROOTS, P, W):
        can(ns, "get", ns == W)
        can(ns, "delete", False)
        can(ns, "patch", False)
    seen = json.loads(k("get", APP, "-n", W, "--as=d1-observer", "-o", "json"))["items"]
    names = sorted(a["metadata"]["name"] for a in seen)
    check(names == ["d1-api", "d1-echo"], names)
    record("kubernetes-rbac", visible=names, forbidden=["read other namespaces", "patch", "delete"])


def expected_error(key, condition, regex):
    def examine():
        status = get(*key).get("status", {})
        for c in status.get("conditions", []):
            if c["type"] == condition and re.search(regex, c["message"], re.I):
                return True, c["message"][:600]
        return False, [status.get("conditions"), status.get("operationState", {}).get("message")]
    return wait(key, examine, limit=65)


def negative_tests():
    original = workloads(), platform()
    for name, project, dest, kind, expected in [
        ("invalid-target", "d1-workloads", OBS, "InvalidSpecError",
         f"application destination server '{SERVER}' and namespace '{OBS}' "
         "do not match any of the allowed destinations in project 'd1-workloads'"),
        ("invalid-project", "d1-platform", OBS, "UnknownError",
         f"application 'invalid-project' in namespace '{W}' is not permitted to use project 'd1-platform'"),
    ]:
        # No automated sync. Only ask Argo CD to validate the Application.
        spec = dict(project=project, destination=dict(server=SERVER, namespace=dest),
                    source=dict(repoURL=REPO, targetRevision=SHA, path="labs/d1c/echo"))
        apply(obj(ARGO, "Application", W, name, spec=spec))
        msg = expected_error((W, name), kind, "^" + re.escape(expected) + "$")
        check(msg == expected and get(CP, project, "appprojects.argoproj.io"), msg)
        check(not get(OBS, "d1-echo", "cm"), "bad target received a resource")
        k("-n", W, "delete", APP, name, "--timeout=25s")
        record(name, condition=kind, reason=msg)
    check((workloads(), platform()) == original, "unexpected change during denials")


def ownership_test():
    original = workloads(), platform()
    spec = get(*ECHO)["spec"]
    check("FailOnSharedResource=true" in spec["syncPolicy"]["syncOptions"], spec)
    # Bound only this invalid fixture. Default automated backoff lasts beyond the test deadline.
    spec["syncPolicy"]["retry"] = {"limit": 1, "backoff": {"duration": "2s", "factor": 1, "maxDuration": "3s"}}
    # Request an actual diff. An identical manifest could be Synced without an operation.
    owner_key = "argocd.argoproj.io/tracking-id"
    marker = "lab.d1.example/duplicate"
    owner = get(APPS, "d1-echo", "cm")["metadata"]["annotations"][owner_key]
    spec["source"]["kustomize"] = {"commonAnnotations": {marker: "must-not-apply"}}
    apply(obj(ARGO, "Application", W, "d1-duplicate", spec=spec))

    def rejected():
        status = get(W, "d1-duplicate").get("status", {})
        op = status.get("operationState", {})
        why = op.get("message", "") + " " + str(status.get("conditions", []))
        rejected_owner = (op.get("phase") in ("Failed", "Error")
                          and status.get("sync", {}).get("status") == "OutOfSync"
                          and "Shared resource found" in why and "ConfigMap/d1-echo" in why
                          and W + "/d1-duplicate" in why and W + "/d1-echo" in why)
        return rejected_owner, [op.get("phase"), why[:450]]
    proof = wait("duplicate", rejected, limit=70)
    actual = get(APPS, "d1-echo", "cm")["metadata"]["annotations"]
    check(actual[owner_key] == owner and marker not in actual, "ownership changed")
    k("-n", W, "delete", APP, "d1-duplicate", "--timeout=25s")
    check((workloads(), platform()) == original, "unexpected change during negative tests")
    record("duplicate-owner", rejected=proof, tracking_unchanged=True, marker_absent=True)


def run():
    cluster = os.environ["CLUSTER"]
    check(os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("GITHUB_REPOSITORY") == "SterlingAureum/start-devops-baseline-test"
          and re.fullmatch(r"d1c-\d+-\d+", cluster) and re.fullmatch("[a-f0-9]{40}", SHA)
          and Path(os.environ["RUNNER_TEMP"], cluster+".owned").is_file()
          and os.environ["KUBECONFIG"] == str(Path(os.environ["RUNNER_TEMP"], cluster+".kubeconfig"))
          and k("config", "current-context") == "kind-" + cluster, "wrong workspace or kind")
    prepare()
    check(not gate() and not get(*WR), "bootstrap must wait")
    root(PR, database="off")
    bootstrap_gate()
    synced(PR, PL)
    check(not get(*WR), "unexpected workloads root")
    record("platform-first", prerequisite="ready", workloads_before_gate=False)
    root(WR, version="3.9")
    wait("initial", lambda: image_ok("3.9"), limit=210)
    synced(*ALL)
    for key in ALL:
        check(not get(*key)["metadata"].get("finalizers"), "unexpected cascade")
    echo = get(APPS, "d1-echo", "cm")
    check(echo["data"] == {"stable": "yes"}, echo["data"])
    tracking = echo["metadata"]["annotations"]["argocd.argoproj.io/tracking-id"]
    record("dual-root", synced=[ready(key)[1][:3] for key in ALL], tracking=tracking)
    access()
    steady = platform(), stamp(get(*ECHO)), stamp(echo)
    root(WR, version="3.10")
    image = wait("upgrade", lambda: image_ok("3.10"))
    synced(*ALL)
    check(steady == (platform(), stamp(get(*ECHO)), stamp(get(APPS, "d1-echo", "cm"))), "upgrade spill")
    record("workload-image", before="3.9", after=image, platform_unchanged=True, echo_unchanged=True)
    before = workloads()
    root(PR, database="on")
    wait("flag change", lambda: (get(OBS, "d1-platform", "cm")["data"]["database"] == "on", "database"))
    synced(*ALL)
    check(before == workloads(), "database toggle changed workload")
    record("platform-flag", database="on", workloads_unchanged=True)
    negative_tests()
    root(WR, version="3.10", fault=True)
    msg = expected_error(API, "ComparisonError", "missing|not exist|not found")
    synced(WR, ECHO, PL, PR)
    check(image_ok("3.10")[0], "previous release unavailable")
    root(PR, database="off")
    wait("platform during fault", lambda: (get(OBS, "d1-platform", "cm")["data"]["database"] == "off", "flag"))
    synced(PR, PL, ECHO)
    expected_error(API, "ComparisonError", "missing|not exist|not found")
    record("child-fault", reason=msg, workloads_root="Synced", platform_updated="off", old_deployment_available=True)
    root(WR, version="3.10")
    wait("fault cleared", lambda: (get(*API)["spec"]["source"]["path"] == "labs/d1c/api" and ready(API)[0], ready(API)[1]))
    synced(*ALL)
    check(before == workloads(), "did not recover original workload")
    record("child-recovery", original_spec_and_uid=True)
    stable, old = platform(), workloads()
    check(not get(*WR)["metadata"].get("finalizers"), "refuse cascade")
    k("-n", ROOTS, "delete", APP, WR[1], "--cascade=orphan", "--timeout=25s")
    check(not get(*WR), "root remains")
    synced(PR, PL, API, ECHO)
    check(stable == platform() and old[1:] == workload_children() and image_ok("3.10")[0], "orphan changed child")
    record("noncascade-exit", workloads_root_absent=True, children_and_targets_retained=True, platform_unchanged=True)
    root(WR, version="3.10")
    synced(*ALL)
    now = workloads()
    check(now[0][0] != old[0][0] and now[1:] == old[1:] and platform() == stable, "reattach mismatch")
    record("noncascade-reinstall", root_replaced=True, children_and_targets_retained=True, platform_unchanged=True)
    ownership_test()
    synced(*ALL)
    record("pass", revision=SHA, cluster=cluster)


if __name__ == "__main__":
    try:
        run()
    except Exception:
        if (os.environ.get("GITHUB_ACTIONS") == "true"
                and re.fullmatch(r"d1c-\d+-\d+", os.environ.get("CLUSTER", ""))
                and k("config", "current-context") == "kind-" + os.environ["CLUSTER"]):
            for key in (*ALL, (W, "invalid-target"), (W, "invalid-project"), (W, "d1-duplicate")):
                record("failure-state", detail=summary(key))
        raise
