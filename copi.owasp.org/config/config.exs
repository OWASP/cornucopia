# This file is responsible for configuring your application
# and its dependencies with the aid of the Mix.Config module.
#
# This configuration file is loaded before any dependency and
# is restricted to this project.

# General application configuration
import Config

config :copi,
  ecto_repos: [Copi.Repo],
  generators: [timestamp_type: :utc_datetime],
  player_capability_cluster_enabled: false,
  postgres_session_store_enabled: false,
  multilingual_enabled: false,
  session_ttl_seconds: 7 * 24 * 60 * 60

config :copi, :resilience,
  retry_delay_ms: 750,
  max_game_load_retries: 3,
  max_player_load_retries: 3

# Configures the endpoint
config :copi, CopiWeb.Endpoint,
  debug_errors: false,
  url: [host: "localhost"],
  secret_key_base: "LOCAL_API_KEY_XXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX",
  adapter: Bandit.PhoenixAdapter,
  render_errors: [
    formats: [html: CopiWeb.ErrorHTML, json: CopiWeb.ErrorJSON],
    root_layout: {CopiWeb.ErrorHTML, :root},
    layout: false
  ],
  pubsub_server: Copi.PubSub,
  live_view: [signing_salt: "41WxPtFA"]

config :copi, env: Mix.env()

# Configure tailwind (the version is required)
config :tailwind,
  version: "3.4.0",
  copi: [
    args: ~w(
      --config=tailwind.config.js
      --input=css/app.css
      --output=../priv/static/assets/css/app.css
    ),
    cd: Path.expand("../assets", __DIR__)
  ]

# Configures Elixir's Logger
config :logger, :console,
  format: "$time $metadata[$level] $message\n",
  metadata: [:request_id]

# Use Jason for JSON parsing in Phoenix
config :phoenix, :json_library, Jason

# Import environment specific config. This must remain at the bottom
# of this file so it overrides the configuration defined above.
import_config "#{config_env()}.exs"
