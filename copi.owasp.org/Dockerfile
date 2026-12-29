# Find eligible builder and runner images on Docker Hub. We use Ubuntu/Debian instead of
# Alpine to avoid DNS resolution issues in production.
#
# https://hub.docker.com/r/hexpm/elixir/tags?page=1&name=ubuntu
# https://hub.docker.com/_/ubuntu?tab=tags
#
FROM --platform=linux/amd64 hexpm/elixir:1.21.0-rc.0-erlang-29.2.1-debian-bookworm-20261218@sha256:d1fcf20f8a6dd3a0893d462b488a71e023612c144bf346c70f6712063c3dd81e as builder
# install build dependencies (retry up to 3 times with backoff)
RUN apt-get update -y && apt-get install -y --no-install-recommends --fix-missing libstdc++6 openssl libncurses5 locales \
    && apt-get clean && rm -rf /var/lib/apt/lists/* \
    || (sleep 15 && apt-get update -y && apt-get install -y --no-install-recommends --fix-missing libstdc++6 openssl libncurses5 locales \
    && apt-get clean && rm -rf /var/lib/apt/lists/*) \
    || (sleep 30 && apt-get update -y && apt-get install -y --no-install-recommends --fix-missing libstdc++6 openssl libncurses5 locales \
    && apt-get clean && rm -rf /var/lib/apt/lists/*)
RUN apt-get update -y && apt-get install -y git
RUN apt-get update -y && apt-get install -y --no-install-recommends curl ca-certificates \
    && curl -fsSL https://deb.nodesource.com/gpgkey/nodesource-repo.gpg.key -o /usr/share/keyrings/nodesource.asc \
    && echo "deb [signed-by=/usr/share/keyrings/nodesource.asc] https://deb.nodesource.com/node_24.x nodistro main" > /etc/apt/sources.list.d/nodesource.list \
    && apt-get -o APT::Update::Error-Mode=any update -y \
    && apt-get install -y --no-install-recommends nodejs \
    && node -e "if (process.versions.node.split('.')[0] !== '24') process.exit(1)" \
    && apt-get clean && rm -rf /var/lib/apt/lists/*

# prepare build dir
WORKDIR /app

# install hex + rebar
RUN mix local.hex --force \
    || mix archive.install github hexpm/hex branch latest --force
RUN mix local.rebar --force \
    || mix local.rebar rebar3 https://github.com/erlang/rebar3/releases/latest/download/rebar3 --force

# set build ENV
ENV MIX_ENV="prod"

# install mix dependencies
COPY mix.exs mix.lock ./
RUN mix deps.get --only $MIX_ENV
RUN mkdir config

# copy compile-time config files before we compile dependencies
# to ensure any relevant config change will trigger the dependencies
# to be re-compiled.
COPY config/config.exs config/${MIX_ENV}.exs config/
RUN mix deps.compile

COPY priv priv

COPY lib lib

COPY assets assets

# Install npm dependencies first
RUN cd assets && npm install

# The Tailwind mix downloader limits TLS certificate chain depth to two.
# Update the version and checksum together with config/config.exs.
RUN TAILWIND_VERSION="$(mix run --no-start --no-compile -e 'IO.write(Application.fetch_env!(:tailwind, :version))')" \
    && if [ "$TAILWIND_VERSION" != "3.4.0" ]; then echo "Update the pinned Tailwind checksum for version $TAILWIND_VERSION" >&2; exit 1; fi \
    && TAILWIND_PATH="$(mix run --no-start --no-compile -e 'IO.write(Tailwind.bin_path())')" \
    && mkdir -p "$(dirname "$TAILWIND_PATH")" \
    && curl -fsSL --proto '=https' --proto-redir '=https' "https://github.com/tailwindlabs/tailwindcss/releases/download/v${TAILWIND_VERSION}/tailwindcss-linux-x64" -o "$TAILWIND_PATH" \
    && printf '%s  %s\n' '4b8feb8eb0632bbb21e43f95e8e9ffaf93572c82347c29674beee52a60c430be' "$TAILWIND_PATH" | sha256sum --check \
    && chmod 755 "$TAILWIND_PATH"

# compile assets
RUN mix assets.deploy

# Compile the release
RUN mix compile

# Changes to config/runtime.exs don't require recompiling the code
COPY config/runtime.exs config/

COPY rel rel
RUN mix release

# start a new build stage so that the final image will only contain
# the compiled release and other runtime necessities
FROM --platform=linux/amd64 hexpm/elixir:1.21.0-rc.0-erlang-29.2.1-debian-bookworm-20261218@sha256:d1fcf20f8a6dd3a0893d462b488a71e023612c144bf346c70f6712063c3dd81e

RUN apt-get update -y && apt-get install -y --no-install-recommends libstdc++6 openssl libncurses5 locales \
    && apt-get clean && rm -rf /var/lib/apt/lists/* \
    || (sleep 15 && apt-get update -y && apt-get install -y --no-install-recommends libstdc++6 openssl libncurses5 locales \
    && apt-get clean && rm -rf /var/lib/apt/lists/*) \
    || (sleep 30 && apt-get update -y && apt-get install -y --no-install-recommends libstdc++6 openssl libncurses5 locales \
    && apt-get clean && rm -rf /var/lib/apt/lists/*)

# Set the locale
RUN sed -i '/en_US.UTF-8/s/^# //g' /etc/locale.gen && locale-gen

ENV LANG=en_US.UTF-8
ENV LANGUAGE=en_US:en
ENV LC_ALL=en_US.UTF-8

WORKDIR "/app"
RUN chown nobody /app

# set runner ENV
ENV MIX_ENV="prod"

# Only copy the final release from the build stage
COPY --from=builder --chown=nobody:root /app/_build/${MIX_ENV}/rel/copi ./

USER nobody

CMD ["/app/bin/server"]
