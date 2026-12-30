defmodule CopiWeb.GameLive.MultilingualGameTest do
  use CopiWeb.ConnCase, async: false

  import Ecto.Query
  import Phoenix.LiveViewTest

  alias Copi.Cornucopia
  alias Copi.Cornucopia.Game
  alias Copi.RateLimiter
  alias Copi.Repo

  setup do
    RateLimiter.clear_ip({127, 0, 0, 1})
    previous = Application.get_env(:copi, :multilingual_enabled)
    on_exit(fn -> Application.put_env(:copi, :multilingual_enabled, previous) end)
    Application.put_env(:copi, :multilingual_enabled, false)
  end

  defp newest_game, do: Repo.one!(from g in Game, order_by: [desc: g.inserted_at, desc: g.id], limit: 1)

  defp checked_suits(view) do
    view
    |> render()
    |> LazyHTML.from_fragment()
    |> LazyHTML.query(~s(input[name="game[suits][]"][checked]))
    |> LazyHTML.attribute("value")
  end

  defp start_game(conn, game) do
    players =
      for name <- ["A", "B", "C"] do
        {:ok, player} = Cornucopia.create_player(%{name: name, game_id: game.id})
        player
      end

    {:ok, view, _html} = live(conn, "/games/#{game.id}")
    view |> element("button", "Start Game") |> render_click()

    {:ok, game} = Game.find(game.id)
    {players, Cornucopia.all_dealt_cards(game)}
  end

  test "disabled, there is no language choice and games are in English", %{conn: conn} do
    {:ok, view, html} = live(conn, "/games/new")
    refute html =~ "Choose the language of the cards"
    refute html =~ "प्रमाणीकरण"

    render_submit(element(view, "#game-form"), %{
      game: %{name: "English", edition: "webapp", language: "hi", suits: ["webapp-AUTHENTICATION"]}
    })

    game = newest_game()
    assert game.language == "en"

    {_players, dealt_cards} = start_game(conn, game)
    assert length(dealt_cards) == 13
    assert Enum.all?(dealt_cards, &(&1.card.category == "AUTHENTICATION"))
  end

  test "enabled, a game can be created and played in Hindi", %{conn: conn} do
    Application.put_env(:copi, :multilingual_enabled, true)

    {:ok, view, html} = live(conn, "/games/new")
    assert html =~ "हिन्दी"
    refute html =~ "प्रमाणीकरण"

    html = view |> form("#game-form", game: %{name: "Hindi", language: "hi"}) |> render_change()
    assert html =~ "प्रमाणीकरण"
    assert has_element?(view, ~s(#game-form label[lang="hi"]), "प्रमाणीकरण")
    refute has_element?(view, ~s(#game-form label[lang="hi"]), "Cloud")
    refute html =~ "वाइल्ड कार्ड"
    refute html =~ "webapp-AUTHENTICATION"

    view |> form("#game-form") |> render_submit()
    game = newest_game()
    assert game.language == "hi"
    assert length(Enum.filter(game.suits, &(&1 =~ ~r/[\x{0900}-\x{097F}]/u))) == 6

    {players, dealt_cards} = start_game(conn, game)
    cards = Enum.map(dealt_cards, & &1.card)
    webapp = Enum.filter(cards, &(&1.edition == "webapp"))
    assert length(webapp) == 78
    assert Enum.all?(webapp, &(&1.language == "hi"))

    authentication = Enum.find(dealt_cards, &(&1.card.suit_id == "AT"))
    player = Enum.find(players, &(&1.id == authentication.player_id))
    session = %{"resume_player_session" => [%{"game_id" => game.id, "player_id" => player.id}]}
    {:ok, view, _html} = live(init_test_session(conn, session), "/games/#{game.id}/players/#{player.id}")
    assert has_element?(view, "#hand .card.webapp.authentication .left-bar", "प्रमाणीकरण")
    assert has_element?(view, ~s(#hand .card.webapp[lang="hi"]))
  end

  test "enabled, a Mobile App 2.0 game can be created and played in Hindi", %{conn: conn} do
    Application.put_env(:copi, :multilingual_enabled, true)

    {:ok, view, _html} = live(conn, "/games/new")
    html = view |> form("#game-form", game: %{name: "Mobile Hindi", edition: "mobileapp"}) |> render_change()
    assert html =~ "हिन्दी"

    html =
      view
      |> form("#game-form", game: %{name: "Mobile Hindi", edition: "mobileapp", language: "hi"})
      |> render_change()

    assert html =~ "प्लेटफ़ॉर्म और कोड"
    assert has_element?(view, ~s(#game-form label[lang="hi"]), "प्लेटफ़ॉर्म और कोड")
    refute html =~ "वाइल्ड कार्ड"
    refute html =~ "mobileapp-Platform & Code"

    view |> form("#game-form") |> render_submit()
    game = newest_game()
    assert game.edition == "mobileapp"
    assert game.language == "hi"
    assert length(game.suits) == 6
    assert "प्लेटफ़ॉर्म और कोड" in game.suits

    {players, dealt_cards} = start_game(conn, game)
    cards = Enum.map(dealt_cards, & &1.card)
    mobileapp = Enum.filter(cards, &(&1.edition == "mobileapp"))
    assert length(mobileapp) == 78
    assert Enum.all?(mobileapp, &(&1.language == "hi"))

    platform_card = Enum.find(dealt_cards, &(&1.card.suit_id == "PC"))
    player = Enum.find(players, &(&1.id == platform_card.player_id))
    session = %{"resume_player_session" => [%{"game_id" => game.id, "player_id" => player.id}]}
    {:ok, view, _html} = live(init_test_session(conn, session), "/games/#{game.id}/players/#{player.id}")
    assert has_element?(view, "#hand .card.platform-code-mobile .left-bar", "प्लेटफ़ॉर्म और कोड")
    assert has_element?(view, ~s(#hand .card.platform-code-mobile[lang="hi"]))
  end

  test "a Hindi game cannot be started after the setting is turned off", %{conn: conn} do
    {:ok, game} = Cornucopia.create_game(%{name: "Hindi", edition: "webapp", language: "hi", suits: ["प्रमाणीकरण"]})

    for name <- ["A", "B", "C"], do: {:ok, _player} = Cornucopia.create_player(%{name: name, game_id: game.id})

    {:ok, view, _html} = live(conn, "/games/#{game.id}")
    view |> element("button", "Start Game") |> render_click()

    assert render(view) =~ "The cards are not available in the language of this game"
    {:ok, game} = Game.find(game.id)
    assert game.started_at == nil
    assert Cornucopia.all_dealt_cards(game) == []
  end

  test "enabled, decks without translations have no language choice", %{conn: conn} do
    Application.put_env(:copi, :multilingual_enabled, true)
    {:ok, view, _html} = live(conn, "/games/new")
    view |> form("#game-form", game: %{name: "Hindi", language: "hi"}) |> render_change()

    html = view |> form("#game-form", game: %{edition: "eop"}) |> render_change()
    refute html =~ "Choose the language of the cards"
    assert html =~ "eop-Spoofing"
  end

  test "enabled, the suit selection follows the language", %{conn: conn} do
    Application.put_env(:copi, :multilingual_enabled, true)
    {:ok, view, _html} = live(conn, "/games/new")

    view |> form("#game-form", game: %{suits: ["webapp-AUTHENTICATION", "companion-Cloud"]}) |> render_change()
    view |> form("#game-form", game: %{language: "hi"}) |> render_change()
    assert length(checked_suits(view)) == 7
    assert "companion-Cloud" in checked_suits(view)

    view |> form("#game-form", game: %{suits: ["webapp-प्रमाणीकरण"]}) |> render_change()
    assert checked_suits(view) == ["webapp-प्रमाणीकरण"]

    view |> form("#game-form", game: %{language: "en"}) |> render_change()
    assert length(checked_suits(view)) == 6
    assert "webapp-AUTHENTICATION" in checked_suits(view)
  end

  test "enabled, a language the deck does not have falls back to English", %{conn: conn} do
    Application.put_env(:copi, :multilingual_enabled, true)

    for {edition, language, suit} <- [{"eop", "hi", "eop-Spoofing"}, {"webapp", "xx", "webapp-AUTHENTICATION"}] do
      {:ok, view, _html} = live(conn, "/games/new")

      render_submit(element(view, "#game-form"), %{
        game: %{name: "Fallback", edition: edition, suits_edition: edition, language: language, suits: [suit]}
      })

      assert newest_game().language == "en"
    end
  end
end
