# Template publication and import rehearsal

This isolated repository uses two mandatory GitHub Actions checks and a
separate code-owner approval on protected main. It has no cloud deployment,
package push, credential or external publishing step. A merge here records
synthetic examples only.

## Review the installation separately

The policy installation starts from the protected merge of #6. Only the
workflow, this guide and two pinned helper blobs may change together.
It runs the original baseline verifier on empty roots and never executes
the proposed helpers. Review the workflow itself before approval. For
subsequent changes the job reads its Python code from the protected base,
rejects edits to controls or fixtures and compares the actual GitHub test
merge. The aggregate requires explicit success for the exact event SHA.

## Review a release

The sandbox permits two separate, one-time batches. Both require a current
branch, a clean comparison, exact source records, render tests and host
approval. No proposal may select its own source or role.

| Operation | Approved input | Render tests |
| --- | --- | --- |
| Publish | The staged sandbox Kustomize version 1.0.0 under fixtures/reference on the protected base | Generated ConfigMap and data |
| Import | The Helm chart, Kustomize base and component from the [pinned example](https://github.com/SterlingAureum/startup-devops-baseline/tree/589906040094d3a9793e7d431c78cf1ed236b56b/delivery/examples/template-integrity/sample) | Chart objects, Kustomize objects and component output |

The approved catalog under fixtures/catalog must match the three pinned
publisher subtrees. The verifier compares proposed content and records with
these trusted inputs before rendering isolated copies of approved files.
A matching request is eligible for review. It still needs approval through
the branch rule. Any other new batch, rewritten ID, mixed change, missing
record or comparison failure blocks the update.

Use **Create a merge commit**. Check that the pushed tree matches the
reviewed topic tree and the push jobs pass. A failed post-merge recheck
stops further use and calls for reviewed remediation. Never merge negative
controls. Keep a separate review boundary for future changes to this policy.
