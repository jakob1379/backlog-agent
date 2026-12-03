# The agent posts to GitHub as its own App

The agent reaches GitHub as `jgalabs-backlog-agent`, a GitHub App on the owner's
account, not with the owner's personal token. Everything it posts, opens, pushes
and merges shows up as `jgalabs-backlog-agent[bot]`. This is ADR 0002 for
GitHub: while the agent posted as the owner, the only thing that told its text
from the owner's was the `<!-- backlog-agent -->` line, and a child writes that
line itself. A prompt-injected child that left it off posted text `plan` and the
review runs read as the owner's.

Every command that talks to GitHub first runs `mint-token`, which signs a
request with the App's key, `~/.config/backlog-agent-minter/app.pem`, and prints
the installation token it gets back. The token lasts an hour and reaches only
the repos the App is installed on, and `collect` reads its repos from that
installation. The owner is the account the App is installed on.

## Considered Options

- **A second user account (a machine user).** It needs an invite to every repo,
  a long-lived token, and has no bot badge. The App is installed once, its
  tokens expire on their own, and GitHub marks its posts as a bot's.
- **A timer that keeps a token file fresh.** It makes the project depend on a
  scheduler of its own next to the one that starts the runs, and a stopped timer
  breaks every run. Minting on demand costs two requests per command and leaves
  the scheduling to whoever runs the agent.
- **The key readable only by root, decrypted by a root timer from
  `/etc/credstore.encrypted`.** It keeps the key from a child only while a child
  cannot become root, and the owner's user is in the `docker` and `libvirtd`
  groups and is a Nix trusted user, each of which is root without a password. It
  cost a `sudo` after every reboot or a system config change, for no real
  boundary.
- **Moving the agent's old issues and comments to the App.** GitHub cannot
  change who authored an issue, so this would mean refiling them, which breaks
  their cards' links.

## Consequences

- `plan`'s rules are unchanged. `collect` records an issue or issue comment by
  the App with the owner as its author and `by_agent` set, exactly as one the
  agent posted with the owner's token and marked. A post by the owner that
  starts with the marker still counts as the agent's, so the open findings filed
  before the App keep their place, and nothing posted as the owner can be the
  App's.
- Only a pull request by the App is an agent pull request. One the owner opened
  on an agent branch gets no review run and cannot land.
- A review thread the App opens is never feedback, with or without the marker.
- There is no token to rotate, so `plan` no longer warns about one, and a child
  that runs for hours never holds an expired one. When minting fails,
  `mint-token` prints `mint-failed` as the token, so `gh` is refused instead of
  falling back to the owner's login.
- The App has no Administration permission and is on no ruleset's bypass list,
  so a ruleset binds the agent as it binds anyone. An approving review by the
  owner can now be required on an agent pull request, which ADR 0004 ruled out
  because the agent and the owner were one account.
- A child can read the key, as it could read the owner's token before. Leaked,
  it reaches only the repos the App is installed on, and deleting it on the
  App's page ends it. Running the agent as its own unprivileged user is the next
  step: it keeps the owner's other credentials away from a child.
