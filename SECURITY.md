# Security policy

Vannus is a prototype that runs on synthetic data. It is not meant for production use, and no version receives security fixes on a schedule.

## Reporting a problem

Use **[GitHub private vulnerability reporting](https://github.com/soulipaco/vannus/security/advisories/new)**: the *Report a vulnerability* button under the repository's **Security** tab opens a draft advisory that only you and the maintainer can see. Do not open a public issue for anything that includes a working credential, a real person's data or a step-by-step exploit.

## What counts

The project's own promises are the useful scope. Reports are most welcome when one of them breaks:

- **No content is stored.** A usage row, note, gap or query that keeps prompt or response text, file content or tool output, contrary to [`docs/PRIVACY.md`](docs/PRIVACY.md).
- **Free text is redacted.** A secret, connection string, e-mail address or phone number that passes the redactor (`src/vannus/harvest/redact.py`) in a field that is stored. The patterns are heuristics, so a miss is a finding, not a surprise.
- **Identity comes from the token.** A tool call that acts as another principal, or that tells a denied asset apart from an absent one.
- **Approval is bound to the digest.** A proposal that reaches a release without an approval of its exact content digest, or a release that cannot be rolled back.
- **No secrets in files.** A real token, host, workspace id or warehouse id anywhere in the repository or its history.

The tokens in `src/vannus/estate*/principals.yml` and the `dapi…` strings in `tests/` are synthetic test values for the redactor and the auth layer; they open nothing.

## Secret handling

Configuration comes from `vannus.toml` (git-ignored) and environment variables. The pseudonym key is read from the variable named in `pseudonym_key_env`, never from a file. The Databricks path uses the Databricks CLI's own sign-in profiles; no token is written into this repository.
