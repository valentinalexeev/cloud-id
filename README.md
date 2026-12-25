# cloud-id

Audit and switch AWS, GCP, OKD (OpenShift) and OCI (Oracle Cloud) identities on your machine, interactively and from scripts.
Never prints secrets; the only writes are `refresh` (logins) and `adc-save`.

## Layout

| Path | Installed to (symlink) | Purpose |
|---|---|---|
| `bin/cloud-id` | `~/.local/bin/cloud-id` | the CLI (Python 3, stdlib only) |
| `shell/cloud-id.zsh` | `~/.local/share/cloud-id/cloud-id.zsh` | per-terminal helpers: `awsuse`, `awsoff`, `gcpuse`, `gcpoff`, `okduse`, `okdoff`, `ociuse`, `ocioff`, `cloud_prompt_info` |
| `config/config.example.json` | (copy to `~/.config/cloud-id/config.json`) | primary GCP account, break-glass identities (aws, gcp, okd, oci), optional OKD aliases |
| `tests/` | | offline smoke tests |

The real `~/.config/cloud-id/config.json` is personal and is **not** in the repo.

## Requirements

Python 3.9+ (standard library only), zsh for the shell helpers, and the CLIs of the clouds you use:
`aws`, `gcloud`, `oc`, `oci`. Clouds whose CLI is missing are skipped. Developed on macOS.

## Install

    make install          # symlinks bin/ and shell/ into ~/.local
    make test             # offline checks
    # in ~/.zshrc:
    source ~/.local/share/cloud-id/cloud-id.zsh

## Profile detection

Identities are discovered automatically on every run. There is nothing to register:

- AWS: `~/.aws/config` and `~/.aws/credentials`
- GCP: gcloud configurations in `~/.config/gcloud`, and accounts from `gcloud auth list`
- OKD: token-based contexts in your kubeconfig
- OCI: `~/.oci/config`

`config.json` is optional. It only names your primary GCP account, break-glass identities and OKD aliases.

## Usage

    cloud-id                      # all profiles/configs, login status, warnings
    cloud-id aws | gcp | okd | oci | whoami
    cloud-id run <identity> -- <command>     # e.g. cloud-id run acme-dev -- aws s3 ls
    cloud-id run okd:east -- oc get pods     # e.g. an OpenShift cluster
    cloud-id run oci:acme-oci -- oci os ns get   # an Oracle Cloud profile
    cloud-id refresh [--dry-run]  # interactive logins for expired sessions
    cloud-id adc-save <gcloud-config>

See the docstring at the top of `bin/cloud-id` for full details.

## Remote shells and web terminals (SSH, Warpgate)

cloud-id uses the profiles and credentials of the host it runs on. When that host is reached over
SSH, `refresh` switches to logins that do not need a browser there, and wraps the printed URLs in
OSC 8 hyperlinks so they are clickable even in web terminals that do not detect plain URLs.
Force it with `--remote` or `CLOUD_ID_REMOTE=1` (e.g. after `sudo`), disable it with `CLOUD_ID_REMOTE=0`.

| Cloud | Remote login | From a web terminal |
|---|---|---|
| AWS SSO | device code | yes |
| AWS console login | `aws login --remote`, paste the code back | yes |
| GCP, ADC | `--no-launch-browser`, paste the code back | yes |
| OKD | needs `ssh -L 8280:localhost:8280` | no, use an SSH client |
| OCI session | needs `ssh -L 8181:localhost:8181` | no, use an SSH client or an API key |

tmux drops hyperlinks unless enabled: `set -as terminal-features ",*:hyperlinks"`.
A bastion that records sessions also records the login URLs and any code you paste.

## OKD / OpenShift

An OKD identity is a kubeconfig context whose user has a bearer token from `oc login`
(contexts using an exec plugin or certificates, i.e. GKE, EKS and kind, are not OKD).
Select it by alias (the `api.<alias>.` label of the cluster host), by full context name,
or by an alias set in `config.json`: `{"okd": {"aliases": {"prod": "<context>"}}}`.

- Tokens are never read or printed (`oc config view` redacts them; `oc whoami -t` is not used).
- `oc`/`kubectl` have no per-process context variable, and `oc login`, `oc project` and
  `oc config use-context` rewrite the global `current-context`. `cloud-id run` and `okduse`
  therefore prepend a tiny override kubeconfig (only `current-context`, no secrets, in
  `~/.cache/cloud-id/kube/`) to `KUBECONFIG`, and also set `HELM_KUBECONTEXT` and `KUBE_CTX`.
- Status: `OK`, `LOGIN` (token expired: `cloud-id refresh <alias>`, which runs `oc login --web`
  and restores the previous global context), `UNREACHABLE` (VPN or cluster down; a login does
  not help), `CERT` (TLS not trusted), `ERR`.
- Break-glass: `kube:admin` and `system:admin` users always need `--allow-break-glass`; add
  more contexts or aliases under `breakglass.okd`.

## OCI (Oracle Cloud)

An OCI identity is a profile in `~/.oci/config` (or `$OCI_CLI_CONFIG_FILE`). Select it by name;
write `oci:<profile>` when the name also exists elsewhere (if `admin` is both an AWS and an OCI
profile, an unprefixed `admin` is refused).

- Kinds: `api-key` (user + key file, long-lived) and `session` (`security_token_file`, made by
  `oci session authenticate`). Session profiles need `OCI_CLI_AUTH=security_token`; `cloud-id run`
  and `ociuse` set it, and clear it for api-key profiles. `OCI_CLI_PROFILE` selects the profile.
- Key and token files are never opened (only their existence is checked). The check is
  `oci os ns get`, which needs no IAM policy and shows the tenancy's namespace; stdin is closed so
  an expired session cannot start the CLI's interactive re-login.
- `OCI_CLI_PROFILE` and `OCI_CLI_AUTH` are read by the `oci` CLI only. Terraform and the SDKs
  do not pick them up through `cloud-id run` (their env vars are not wired here).
- Billing/quota is per tenancy; the banner of `cloud-id run` states the tenancy and region.
- Status: `OK`, `LOGIN` (session expired: `cloud-id refresh oci:<profile>` runs
  `oci session authenticate --profile-name <p> --region <r>` in the browser and rewrites that
  profile), `DEAD` (api-key rejected; a login cannot fix it), `NOCREDS` (file missing),
  `UNREACHABLE`, `BAD`, `ERR`. API-key profiles are never refreshed.
- Break-glass: none assumed. List profile names under `breakglass.oci`; `run` and `ociuse` then
  need `--allow-break-glass`, and `refresh` only refreshes them when named.
- `cloud-id oci` also warns about private `.pem` files under `~/.oci` that no profile uses.

## License

MIT, see [LICENSE](LICENSE).
