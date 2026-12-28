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
    {players, Enum.map(Cornucopia.all_dealt_cards(game), & &1.card)}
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

    {_players, cards} = start_game(conn, game)
    assert length(cards) == 13
    assert Enum.all?(cards, &(&1.category == "AUTHENTICATION"))
  end

  test "enabled, a game can be created and played in Hindi", %{conn: conn} do
    Application.put_env(:copi, :multilingual_enabled, true)

    {:ok, view, html} = live(conn, "/games/new")
    assert html =~ "हिन्दी"
    refute html =~ "प्रमाणीकरण"

    html = view |> form("#game-form", game: %{name: "Hindi", language: "hi"}) |> render_change()
    assert html =~ "प्रमाणीकरण"
    refute html =~ "वाइल्ड कार्ड"
    refute html =~ "webapp-AUTHENTICATION"

    view |> form("#game-form") |> render_submit()
    game = newest_game()
    assert game.language == "hi"
    assert length(Enum.filter(game.suits, &(&1 =~ ~r/[\x{0900}-\x{097F}]/u))) == 6

    {[player | _], cards} = start_game(conn, game)
    webapp = Enum.filter(cards, &(&1.edition == "webapp"))
    assert length(webapp) == 78
    assert Enum.all?(webapp, &(&1.language == "hi"))

    session = %{"resume_player_session" => [%{"game_id" => game.id, "player_id" => player.id}]}
    {:ok, view, _html} = live(init_test_session(conn, session), "/games/#{game.id}/players/#{player.id}")
    assert has_element?(view, "#hand .card.webapp.authentication .left-bar", "प्रमाणीकरण")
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
