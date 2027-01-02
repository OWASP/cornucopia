# Copi

## What is Copi?

Copi is an online place where you can play Cornucopia and Elevation of Privilege. You can play all the editions of Cornucopia  (website and mobile) as well as the Elevation of Privileges game.

## Dev Environment Setup

If you want to contribute to Copi, follow the guide below to set up your development environment.

### Installation by Operating System

#### Mac

##### Get Homebrew

```bash
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"

echo '# Set PATH, MANPATH, etc., for Homebrew.' >> /Users/tai/.zprofile
echo 'eval "$(/opt/homebrew/bin/brew shellenv)"' >> /Users/tai/.zprofile
eval "$(/opt/homebrew/bin/brew shellenv)"
```

##### Get Elixir

```bash
brew install elixir
```

#### Linux and Windows

Follow the installation process for your [Linux distribution](https://elixir-lang.org/install.html#gnulinux) and [Windows](https://elixir-lang.org/install.html#windows).

### Install the Elixir package manager, Hex

```bash
mix local.hex
```

#### Check you've got Elixir 1.18 and Erlang 27, or higher

```bash
elixir -v
```

### Install the web application framework, Phoenix (this line will change when 1.7 goes GA)

```bash
mix archive.install hex phx_new
```

### PostgreSQL with Docker

[docs.docker.com/desktop/install/mac-install/](https://docs.docker.com/desktop/install/mac-install/)

After installing docker, You can create an instance of the Postgres image:
```bash
openssl rand -base64 32 # please note the output. E.g: 5xpdhzomIy4Di+UFw/r7SJSb7pvQhPitXGoet7fbMCY=
# Linux
export COPI_ENCRYPTION_KEY="5xpdhzomIy4Di+UFw/r7SJSb7pvQhPitXGoet7fbMCY="
export POSTGRES_PASSWORD=POSTGRES_LOCAL_PWD

# Windows
$env:COPI_ENCRYPTION_KEY="5xpdhzomIy4Di+UFw/r7SJSb7pvQhPitXGoet7fbMCY="
$env:POSTGRES_PASSWORD="POSTGRES_LOCAL_PWD"

docker run --name copi_dev -p 5432:5432 -e POSTGRES_USER=postgres -e POSTGRES_PASSWORD=POSTGRES_LOCAL_PWD -d postgres
```
Note: the password must be the same as the one in the config file of your dev environment.

You've now got Elixir, Hex, Phoenix and Postgres. You are ready to run Copi locally and contribute.

Bonus: set up vscode for elixir dev [fly.io/phoenix-files/setup-vscode-for-elixir-development/](https://fly.io/phoenix-files/setup-vscode-for-elixir-development/)

### Clone the copi code, then

To start your Phoenix server:

  * Install dependencies with `mix deps.get`
  * Create and migrate your database with `mix ecto.setup`
  * Install Node.js dependencies with `npm install` inside the `assets` directory
  * Start Phoenix endpoint with `mix phx.server`

### Run tests

    docker run --name copi_dev -p 5432:5432 -e POSTGRES_USER=postgres -e POSTGRES_PASSWORD=POSTGRES_LOCAL_PWD -d postgres
    # Linux
    export POSTGRES_TEST_PWD=POSTGRES_LOCAL_PWD
    # Windows
    # $env:POSTGRES_TEST_PWD="POSTGRES_LOCAL_PWD"
    mix test
    mix assets.coverage

Now you can visit [`localhost:4000`](http://localhost:4000) from your browser.

Ready to run in production? Please [check our deployment guides](https://hexdocs.pm/phoenix/deployment.html).

### Build the Docker image

From the `copi.owasp.org` directory, run `docker build -f Dockerfile .`.
The build downloads the configured Tailwind CLI with `curl` to avoid the Mix
downloader's certificate-chain depth limit and verifies it against a pinned
SHA-256 checksum. When updating the Tailwind version in `config/config.exs`,
also update the version and verified Linux x64 checksum in the Dockerfile. If
the download fails behind a proxy, configure the proxy and its trusted CA
certificates for the Docker build.

## Player session and replay storage

Copi uses encrypted cookie sessions and single-node, in-memory capability replay protection by default. This mode does not store player sessions or capability digests in PostgreSQL.

When `DNS_CLUSTER_QUERY` is set, replay registries coordinate through a globally registered Erlang process. A node falls back to its local registry if the global process cannot be reached and synchronizes its active digests when the connection returns. A capability can still be accepted on both sides of a network partition before that synchronization happens.

PostgreSQL-backed player sessions and replay protection are optional:

```bash
POSTGRES_SESSION_STORE_ENABLED=true
```

When enabled, the browser cookie contains an opaque session ID protected by the normal Phoenix cookie encryption. The player session written to the `copi_sessions` table is separately encrypted with `COPI_ENCRYPTION_KEY`. Consumed capability digests are inserted atomically into `player_capability_consumptions`, so nodes using the same database share replay protection. PostgreSQL mode takes precedence over the in-memory and clustered replay registries.

Run the database migrations before enabling this option. Configure every application node with the same setting, `SECRET_KEY_BASE`, and `COPI_ENCRYPTION_KEY`. `COPI_ENCRYPTION_KEY` is used for session encryption only when state is written to or read from PostgreSQL; browser cookies continue to use Phoenix's `SECRET_KEY_BASE`. Protect database connections with verified TLS when the database is not on a trusted local network. If PostgreSQL is unavailable, session loading and capability exchange fail rather than falling back to a weaker store.

Changing the storage mode invalidates existing browser sessions. Capability exchange tokens remain valid for 5 minutes and player sessions remain valid for up to 7 days in every mode.

## Multilingual decks (in development)

Copi only uses the English decks by default. Support for translated decks is being built and is turned off unless you set:

```bash
MULTILINGUAL_ENABLED=true
```

Keep it off in production until the feature is finished.

When it is on, the form for creating a game lets you choose the language of the cards. Website App 3.0 and Mobile App 2.0 are available in Hindi. Companion cards are always in English. If you turn the setting off again, games in another language that have not started yet cannot be started.

### Adding a language to a deck

The deck has to be the version Copi plays, see `latest_version/1` in `lib/copi_web/live/game_live/show.ex`.

1. Copy the translation from `source/` to `priv/repo/cornucopia/`, for example `webapp-cards-3.0-es.yaml`.
2. Add a migration modelled on `priv/repo/migrations/20261228110001_populate_webapp3_hi_cards.exs` for loading and rolling back the deck, and pass the deck's mappings YAML as the second argument to `add_cards_to_database/2` instead of `nil`:
   ```elixir
   add_cards_to_database(
     Path.join(:code.priv_dir(:copi), "/repo/cornucopia/webapp-cards-3.0-es.yaml"),
     Path.join(:code.priv_dir(:copi), "/repo/cornucopia/webapp-mappings-3.0.yaml")
   )
   ```
3. Add the name of the language to `@language_names` in `lib/copi_web/live/game_live/game_form_helpers.ex`.
4. If the deck has never been translated in Copi before, check that its suits are in `@suit_classes` in `lib/copi/cornucopia/card.ex`.
5. Run `mix test`. It checks that the translation has the same suits, card ids and values as the English deck.

### Adding a language to the site

The home page, the menu and the game screens can be shown in English and Hindi. The rules and the other pages are still in English. Players choose the language under the menu, and text without a translation is shown in English.

1. Create the translation files, for example for Spanish: `mix gettext.extract && mix gettext.merge priv/gettext --locale es`.
2. Fill in the `msgstr` lines in `default.po`, and in `errors.po` for the form errors. Both are in `priv/gettext/es/LC_MESSAGES`.
3. Add the language to `@languages` in `lib/copi_web/locale.ex`.
4. Run `mix test`. It fails if part of the menu is not translated.

To make more text translatable, wrap it in `gettext("...")` and run the commands from step 1 again.

## More about Phoenix

  * Official website: [https://www.phoenixframework.org/](https://www.phoenixframework.org/)
  * Guides: [https://hexdocs.pm/phoenix/overview.html](https://hexdocs.pm/phoenix/overview.html)
  * Docs: [https://hexdocs.pm/phoenix](https://hexdocs.pm/phoenix)
  * Forum: [https://elixirforum.com/c/phoenix-forum](https://elixirforum.com/c/phoenix-forum)
  * Source: [https://github.com/phoenixframework/phoenix](https://github.com/phoenixframework/phoenix)

## Fly deployment

Fly.io support clustering Elixir apps which means that you can scale horizontally. [https://fly.io/docs/elixir/the-basics/clustering/](https://fly.io/docs/elixir/the-basics/clustering/)
You'll need to install elixir in order to launch the app. see: [https://github.com/OWASP/cornucopia/tree/master/copi.owasp.org#get-elixir](https://github.com/OWASP/cornucopia/tree/master/copi.owasp.org#get-elixir)
Login to fly and create a PostgreSQL cluster. See: see: [https://fly.io/dashboard/](https://fly.io/dashboard/) (Click managed postgres in the menu)
1 GB memory and 10GB storage for the db is enough.

    cd copi.owasp.org
    fly auth login
    fly launch --no-deploy

Make a note of the host and name of the app and the name of the postgresql cluster.
Then deploy the app from `./copi.owasp.org`

    fly mpg attach <cluster name> --app <app name>
    fly deploy --app <app name> --env PHX_HOST=<app hostname without 'https://'>
    fly scale count 2 --app <app name>

### Setting up the encryption key on Fly.io

Generate a secure encryption key:

    openssl rand -base64 32

Set it as a secret environment variable on Fly.io:

    fly secrets set COPI_ENCRYPTION_KEY=<your-generated-key> --app <app name>

### Fly setup custom domain name

    fly certs add copi.owasp.org

Setup A and AAAA record in Cloudflare

Go to https://fly.io/apps/<app name>/certificates/copi.owasp.org

You'll need to add both the A and AAAA records together with the CNAME challenge to cloudflare.
NB: The challenge should not be proxied through cloudflare!
Please allow for 30 min for the change to take effect, but check that the "Domain ownership verification" went ok. 

Follow the instructions given.
If you use get issues. See the troubleshooting section: [https://fly.io/docs/networking/custom-domain/#troubleshoot-certificate-creation](https://fly.io/docs/networking/custom-domain/#troubleshoot-certificate-creation)

## Heroku deployment

No support for clustering. The app won't work properly if you configure more then one dyno.

### Heroku Infra Setup

Set your prefered app name instead of `<name>`

    heroku login
    heroku apps:create --addons heroku-postgresql:essential-0 --region eu -b https://github.com/negativetwelve/heroku-buildpack-subdir -s heroku-22
    heroku apps:rename <name> --app <old name>
    git remote set-url heroku https://git.heroku.com/<name>.git
    heroku config:set PHX_HOST=<name>-*.herokuapp.com


### Heroku App Setup

    heroku config:set ECTO_SSL_VERIFY=false
    heroku config:set SECRET_KEY_BASE=$(mix phx.gen.secret)
    heroku config:set POOL_SIZE=18
  heroku config:set PROJECT_PATH=copi.owasp.org # points to the subdirectory

### Setting up the encryption key on Heroku

Generate a secure encryption key:

    openssl rand -base64 32

Set it as an environment variable on Heroku:

    heroku config:set COPI_ENCRYPTION_KEY=<your-generated-key>

### Heroku deploy

Set your local branch name instead of `<name>`

    git push -f heroku <name>:main
    
### Setup custom domain

    heroku domains:add copi.owaspcornucopia.org -a copiweb-stage

Then continue setting up the dns at your dns proivder: [https://devcenter.heroku.com/articles/custom-domains#configuring-dns-for-subdomains](https://devcenter.heroku.com/articles/custom-domains#configuring-dns-for-subdomains)

You'll find the DNS target under

[https://dashboard.heroku.com/apps/<name>/settings](https://dashboard.heroku.com/apps/<name>/settings)

Reconfigure the app's host address

    heroku config:set PHX_HOST=copi.owaspcornucopia.org


Setup SSL on for your dns provider e.g: [https://developers.cloudflare.com/ssl/origin-configuration/origin-ca/](https://developers.cloudflare.com/ssl/origin-configuration/origin-ca/)

    # PEM format
    heroku certs:add cloudflare.crt cloudflare.key

## Other useful things

### Statistics

Get the number of games and users per month. We do not track users. We only look at totals per month.

SELECT EXTRACT(YEAR FROM created_at) AS year, EXTRACT(MONTH FROM created_at) AS month, count(*) AS games_count FROM games WHERE created_at is not null group by year, month ORDER by year ASC, month ASC;

SELECT EXTRACT(YEAR FROM inserted_at) AS year, EXTRACT(MONTH FROM inserted_at) AS month, count(*) AS players_count FROM players WHERE inserted_at is not null group by year, month ORDER by year ASC, month ASC;
