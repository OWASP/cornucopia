defmodule CopiWeb.Locale do
  @moduledoc """
  Sets the language of the site, both for normal requests and for LiveViews.

  `?locale=hi` changes the language and the session remembers it.
  Always English while `:multilingual_enabled` is off.
  """

  import Phoenix.LiveView, only: [attach_hook: 4]
  import Plug.Conn, only: [assign: 3, get_session: 2, put_session: 3]

  @default_locale "en"
  @languages [{"en", "English"}, {"hi", "हिन्दी"}]
  @locales Enum.map(@languages, fn {locale, _name} -> locale end)

  def enabled?, do: Application.get_env(:copi, :multilingual_enabled, false)

  def languages, do: @languages

  def current, do: Gettext.get_locale(CopiWeb.Gettext)

  @doc "Link to the page the player is on, in another language."
  def link(query_params, locale) do
    "?" <> Plug.Conn.Query.encode(Map.put(query_params || %{}, "locale", locale))
  end

  def init(opts), do: opts

  def call(conn, _opts) do
    conn = remember(conn, conn.params["locale"])
    put_locale(get_session(conn, "locale"))
    assign(conn, :query_params, conn.query_params)
  end

  # A LiveView runs in its own process, so the language has to be set there as well.
  def on_mount(:default, _params, session, socket) do
    put_locale(session["locale"])
    {:cont, attach_hook(socket, :query_params, :handle_params, &assign_query_params/3)}
  end

  defp assign_query_params(_params, uri, socket) do
    query = URI.parse(uri).query || ""
    {:cont, Phoenix.Component.assign(socket, :query_params, Plug.Conn.Query.decode(query))}
  end

  defp remember(conn, locale) when locale in @locales do
    if enabled?(), do: put_session(conn, "locale", locale), else: conn
  end

  defp remember(conn, _locale), do: conn

  defp put_locale(locale) do
    locale = if enabled?() and locale in @locales, do: locale, else: @default_locale
    Gettext.put_locale(CopiWeb.Gettext, locale)
  end
end
