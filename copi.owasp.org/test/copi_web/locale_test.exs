defmodule CopiWeb.LocaleTest do
  # Changes application config, so it cannot run at the same time as other tests.
  use CopiWeb.ConnCase, async: false

  import Phoenix.LiveViewTest

  setup do
    previous = Application.get_env(:copi, :multilingual_enabled)
    on_exit(fn -> Application.put_env(:copi, :multilingual_enabled, previous) end)
    Application.put_env(:copi, :multilingual_enabled, true)
  end

  test "the site is in English until a language is chosen", %{conn: conn} do
    html = conn |> get("/cards") |> html_response(200)

    assert html =~ ~s(<html lang="en")
    assert menu(html) =~ "Cards"
    assert html =~ ~s(href="?locale=hi")
  end

  test "the chosen language is remembered on other pages", %{conn: conn} do
    conn = get(conn, "/cards?locale=hi")
    assert html_response(conn, 200) =~ ~s(<html lang="hi")

    html = conn |> get("/resources") |> html_response(200)
    assert html =~ ~s(<html lang="hi")
    assert menu(html) =~ hindi("Cards")

    conn = get(conn, "/resources?locale=en")
    assert conn |> get("/cards") |> html_response(200) |> menu() =~ "Cards"
  end

  test "a page stays in the chosen language after the LiveView connects", %{conn: conn} do
    {:ok, view, _html} = conn |> get("/cards?locale=hi") |> live("/games/new")

    assert has_element?(view, "nav a[href='/cards']", hindi("Cards"))
    assert has_element?(view, "nav a[lang='hi'][aria-current='true']")
    refute has_element?(view, "nav a[lang='en'][aria-current]")
  end

  test "content that is not translated yet is marked as English", %{conn: conn} do
    conn = get(conn, "/cards?locale=hi")

    for {path, text} <- [{"/games/new", "#howtoplay"}, {"/resources", "h1"}, {"/privacy", "h1"}, {"/sponsors", "h1"}] do
      page = conn |> get(path) |> html_response(200) |> LazyHTML.from_document()
      assert page |> LazyHTML.query("[lang='en'] #{text}") |> Enum.any?(), "#{path} is not marked as English"
    end
  end

  test "the home page has its own picker and is shown in the chosen language", %{conn: conn} do
    page = conn |> get("/") |> html_response(200) |> LazyHTML.from_document()
    assert page |> LazyHTML.query("h1") |> LazyHTML.text() == "Threat modelling for everyone everywhere"
    assert page |> LazyHTML.query("nav a[href='?locale=hi']") |> Enum.count() == 1

    page = conn |> get("/?locale=hi") |> html_response(200) |> LazyHTML.from_document()
    assert page |> LazyHTML.query("h1") |> LazyHTML.text() == hindi("Threat modelling for everyone everywhere")
    assert page |> LazyHTML.query("main a[href='/games/new']") |> LazyHTML.text() == hindi("Start a game")
    assert page |> LazyHTML.query("footer [lang='en'] p") |> LazyHTML.text() =~ "is licensed under"
  end

  test "changing the language keeps the round that is shown", %{conn: conn} do
    {:ok, game} = Copi.Cornucopia.create_game(%{name: "Test game"})
    path = "/games/#{game.id}?round=1&locale=en"

    assert conn |> get(path) |> html_response(200) =~ ~s(href="?locale=hi&amp;round=1")
    {:ok, view, _html} = live(conn, path)
    assert has_element?(view, "nav a[lang='hi'][href='?locale=hi&round=1']")
  end

  test "unknown languages are ignored", %{conn: conn} do
    for query <- ["locale=xx", "locale=uk", "locale[]=hi", "locale[a]=hi", "locale="] do
      conn = get(conn, "/cards?" <> query)
      assert html_response(conn, 200) =~ ~s(<html lang="en")
      refute get_session(conn, "locale")
    end
  end

  describe "game screens in Hindi" do
    setup %{conn: conn} do
      {:ok, game} = Copi.Cornucopia.create_game(%{name: "Test game"})
      [player, other | _] = for n <- 1..3, do: create_player(game, "Player #{n}")
      sessions = [%{"game_id" => game.id, "player_id" => player.id}]

      %{conn: init_test_session(conn, %{"locale" => "hi", "resume_player_session" => sessions}), game: game, player: player, other: other}
    end

    test "creating a game", %{conn: conn} do
      {:ok, view, _html} = live(conn, "/games/new")

      assert has_element?(view, "h1", hindi("Create a new game"))
      assert has_element?(view, "option[value='webapp']", hindi("Cornucopia Web (for web apps and APIs)"))
      assert has_element?(view, "#game-form button", hindi("Create the game"))

      html = view |> form("#game-form", game: %{name: ""}) |> render_change()
      assert html =~ Gettext.with_locale(CopiWeb.Gettext, "hi", fn -> Gettext.dgettext(CopiWeb.Gettext, "errors", "No really, give your game session a name") end)
    end

    test "joining and starting a game", %{conn: conn, game: game} do
      {:ok, view, _html} = live(conn, "/games/#{game.id}/players/new")
      assert has_element?(view, "#player-form button", hindi("Join game"))

      {:ok, view, _html} = live(conn, "/games/#{game.id}")
      assert has_element?(view, "button", hindi("Start Game"))
      assert has_element?(view, "th", hindi("Total Score"))
    end

    test "playing a card", %{conn: conn, game: game, player: player, other: other} do
      {:ok, _game} = Copi.Cornucopia.update_game(game, %{started_at: DateTime.truncate(DateTime.utc_now(), :second)})
      {:ok, view, _html} = live(conn, "/games/#{game.id}/players/#{player.id}")

      assert has_element?(view, "#table [data-own-card-played='false']", hindi("Drop a card here to play it!"))
      assert has_element?(view, "button", hindi("Vote to Continue"))

      play_card(other)
      {:ok, view, _html} = live(conn, "/games/#{game.id}/players/#{player.id}")
      assert has_element?(view, "[data-own-card-played='false']")
      assert has_element?(view, ".play-instruction em[lang='en']", "CUMULUS")
      hint = view |> element(".play-instruction") |> render() |> LazyHTML.from_fragment() |> LazyHTML.text()
      assert hint == Gettext.with_locale(CopiWeb.Gettext, "hi", fn -> Gettext.gettext(CopiWeb.Gettext, "You should play a %{suit} card", suit: "CUMULUS") end)

      play_card(player)
      {:ok, view, _html} = live(conn, "/games/#{game.id}/players/#{player.id}")
      assert has_element?(view, "[data-own-card-played='true']", hindi("Your Card"))
      assert view |> element("#table") |> render() =~ ~s(lang="en")
    end

    test "a missing game", %{conn: conn} do
      assert {:error, {:redirect, %{flash: %{"error" => message}}}} = live(conn, "/games/#{Ecto.ULID.generate()}")
      assert message == hindi("Game not found.")
    end
  end

  test "text without a translation is shown in English" do
    Gettext.with_locale(CopiWeb.Gettext, "hi", fn ->
      assert Gettext.gettext(CopiWeb.Gettext, "Not translated yet") == "Not translated yet"
    end)
  end

  test "the menu is translated to every language in the picker" do
    for {locale, _name} <- CopiWeb.Locale.languages(), locale != "en" do
      missing = for text <- ~w(Home Play Cards Resources Privacy Sponsors Language), translate(locale, text) == text, do: text
      assert missing == [], "#{locale} is missing #{inspect(missing)}"
    end
  end

  describe "with MULTILINGUAL_ENABLED off" do
    test "there is no picker and the language cannot be changed", %{conn: conn} do
      Application.put_env(:copi, :multilingual_enabled, false)
      conn = get(conn, "/cards?locale=hi")
      html = html_response(conn, 200)

      assert html =~ ~s(<html lang="en")
      refute html =~ "?locale="
      refute conn |> get("/") |> html_response(200) =~ "?locale="
      refute get_session(conn, "locale")
    end

    test "a language chosen earlier is no longer used", %{conn: conn} do
      conn = get(conn, "/cards?locale=hi")
      Application.put_env(:copi, :multilingual_enabled, false)

      assert conn |> get("/cards") |> html_response(200) =~ ~s(<html lang="en")
      {:ok, view, _html} = live(conn, "/games/new")
      assert has_element?(view, "nav a[href='/cards']", "Cards")
    end
  end

  defp create_player(game, name) do
    {:ok, player} = Copi.Cornucopia.create_player(%{name: name, game_id: game.id})
    player
  end

  defp play_card(player) do
    card =
      Copi.Repo.insert!(%Copi.Cornucopia.Card{
        category: "CUMULUS",
        value: "2",
        description: "Test card",
        edition: "cumulus",
        version: "1.1",
        external_id: "T#{player.name}",
        language: "en",
        misc: "misc"
      })

    Copi.Repo.insert!(%Copi.Cornucopia.DealtCard{card_id: card.id, player_id: player.id, played_in_round: 1})
  end

  defp menu(html), do: html |> LazyHTML.from_document() |> LazyHTML.query("nav a[href='/cards']") |> LazyHTML.text()

  defp hindi(text), do: translate("hi", text)

  defp translate(locale, text) do
    Gettext.with_locale(CopiWeb.Gettext, locale, fn -> Gettext.gettext(CopiWeb.Gettext, text) end)
  end
end
