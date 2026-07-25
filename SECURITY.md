# Security Policy

## Reporting a vulnerability

Please do not open a public issue for vulnerabilities involving privilege escalation, unsafe deletion, path traversal, or command injection.

Report the issue privately through GitHub's **Security** tab using a private vulnerability report. Include reproduction steps, affected versions or commits, and any proposed mitigation.

## Security model

The utility performs discovery and preview generation without elevated privileges. It invokes `sudo` only when the user explicitly chooses installation or uninstallation.

Privileged operations are constrained by:

- Fixed WirePlumber and manifest destinations.
- Generated ACP filenames matching `audio-device-toggle-[0-9a-f]{12}.conf`.
- Managed-path validation before installation or deletion.
- Argument-vector subprocess calls without a shell.
- Root/package-controlled ACP base-profile locations.
- A manifest plus conservative recovery when the manifest is malformed.

Users should inspect the `/tmp` preview bundle and `INSTALL-PLAN.txt` before installation.

## Supported versions

Security fixes are applied to the current `main` branch. Until tagged releases exist, users should update to the latest commit before reporting an issue already fixed upstream.
