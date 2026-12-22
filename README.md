# Template gate rehearsal

This public sandbox tests pull request checks against GitHub's proposed merge
and checks the resulting merge commit on `main`. It has no deployment,
publication, or cloud access steps. Use the **Create a merge commit** method.

## Trust and scope

- The initial base is `8b4683b4067a68584e4f4fb4c79001cec77e7aa6`.
  Only that base reads the three verifier modules from the
  [pinned upstream revision](https://github.com/SterlingAureum/startup-devops-baseline/tree/e634ff3bc9e5ff7be5f6880cf842e99e5aa199e1/scripts/delivery).
  Their bytes and modes are checked on the candidate. The MIT license
  in this repository matches the upstream license.
- Later events import only the modules stored in the protected base.
  Ordinary changes to the workflow, owners or scripts are blocked by the
  comparison step. Changes to that policy require separate review.
- The sample under `fixtures/reference` is scanned in a detached Git snapshot.
  It contains one synthetic Kustomize version and a matching record. The
  repository's active publication roots stay empty. New versions require
  independent review and are blocked by this workflow.
- The two checks are `delivery template-integrity` and `delivery quality-gates`.
  The aggregate runs even after a skipped or failed comparison and accepts
  only success for the exact event SHA. This sandbox tests the template
  dependency of the upstream aggregate, without the unrelated application jobs.

## Hosted checks

Use a separate owner for approval. Check the latest head, both check sources
and the proposed merge tree before approving. Compare that tree with the
actual merge tree and wait for the push checks. For rejections, record the
GitHub response and verify that the base tip did not move. Do not merge
negative test branches.

GitHub can regenerate the temporary merge commit while both parents and
the file tree remain unchanged. Compare the logged checked SHA with the
live PR merge ref before admission. If it changed, obtain a fresh PR event
and verify that revision. A successful check shown on the head alone
does not identify the tested merge. The final push has its own commit ID.

## Review model

Use two required checks from GitHub Actions, strict updates, protected
verifier code and independent human review. Maintainers must inspect
changes to the workflow itself. Its source App ID cannot identify a
specific workflow implementation.

A separately managed GitHub App can supply an additional check named
`trusted template admission` for a stronger trust boundary. Keep its
credentials outside the candidate repository. The standard rehearsal
requires no custom App and leaves live sharing closed.

## Import rehearsal

`fixtures/catalog` is an isolated copy of the managed roots from the
[pinned public example](https://github.com/SterlingAureum/startup-devops-baseline/tree/e634ff3bc9e5ff7be5f6880cf842e99e5aa199e1/delivery/examples/template-integrity/sample).
It includes Helm and Kustomize inputs, a component and their records.
Treat it as a separate repository root for source comparison. The
ordinary required checks cover the active roots and reference sample.
Compare this additional catalog separately before approval. Never
deploy the catalog or treat it as a publication authorization.
