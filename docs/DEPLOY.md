# Deploy Athena to the existing home server

Use this for application releases after the initial installation. It assumes the
existing SSH alias, Docker Compose projects, secrets, database schema, backup
service, private networking and Cloudflare Access configuration. The remote host
needs Bash, Python 3, flock, curl and Docker Compose v2. This rollout does not
install services from scratch, migrate the database or rotate credentials.

## From PowerShell

Run from the repository root. Preview packages local files without using SSH.
For a release, commit the deployment files and your changes first. Apply checks
tracked application files for edits, and excludes untracked Python modules from
the source globs. Use a trusted checkout of the intended revision.

```powershell
.venv\Scripts\python.exe infra\deploy.py
.venv\Scripts\python.exe -m pytest -q
if ($LASTEXITCODE -eq 0) { .venv\Scripts\python.exe infra\deploy.py --apply }
```

Stay connected until verification finishes. Keep the paper worker paused and
avoid control commands during deployment. The same server lock protects local
and Actions runs of this script. Older deployment scripts do not take that lock.

## Enable GitHub Actions once

1. In [Actions settings](https://github.com/akashs7/athena-research-platform/settings/actions),
   enable Actions and allow the GitHub-owned `actions/checkout` action.
   In [Environments](https://github.com/akashs7/athena-research-platform/settings/environments),
   create **home-server**. Under **Deployment branches and tags**, choose
   **Selected branches and tags** and add a **Branch** rule for `main`.
   Enable **Required reviewers** and save. For a solo maintainer approving
   their own runs, leave **Prevent self-review** off. Protect changes to
   main and review the exact commit before approval. This public repository's
   deployment job can run Docker commands on the server.
2. Create a dedicated [Cloudflare Access service token](https://developers.cloudflare.com/cloudflare-one/access-controls/service-credentials/service-tokens/).
   Name it `athena-github-deploy` and save the ID and secret when shown.
   In Zero Trust, open the Access application for the **SSH hostname**.
   Add a policy with action **Service Auth** and an **Include → Service Token**
   rule selecting only this token. Keep your existing interactive SSH
   policy and leave the dashboard's user login policy alone.
3. Generate a dedicated Ed25519 key pair for the runner. Install only its public
   key with the `restrict` option in the deployment account's authorized_keys.
   Use the account that owns ~/athena-postgres and can run Docker. Keep the
   private key outside the repository. Verify the server host key using the
   already trusted SSH connection or server console. Use the commands below.
4. Add these six **environment secrets** in GitHub. Do not paste them in chat.

| Name | Value |
|---|---|
| SSH_HOST | Cloudflare SSH hostname without scheme or path |
| SSH_USER | Server deployment account |
| SSH_PRIVATE_KEY | Dedicated noninteractive private key, including line breaks |
| SSH_KNOWN_HOSTS | Verified OpenSSH line beginning with the SSH_HOST hostname, followed by key type and public host key |
| CF_ACCESS_CLIENT_ID | Service token client ID |
| CF_ACCESS_CLIENT_SECRET | Service token secret |

5. Go to **Actions → Deploy Athena → Run workflow**, select **main** and run.
   The first job tests the selected commit. The deployment job uses a fresh
   runner and the protected environment. No push or pull request triggers it.
   GitHub's [manual workflow guide](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow)
   describes the branch and permissions requirements.

### Prepare the SSH secrets in Windows PowerShell

Run from your normal Windows account where `ssh home-server` already works.
Confirm that `hostname` is the Cloudflare SSH DNS name and `user` owns the
deployment directory. Use those two values for `SSH_HOST` and `SSH_USER`.

```powershell
ssh.exe -G home-server | Select-String '^(hostname|user) '
ssh.exe home-server 'cd ~/athena-postgres && docker compose version && command -v flock python3 curl'
```

Generate a new key once, outside the checkout. Press Enter twice for an
empty passphrase so the runner can use the dedicated key unattended. Stop
if prompted to overwrite an existing key.

```powershell
$key = Join-Path $HOME '.ssh/athena-github-deploy'
ssh-keygen.exe -t ed25519 -C athena-github-deploy -f $key
$pub = (Get-Content -Raw "$key.pub").Trim()
ssh.exe home-server "umask 077 && mkdir -p ~/.ssh && printf '\n%s\n' 'restrict $pub' >> ~/.ssh/authorized_keys"
ssh.exe -o IdentitiesOnly=yes -i $key home-server 'id -un'
```

Read the public host key through the existing trusted SSH connection.
The resulting line goes into `SSH_KNOWN_HOSTS`. If the server uses a
different host key algorithm, obtain the corresponding public key from
the server administrator.

```powershell
$sshName = ((ssh.exe -G home-server | Select-String '^hostname ').Line -split ' ')[1]
$hostKey = ssh.exe home-server 'cat /etc/ssh/ssh_host_ed25519_key.pub'
"$sshName $hostKey"
```

Paste the complete contents of the file at `$key` into the environment
secret `SSH_PRIVATE_KEY` using a trusted local editor. Preserve the BEGIN and
END lines and line breaks. The `.pub` file is the public half. Never put
the private key in Git, terminal output, issues, or workflow logs.

After approval, check for **Verified release** and the expected SHA in the
deploy job. Confirm the dashboard is protected, the worker is paused and
the recorder shows the next session. A successful build alone is insufficient.

## Test dependencies and caching

The test job uses Python 3.12 and installs `requirements-test.txt` into a
fresh virtual environment. The first successful test job populates the pip
download cache. [actions/setup-python](https://github.com/actions/setup-python#caching-packages-dependencies)
restores it on subsequent runs using the test requirements file as part of
the cache key. Check **Set up Python and restore pip cache** in the job log.
Pip still installs packages and checks dependencies on each run.

Add dependencies needed by the tests to `requirements-test.txt`. The full
`requirements.txt` includes that file and adds the optional research tools,
server and migration dependencies. Docker builds on the home server use
their own layer cache.

## FinBERT inference

The deployment builds a separate CPU validator image from the candidate
recorder image. The first build downloads CPU PyTorch and the pinned
[ProsusAI FinBERT](https://huggingface.co/ProsusAI/finbert) tokenizer and
weights. Docker caches these layers. The model card lists CC BY-NC-SA 4.0.
The build checks the weights digest and runs inference. The rollout tests
the image offline as a non-root user before switching services. Rollback
restores the previous validator image alongside the recorder and web images.

The validator reads local model files under `/opt/finbert`. No manual
model setup is needed. News retrieval still requires network access.
After a session starts, check the [captured scores](OPERATIONS.md#news-and-market-context)
and the worker signal. A successful build alone cannot verify headline
availability or predictive performance.

## Troubleshoot a WebSocket handshake failure

For SSH exit 255 the Actions runner makes one diagnostic WebSocket request
to the configured SSH hostname. It does not follow redirects or retry deployment.
Look for the HTTP status and Ray ID in the deploy job. The probe is a separate
request and may differ from the original connection.

- **302, 401 or 403** — Check Cloudflare Access authentication logs at the run
  time, then security events for the Ray ID. Confirm the exact SSH hostname,
  Service Auth policy assignment, selected service token and expiry. Ensure
  both GitHub environment secrets belong to the same token. Keep the full
  client ID, including its suffix. Copy values without quotes or header names.
- **502 or another 5xx** — Inspect tunnel health and the route to the SSH daemon
  from the connector. Keep public port forwarding disabled.
- **101** — The second WebSocket upgrade succeeded. Check the earlier SSH error
  for host key or public key rejection. Do not disable host verification.

See [Cloudflare Tunnel troubleshooting](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/troubleshoot-tunnels/common-errors/).

## What changes

The script checks both calendars and blocks deployment from 30 minutes before
open until 30 minutes after the strategy close (16:00 IST on regular days).
This protects the 15:45 capture cutoff and 15:47 audit start. It requires a paused, flat worker with no
unresolved exposure or queued commands. It builds three commit-tagged images on
the server using Docker's build cache. The worker shares the recorder image.
The validator adds CPU inference to that base. The dashboard uses the web image.

After import checks, the script swaps application source and Compose files,
then runs [Compose up](https://docs.docker.com/reference/cli/docker/compose/up/)
with `--no-build --force-recreate --wait` for all three application projects.
Expect a brief monitoring outage. It checks standby, authenticated access
configuration, unsigned request rejection and paper state. PostgreSQL, backups,
reports, volumes, credentials and trading controls stay in place.

If a switch or health check fails, the script attempts to restore the previous
source and image tags and recreate the applications. A failed rollback or
interrupted SSH connection needs inspection. Check `docker compose ps` from
each of the recorder, worker and monitor directories under ~/athena-postgres.
Release directories and image tags remain for recovery and consume disk space.
Review them periodically. Rollback covers application code only. For a planned
revert, revert the change on main and run the workflow again.
