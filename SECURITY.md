# Security policy

## Reporting a vulnerability

Please do not open a public issue for a security problem. Report it privately through GitHub's
"Report a vulnerability" option on this repository, or contact the maintainers through the
repository profile.

Include what you ran, what happened, and which version you used (`selfheal --version`).

## Scope

In scope: anything that lets a run change a namespace it is not allowed to, bypass a guardrail,
leak an API key, or roll back to the wrong revision.

Out of scope: model accuracy on a given fault. Report that as a normal issue, with the evidence file.
