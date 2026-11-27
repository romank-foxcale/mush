# Verify mush on macOS

This check closes the macOS item of plan D7. Part A proves the sandbox (escape, network, kill, logins, the agent contract and docker gates) with no model call. Part B adds real agent calls through Headroom. Send the results listed at the end of each part.

## Before you start

1. Install Docker Desktop for Mac and start it.
2. On a Mac with an Apple chip, open Docker Desktop > Settings > General and turn on "Use Rosetta for x86_64/amd64 emulation on Apple Silicon". The agent image is x86-64 only (plan D20), so it runs under Rosetta.
3. Install the tools:
   ```sh
   brew install git gh uv
   gh auth login
   ```
4. Note your chip, for the record:
   ```sh
   uname -m          # arm64 = Apple chip, x86_64 = Intel
   docker version --format '{{.Server.Version}}'
   ```

## Part A: the sandbox, no model calls (about 20 minutes, most of it the first image build)

1. Get the code:
   ```sh
   git clone https://github.com/romank-foxcale/mush.git ~/mush
   cd ~/mush
   uv sync --locked
   ```
2. Run the unit tests. Expect every test to pass:
   ```sh
   uv run pytest -q
   ```
3. Run the container tests. The first run builds the agent image under emulation, which takes several minutes:
   ```sh
   MUSH_CONTAINER_TESTS=1 uv run pytest -q tests/test_sandbox_containers.py tests/test_agents_containers.py tests/test_gates_containers.py
   ```
   Expect `24 passed`. These tests use a stub Headroom on your Mac, so they need no login and no model.
4. Send: the output of `uname -m`, the Docker version, and the last line of steps 2 and 3. If a test fails, send its full failure text.

## Part B: real agent calls (about 15 minutes of model calls)

Part B needs Headroom on the Mac and the agent logins.

1. Install and start Headroom on port 8787, the same way as on Windows. Check it:
   ```sh
   curl -s http://127.0.0.1:8787/health
   ```
2. Log in to the agents:
   - Codex: `codex login`. The login goes to `~/.codex/auth.json`, which mush copies into the container.
   - Claude: on macOS the login is in the Keychain, not in a file, so mush cannot copy it. Make a token and put it in the shell:
     ```sh
     claude setup-token
     export CLAUDE_CODE_OAUTH_TOKEN=<the token it prints>
     ```
3. Check the setup. Expect `ok` on every line:
   ```sh
   cd ~ && mkdir mush-doctor && cd mush-doctor && uv run --project ~/mush mush init
   printf '[defaults]\nbase_url = "http://localhost:8787"\n\n[agents]\nclaude = { cli = "claude", model = "claude-sonnet-5-5" }\ngpt = { cli = "codex", model = "gpt-6.1-sol", base_url = "http://localhost:8787/v1" }\n' > mush.toml
   uv run --project ~/mush mush doctor
   ```
4. Run the end-to-end driver on the 1-repo workspace (a docker gate, plan, a council fix, a solo build, `next --paste`):
   ```sh
   cd ~/mush
   uv run python tests/e2e/run.py ~/mush-e2e --only w1
   ```
   Expect `no failures` at the end. To run every workspace (about 15 minutes more), use `--only w0,w1,w2`.
5. Send: the output of step 3, and the file `~/mush-e2e/results.json`.

## Clean up

```sh
docker image ls localhost/mush-agent      # the image is about 2.8 GB
docker image rm $(docker image ls -q localhost/mush-agent)
rm -rf ~/mush-e2e ~/mush-doctor
```
